"""100% FREE 'Big Breaking Only' News Monitor for Bangla Trendz & Global Trends.

Scans fresh breaking news (last ~6 hours) across World, India, Science, Tech & Google Trends,
scores candidates on the 5-signal Audience Rubric (out of 50), and publishes IMMEDIATELY
using the main reporter Shorts pipeline ONLY when:
  1. A story scores >= min_score (default: 46/50)
  2. Fewer than 1 extra breaking Short has been posted today (IST) on this channel
  3. The story is NOT a duplicate or cross-channel repeat (and excludes BD/PK strictly)
"""

from __future__ import annotations

import argparse
import json
import logging
import subprocess
import sys
import urllib.parse
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import feedparser
import requests
from google import genai
from google.genai import types

from agent.config import AgentConfig
from agent.daily_planner import EXTRA_GLOBAL_NEWS_FEEDS, IST, _is_fresh_entry
from agent.history import TopicHistory, atomic_write_json
from agent.script_writer import _parse_gemini_json
from agent.trend_analyzer import TrendCandidate, _fetch_google_trends

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-7s | %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("breaking-monitor")

BLOCKED_REGIONS = (
    "bangladesh",
    "pakistan",
    "dhaka",
    "karachi",
    "lahore",
    "islamabad",
    "sheikh hasina",
    "মুহাম্মদ ইউনূস",
    "বাংলাদেশ",
    "পাকিস্তান",
)

DEFAULT_MIN_SCORE = 46
DEFAULT_MAX_PER_DAY = 1


def _state_path(data_dir: Path, lang: str) -> Path:
    return data_dir / ("breaking_state_en.json" if lang == "en" else "breaking_state.json")


def load_breaking_state(data_dir: Path, lang: str) -> dict[str, Any]:
    path = _state_path(data_dir, lang)
    today_ist = datetime.now(IST).strftime("%Y-%m-%d")
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("date_ist") == today_ist:
                return data
        except Exception:
            pass
    return {"date_ist": today_ist, "count": 0, "posts": []}


def can_post_breaking_today(state: dict[str, Any], max_per_day: int = DEFAULT_MAX_PER_DAY) -> bool:
    return int(state.get("count", 0) or 0) < max_per_day


def record_breaking_post(
    data_dir: Path,
    lang: str,
    title: str,
    score: int,
    reason: str = "",
) -> dict[str, Any]:
    state = load_breaking_state(data_dir, lang)
    state["count"] = int(state.get("count", 0) or 0) + 1
    posts = list(state.get("posts") or [])
    posts.append(
        {
            "title": title[:160],
            "score": int(score),
            "reason": reason[:240],
            "posted_at_ist": datetime.now(IST).isoformat(),
        }
    )
    state["posts"] = posts
    atomic_write_json(_state_path(data_dir, lang), state)
    return state


def compute_total_score(entry: dict[str, Any]) -> int:
    """Deterministically sum the 5 audience signals (clamped 1..10 each, total 0..50)."""
    keys = (
        "name_recognition",
        "emotion_curiosity",
        "comment_debate",
        "visual_appeal",
        "channel_fit_history",
    )
    total = 0
    for k in keys:
        try:
            val = int(round(float(entry.get(k, 0) or 0)))
        except Exception:
            val = 0
        total += max(0, min(10, val))
    return total


def _is_strictly_fresh(entry: Any, max_age_hours: int = 6) -> bool:
    """Strict freshness check for breaking news: undated entries are REJECTED."""
    pub = entry.get("published_parsed") or entry.get("updated_parsed")
    if not pub:
        return False
    return _is_fresh_entry(entry, max_age_hours=max_age_hours)


def _looks_like_evergreen_guide(title: str) -> bool:
    """Reject updated guide/roundup/schedule articles that masquerade as breaking news."""
    tl = (title or "").lower()
    # Strip trailing publisher name so brand text like 'ABC News - Breaking News' never fools us
    head = tl.split(" - ")[0].strip()
    guide_markers = (
        "details",
        "everything we know",
        "what we know",
        "how to watch",
        "where to watch",
        "most anticipated",
        "full list",
        "roundup",
        "explained:",
        "guide:",
        "recap",
    )
    return any(m in head for m in guide_markers)


def _fetch_ultra_fresh_breaking(max_age_hours: int = 6) -> list[TrendCandidate]:
    """Fetch only strictly fresh verified Top Headlines from real news sections (last 6h)."""
    raw: list[TrendCandidate] = []
    headers = {"User-Agent": "Mozilla/5.0 (compatible; BreakingNewsMonitor/1.0)"}

    # NOTE: Do NOT feed bare Google Trends queries OR keyword searches matching publisher names
    # like 'ABC News - Breaking News'. Use ONLY official Google News section headline feeds.
    breaking_feeds = list(EXTRA_GLOBAL_NEWS_FEEDS) + [
        ("sports_top", "https://news.google.com/rss/headlines/section/topic/SPORTS?hl=en-IN&gl=IN&ceid=IN:en"),
        ("entertainment_top", "https://news.google.com/rss/headlines/section/topic/ENTERTAINMENT?hl=en-IN&gl=IN&ceid=IN:en"),
    ]

    for source, url in breaking_feeds:
        try:
            resp = requests.get(url, headers=headers, timeout=12)
            if resp.status_code != 200:
                continue
            feed = feedparser.parse(resp.text)
            added = 0
            for entry in feed.entries[:12]:
                if added >= 6:
                    break
                if not _is_strictly_fresh(entry, max_age_hours=max_age_hours):
                    continue
                title = (entry.get("title") or "").strip()
                if not title or _looks_like_evergreen_guide(title):
                    continue
                raw.append(
                    TrendCandidate(
                        title=title[:140],
                        source=source,
                        region="GLOBAL" if source == "world_top" else "IN",
                        context=f"[{source}] Verified headline (last {max_age_hours}h)",
                        traffic="breaking",
                    )
                )
                added += 1
        except Exception as exc:
            logger.debug("Breaking feed skipped (%s): %s", source, exc)

    return raw


def evaluate_breaking_candidates(
    config: AgentConfig,
    candidates: list[TrendCandidate],
    lang: str,
) -> dict[str, Any] | None:
    """Score fresh candidates with Gemini free tier and return the #1 candidate with deterministic total_score."""
    if not candidates or not config.gemini_api_key:
        return None
    is_en = lang == "en"
    channel_label = "Global Trends" if is_en else "Bangla Trendz"
    audience = (
        "global English Shorts viewers (US, UK, Europe, India, Asia)"
        if is_en
        else "Indian Bengali Shorts viewers (West Bengal / India)"
    )

    payload = [
        {"index": i, "title": c.title, "source": c.source, "region": c.region}
        for i, c in enumerate(candidates[:35])
    ]
    prompt = (
        f"You are the Chief Breaking-News Editor for '{channel_label}' ({audience}).\n"
        "You have a STRICT rule: ONLY give 46-50/50 to a TRULY MASSIVE, stop-everything breaking story "
        "(e.g., historic world record, major celebrity/sports/tech/space shock, giant game/movie reveal, "
        "urgent disaster/major policy affecting millions). Ordinary daily news MUST score 25-43!\n"
        "Score the TOP 3 freshest candidates on 5 signals (each integer 1-10):\n"
        "  1. `name_recognition` (1-10)\n"
        "  2. `emotion_curiosity` (1-10)\n"
        "  3. `comment_debate` (1-10)\n"
        "  4. `visual_appeal` (1-10)\n"
        "  5. `channel_fit_history` (1-10)\n"
        "Strictly EXCLUDE Bangladesh/Pakistan news, defamation, or dry routine statements.\n"
        "Return STRICT JSON ONLY:\n"
        '{"scored": [{"index": 0, "title": "...", "name_recognition": 9, "emotion_curiosity": 9, '
        '"comment_debate": 9, "visual_appeal": 9, "channel_fit_history": 9, "reason": "..."}]}\n\n'
        f"Candidates:\n{json.dumps(payload, ensure_ascii=False, indent=2)}"
    )

    client = genai.Client(api_key=config.gemini_api_key)
    for model_name in (config.gemini_model, "gemini-3.5-flash-lite", "gemini-3.6-flash", "gemini-3.8-flash"):
        try:
            resp = client.models.generate_content(
                model=model_name,
                contents=prompt,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    temperature=0.2,
                ),
            )
            parsed = _parse_gemini_json(resp.text)
            scored = parsed.get("scored") or []
            if not isinstance(scored, list) or not scored:
                continue
            best: dict[str, Any] | None = None
            for item in scored:
                if not isinstance(item, dict):
                    continue
                idx = int(item.get("index", -1))
                if idx < 0 or idx >= len(candidates):
                    continue
                total = compute_total_score(item)
                row = {
                    "index": idx,
                    "title": candidates[idx].title,
                    "source": candidates[idx].source,
                    "total_score": total,
                    "reason": str(item.get("reason", "")).strip(),
                    "breakdown": {
                        "name_recognition": int(item.get("name_recognition", 0) or 0),
                        "emotion_curiosity": int(item.get("emotion_curiosity", 0) or 0),
                        "comment_debate": int(item.get("comment_debate", 0) or 0),
                        "visual_appeal": int(item.get("visual_appeal", 0) or 0),
                        "channel_fit_history": int(item.get("channel_fit_history", 0) or 0),
                    },
                }
                if best is None or row["total_score"] > best["total_score"]:
                    best = row
            return best
        except Exception as exc:
            logger.warning("Breaking evaluator issue on %s: %s", model_name, str(exc)[:100])
    return None


def run_breaking_monitor(
    lang: str = "bn",
    min_score: int = DEFAULT_MIN_SCORE,
    max_age_hours: int = 6,
    max_per_day: int = DEFAULT_MAX_PER_DAY,
    dry_run: bool = False,
) -> int:
    lang = (lang or "bn").strip().lower()
    is_en = lang == "en"
    channel_label = "Global Trends" if is_en else "Bangla Trendz"
    config = AgentConfig()
    config.ensure_dirs()

    state = load_breaking_state(config.data_dir, lang)
    if not can_post_breaking_today(state, max_per_day=max_per_day):
        logger.info(
            "[%s] Daily breaking cap already reached (%d/%d for %s). Skipping.",
            channel_label,
            state.get("count", 0),
            max_per_day,
            state.get("date_ist"),
        )
        return 0

    own_history = TopicHistory(config.data_dir / ("history_en.json" if is_en else "history.json"))
    other_history = TopicHistory(config.data_dir / ("history.json" if is_en else "history_en.json"))

    raw = _fetch_ultra_fresh_breaking(max_age_hours=max_age_hours)
    seen: set[str] = set()
    fresh: list[TrendCandidate] = []
    for c in raw:
        tl = c.title.strip().lower()
        if any(b in tl for b in BLOCKED_REGIONS):
            continue
        if tl in seen or own_history.is_covered(c.title) or other_history.is_covered(c.title):
            continue
        seen.add(tl)
        fresh.append(c)

    logger.info("[%s] Found %d fresh unique breaking candidates (last %dh).", channel_label, len(fresh), max_age_hours)
    if not fresh:
        return 0

    best = evaluate_breaking_candidates(config, fresh, lang=lang)
    if not best:
        logger.info("[%s] No breaking score returned; skipping safely.", channel_label)
        return 0

    logger.info(
        "[%s] Top breaking candidate: [%d/50] %s | %s",
        channel_label,
        best["total_score"],
        best["title"],
        best["reason"],
    )

    if best["total_score"] < min_score:
        logger.info(
            "[%s] Below threshold (%d < %d) -> NO upload (staying quiet like a real editor!).",
            channel_label,
            best["total_score"],
            min_score,
        )
        return 0

    if dry_run:
        logger.info("[%s] DRY RUN: Would publish breaking Short: %s (%d/50)", channel_label, best["title"], best["total_score"])
        return 0

    logger.info("[%s] MASSIVE BREAKING NEWS (%d/50)! Triggering ~30s reporter Short immediately...", channel_label, best["total_score"])
    cmd = [
        sys.executable,
        "main.py",
        "--lang",
        lang,
        "--topic",
        best["title"],
        "--breaking",
    ]
    proc = subprocess.run(cmd, cwd=str(config.root_dir))
    if proc.returncode != 0:
        logger.error("[%s] Breaking Short pipeline exited with code %d.", channel_label, proc.returncode)
        return proc.returncode

    record_breaking_post(config.data_dir, lang, best["title"], best["total_score"], best["reason"])
    logger.info("[%s] Breaking Short published & daily cap recorded (1/%d).", channel_label, max_per_day)
    return 0


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="100% Free Big Breaking News Monitor (46+/50, max 1/day)")
    p.add_argument("--lang", choices=["bn", "en"], default="bn")
    p.add_argument("--min-score", type=int, default=DEFAULT_MIN_SCORE)
    p.add_argument("--max-age-hours", type=int, default=6)
    p.add_argument("--max-per-day", type=int, default=DEFAULT_MAX_PER_DAY)
    p.add_argument("--dry-run", action="store_true")
    return p.parse_args()


if __name__ == "__main__":
    a = parse_args()
    raise SystemExit(
        run_breaking_monitor(
            lang=a.lang,
            min_score=a.min_score,
            max_age_hours=a.max_age_hours,
            max_per_day=a.max_per_day,
            dry_run=a.dry_run,
        )
    )
