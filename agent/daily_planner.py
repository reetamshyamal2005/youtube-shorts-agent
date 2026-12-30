"""Nightly 12:00 AM IST Global + India Viral News Planner for Bangla Trendz (100% FREE).

Scans Google Trends (IN, BD, US, GB) + Google News (Top World, Top India, + all 10
universal 50/50 categories), selects the TOP 2 distinct, safe, high-engagement stories
with Gemini, and queues them into `data/daily_queue.json` (1 morning + 1 evening).
"""

from __future__ import annotations

import json
import logging
import random
import urllib.parse
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import feedparser
import requests
from google import genai
from google.genai import types

from agent.config import AgentConfig
from agent.history import TopicHistory
from agent.notifier import send_email_alert
from agent.trend_analyzer import NEWS_CATEGORY_QUERIES, TrendCandidate, _fetch_google_trends

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-7s | %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("daily-planner")

IST = timezone(timedelta(hours=5, minutes=30))

EXTRA_GLOBAL_NEWS_FEEDS: list[tuple[str, str]] = [
    ("world_top", "https://news.google.com/rss/headlines/section/topic/WORLD?hl=en-IN&gl=IN&ceid=IN:en"),
    ("india_top", "https://news.google.com/rss/headlines/section/topic/NATION?hl=en-IN&gl=IN&ceid=IN:en"),
    ("science_top", "https://news.google.com/rss/headlines/section/topic/SCIENCE?hl=en-IN&gl=IN&ceid=IN:en"),
    ("tech_top", "https://news.google.com/rss/headlines/section/topic/TECHNOLOGY?hl=en-IN&gl=IN&ceid=IN:en"),
]


def _is_fresh_entry(entry: Any, max_age_hours: int = 48) -> bool:
    """Return True if an RSS entry was published within `max_age_hours` (or has no timestamp)."""
    pub = entry.get("published_parsed") or entry.get("updated_parsed")
    if not pub:
        return True
    try:
        pub_dt = datetime(*pub[:6], tzinfo=timezone.utc)
        age_hours = (datetime.now(timezone.utc) - pub_dt).total_seconds() / 3600.0
        return -2.0 <= age_hours <= max_age_hours
    except Exception:
        return True


def _fetch_all_sources(config: AgentConfig) -> list[TrendCandidate]:
    raw: list[TrendCandidate] = []
    # 1. Live Google Trends across major countries worldwide (strictly excluding BD & PK!)
    raw.extend(_fetch_google_trends(["IN", "US", "GB", "JP", "KR", "DE", "FR", "AU", "CA", "BR"], max_per_region=4))

    headers = {"User-Agent": "Mozilla/5.0 (compatible; BanglaTrendzPlanner/1.0)"}

    # 2. Top World, India, Science & Tech RSS headlines (fresh last 48h only!)
    for source, url in EXTRA_GLOBAL_NEWS_FEEDS:
        try:
            resp = requests.get(url, headers=headers, timeout=12)
            if resp.status_code != 200:
                continue
            feed = feedparser.parse(resp.text)
            added = 0
            for entry in feed.entries[:10]:
                if added >= 6:
                    break
                if not _is_fresh_entry(entry, max_age_hours=48):
                    continue
                title = (entry.get("title") or "").strip()
                if title:
                    raw.append(
                        TrendCandidate(
                            title=title[:140],
                            source=source,
                            region="GLOBAL" if source == "world_top" else "IN",
                            context=f"[{source}] Top breaking headline (last 48h)",
                            traffic="breaking",
                        )
                    )
                    added += 1
        except Exception as exc:
            logger.debug("Skipped %s: %s", source, exc)

    # 3. All 10 universal 50/50 categories — enforce `when:2d` + <=48h recency check!
    for category, query in NEWS_CATEGORY_QUERIES:
        recent_query = f"{query} when:2d"
        url = f"https://news.google.com/rss/search?q={urllib.parse.quote(recent_query)}&hl=en-IN&gl=IN&ceid=IN:en"
        try:
            resp = requests.get(url, headers=headers, timeout=12)
            if resp.status_code != 200:
                continue
            feed = feedparser.parse(resp.text)
            added = 0
            for entry in feed.entries[:8]:
                if added >= 3:
                    break
                if not _is_fresh_entry(entry, max_age_hours=48):
                    continue
                title = (entry.get("title") or "").strip()
                if title:
                    raw.append(
                        TrendCandidate(
                            title=title[:140],
                            source=f"news_{category}",
                            region="IN",
                            context=f"[{category}] Latest trend (last 48h)",
                            traffic="trending",
                        )
                    )
                    added += 1
        except Exception as exc:
            logger.debug("Skipped %s: %s", category, exc)

    return raw


def _research_topic_context(
    client: genai.Client,
    model_chain: tuple[str, ...],
    topic: str,
    reason: str,
    blocked_regions: tuple[str, ...],
) -> dict[str, Any]:
    """Gather extra free facts/context from Google News RSS + Wikipedia summary before posting."""
    headers = {"User-Agent": "Mozilla/5.0 (compatible; BanglaTrendzPlanner/1.0)"}
    # Strip trailing " - Publisher" for cleaner search query
    clean_query = topic.split(" - ")[0].strip()[:90]
    related_headlines: list[str] = []

    try:
        rss_url = (
            f"https://news.google.com/rss/search?q={urllib.parse.quote(clean_query)}"
            "&hl=en-IN&gl=IN&ceid=IN:en"
        )
        resp = requests.get(rss_url, headers=headers, timeout=12)
        if resp.status_code == 200:
            feed = feedparser.parse(resp.text)
            for entry in feed.entries[:6]:
                t = (entry.get("title") or "").strip()
                if not t:
                    continue
                tl = t.lower()
                if any(b in tl for b in blocked_regions):
                    continue
                if t not in related_headlines:
                    related_headlines.append(t[:160])
    except Exception as exc:
        logger.debug("Research RSS skipped for '%s': %s", clean_query[:40], exc)

    wiki_extract = ""
    try:
        search_resp = requests.get(
            "https://en.wikipedia.org/w/api.php",
            params={
                "action": "query",
                "list": "search",
                "srsearch": clean_query[:60],
                "srlimit": 1,
                "format": "json",
            },
            headers=headers,
            timeout=10,
        )
        if search_resp.status_code == 200:
            hits = search_resp.json().get("query", {}).get("search", [])
            if hits:
                title = hits[0].get("title", "")
                if title:
                    s_resp = requests.get(
                        f"https://en.wikipedia.org/api/rest_v1/page/summary/{urllib.parse.quote(title.replace(' ', '_'))}",
                        headers=headers,
                        timeout=10,
                    )
                    if s_resp.status_code == 200:
                        wiki_extract = str(s_resp.json().get("extract", "")).strip()[:600]
    except Exception as exc:
        logger.debug("Research Wikipedia skipped for '%s': %s", clean_query[:40], exc)

    research_facts = reason
    visual_keywords: list[str] = []
    prompt = (
        "You are a research editor for 'Bangla Trendz' (Indian Bengali YouTube Shorts).\n"
        f"Main News Headline: {topic}\n"
        f"Selection Reason: {reason}\n"
        f"Related Headlines:\n{json.dumps(related_headlines[:5], ensure_ascii=False)}\n"
        f"Background Reference:\n{wiki_extract or 'None'}\n\n"
        "Using ONLY the verified information above (do NOT invent fake statistics or dates), "
        "return STRICT JSON:\n"
        '{"research_facts": "3-5 crisp factual bullet sentences in English for the script writer", '
        '"visual_keywords": ["2-3 specific English photo search keywords"]}'
    )
    for model_name in model_chain:
        try:
            r = client.models.generate_content(
                model=model_name,
                contents=prompt,
                config=types.GenerateContentConfig(response_mime_type="application/json", temperature=0.2),
            )
            parsed = json.loads(r.text)
            facts = str(parsed.get("research_facts", "")).strip()
            kws = parsed.get("visual_keywords")
            if facts:
                research_facts = facts[:1000]
            if isinstance(kws, list):
                visual_keywords = [str(k).strip()[:60] for k in kws if str(k).strip()][:4]
            logger.info("Deep-researched '%s' (%d related headlines, %d keywords).", clean_query[:40], len(related_headlines), len(visual_keywords))
            break
        except Exception as exc:
            logger.debug("Research synthesis failed on %s: %s", model_name, str(exc)[:60])

    return {
        "research_facts": research_facts,
        "related_headlines": related_headlines[:4],
        "visual_keywords": visual_keywords,
        "researched_at_ist": datetime.now(IST).isoformat(),
    }


def run_nightly_plan(lang: str = "bn") -> None:
    lang = (lang or "bn").strip().lower()
    is_en = lang == "en"
    config = AgentConfig()
    config.ensure_dirs()
    channel_label = "Global Trends" if is_en else "Bangla Trendz"
    queue_name = "daily_queue_en.json" if is_en else "daily_queue.json"
    own_history_path = config.data_dir / ("history_en.json" if is_en else "history.json")
    other_history_path = config.data_dir / ("history.json" if is_en else "history_en.json")
    other_queue_path = config.data_dir / ("daily_queue.json" if is_en else "daily_queue_en.json")
    history = TopicHistory(own_history_path)
    other_history = TopicHistory(other_history_path)

    # Plan for the UPCOMING calendar day in IST
    now_ist = datetime.now(IST)
    target_date = (now_ist + timedelta(hours=2)).strftime("%Y-%m-%d")
    logger.info("[%s] Nightly planner scanning ALL World + India sources for %s...", channel_label, target_date)

    other_queued_titles: set[str] = set()
    if other_queue_path.exists():
        try:
            oq = json.loads(other_queue_path.read_text(encoding="utf-8"))
            for sl in ("morning", "evening"):
                tt = str((oq.get(sl) or {}).get("topic", "")).strip().lower()
                if tt:
                    other_queued_titles.add(tt)
        except Exception:
            pass

    raw = _fetch_all_sources(config)
    blocked_regions = ("bangladesh", "pakistan", "dhaka", "karachi", "lahore", "islamabad", "sheikh hasina", "মুহাম্মদ ইউনূস", "বাংলাদেশ", "পাকিস্তান")
    seen: set[str] = set()
    fresh: list[TrendCandidate] = []
    for c in raw:
        k = c.title.strip().lower()
        if any(b in k for b in blocked_regions):
            continue
        if k in seen or k in other_queued_titles or history.is_covered(c.title) or other_history.is_covered(c.title):
            continue
        seen.add(k)
        fresh.append(c)

    logger.info("Collected %d fresh unique candidates (from %d raw items).", len(fresh), len(raw))
    if len(fresh) < 2:
        logger.warning("Too few fresh candidates to build queue; keeping existing queue.")
        return

    # Pure unbiased global-news selection: prioritize breaking top-headline feeds & recency,
    # NO forced category bias — let Gemini pick the world's absolute BIGGEST fresh TOP 2 stories!
    random.shuffle(fresh)

    def _breaking_first(c: TrendCandidate) -> int:
        if c.source in ("world_top", "india_top", "science_top", "tech_top"):
            return 2
        if c.traffic == "breaking":
            return 1
        return 0

    fresh.sort(key=_breaking_first, reverse=True)
    pool = fresh[:60]
    payload = [
        {"index": i, "title": c.title, "source": c.source, "region": c.region}
        for i, c in enumerate(pool)
    ]

    audience_desc = (
        "worldwide English YouTube Shorts viewers (US, UK, Europe, India, Asia)"
        if is_en
        else "Indian Bengali YouTube Shorts viewers (West Bengal / India)"
    )

    radar_block = ""
    radar_path = config.root_dir / "knowledge" / "audience_radar.json"
    if radar_path.exists():
        try:
            radar_all = json.loads(radar_path.read_text(encoding="utf-8"))
            r_key = "global" if is_en else "india_bangla"
            r_data = radar_all.get(r_key) or {}
            radar_block = (
                f"\nAudience Interest Radar for {channel_label} (soft context — do NOT ignore bigger breaking news!):\n"
                f"- Popular People: {', '.join(r_data.get('top_people', [])[:35])}\n"
                f"- Popular Games / Esports: {', '.join(r_data.get('top_games_esports', [])[:20])}\n"
                f"- High-Interest Themes: {'; '.join(r_data.get('high_engagement_themes', [])[:10])}\n"
            )
        except Exception:
            radar_block = ""

    prompt = (
        f"You are the Chief Editor & Audience-Retention Analyst for '{channel_label}' ({audience_desc}).\n"
        f"{radar_block}"
        "From these live fresh 48h WORLD + INDIA headlines, FIRST shortlist the top 6 most promising stories "
        "and SCORE each one on 4 REAL Public-Interest signals (each 1-10, total out of 40):\n"
        "  1. `name_recognition` (1-10): Does an ordinary Shorts viewer instantly recognize the star/brand/subject? (e.g. Ronaldo, Messi, Kohli, ISRO, NASA, iPhone, GTA, Elon Musk = 9-10; obscure names/committees = 2-3)\n"
        "  2. `emotion_curiosity` (1-10): Does it spark awe, pride, rivalry, shock, or urgent curiosity? (dry geopolitics/diplomatic statements = low)\n"
        "  3. `comment_debate` (1-10): Will viewers like, debate, pick a side, or share it with friends?\n"
        "  4. `visual_appeal` (1-10): Are crisp, recognizable real photos widely available for it?\n"
        "Then pick the **TOP 2 DISTINCT stories with the HIGHEST total score (out of 40)**:\n"
        "- `morning_index`: #1 highest public-interest score.\n"
        "- `evening_index`: #2 highest public-interest score (DIFFERENT story/topic than morning!).\n"
        "Rules:\n"
        "- NO fixed category lock, NO gender filtering.\n"
        "- STRICTLY EXCLUDE any Bangladesh or Pakistan news.\n"
        "- Avoid graphic violence, hate speech, defamation, or partisan political fights.\n"
        "Return STRICT JSON ONLY:\n"
        '{"shortlist": [{"index": 0, "total_score": 36, "why": "..."}], '
        '"morning_index": 0, "morning_score": 36, "morning_reason": "...", '
        '"evening_index": 1, "evening_score": 34, "evening_reason": "..."}\n\n'
        f"Candidates:\n{json.dumps(payload, ensure_ascii=False, indent=2)}"
    )

    client = genai.Client(api_key=config.gemini_api_key)
    result: dict[str, Any] | None = None
    for model_name in (config.gemini_model, "gemini-3.5-flash-lite", "gemini-3.6-flash", "gemini-3.7-flash", "gemini-3.8-flash"):
        try:
            resp = client.models.generate_content(
                model=model_name,
                contents=prompt,
                config=types.GenerateContentConfig(response_mime_type="application/json", temperature=0.25),
            )
            result = json.loads(resp.text)
            logger.info("Planner scored public interest & selected TOP 2 via %s!", model_name)
            break
        except Exception as exc:
            logger.warning("Planner model %s busy: %s", model_name, str(exc)[:80])

    if not result:
        m_idx, e_idx = 0, 1
        m_score, e_score = 0, 0
        m_reason, e_reason = "Fallback top candidate", "Fallback second candidate"
    else:
        m_idx = max(0, min(len(pool) - 1, int(result.get("morning_index", 0))))
        e_idx = max(0, min(len(pool) - 1, int(result.get("evening_index", 1))))
        if e_idx == m_idx:
            e_idx = (m_idx + 1) % len(pool)
        m_score = int(result.get("morning_score", 0) or 0)
        e_score = int(result.get("evening_score", 0) or 0)
        m_reason = str(result.get("morning_reason", "")).strip()
        e_reason = str(result.get("evening_reason", "")).strip()
        logger.info("Public-Interest Scores -> Morning: %d/40 | Evening: %d/40", m_score, e_score)

    model_chain = (
        config.gemini_model,
        "gemini-3.5-flash-lite",
        "gemini-3.6-flash",
        "gemini-3.7-flash",
        "gemini-3.8-flash",
    )
    morning_topic = pool[m_idx].title
    evening_topic = pool[e_idx].title

    logger.info("Pre-researching extra verified facts & context for TOP 2 stories...")
    m_research = _research_topic_context(client, model_chain, morning_topic, m_reason, blocked_regions)
    e_research = _research_topic_context(client, model_chain, evening_topic, e_reason, blocked_regions)

    queue = {
        "date": target_date,
        "generated_at_ist": now_ist.isoformat(),
        "candidates_scanned": len(raw),
        "morning": {
            "topic": morning_topic,
            "source": pool[m_idx].source,
            "region": pool[m_idx].region,
            "public_interest_score": m_score,
            "reason": m_reason,
            **m_research,
            "posted": False,
        },
        "evening": {
            "topic": evening_topic,
            "source": pool[e_idx].source,
            "region": pool[e_idx].region,
            "public_interest_score": e_score,
            "reason": e_reason,
            **e_research,
            "posted": False,
        },
    }

    q_path = config.data_dir / queue_name
    q_path.write_text(json.dumps(queue, ensure_ascii=False, indent=2), encoding="utf-8")
    logger.info("[%s] Saved researched TOP 2 queue to %s:", channel_label, q_path.name)
    logger.info("  MORNING: %s (%s)", queue["morning"]["topic"], queue["morning"]["source"])
    logger.info("  EVENING: %s (%s)", queue["evening"]["topic"], queue["evening"]["source"])

    # Optional 100% free Gmail SMTP summary (activates once SMTP_USER + SMTP_PASS secrets are set)
    m = queue["morning"]
    e = queue["evening"]
    email_subject = f"[{channel_label}] {target_date} TOP 2 Shorts Plan (Morning + Evening)"
    email_body = (
        f"Hi! Here are the researched TOP 2 viral stories for {channel_label} ({target_date}):\n"
        f"(Scanned: {len(raw)} fresh 48h stories | Bangladesh & Pakistan excluded | Cross-channel deduplicated)\n\n"
        f"🌅 1) Morning Post (~08:30 AM IST) | Public Interest: {m.get('public_interest_score', 'N/A')}/40\n"
        f"Title: {m['topic']}\n"
        f"Source: {m['source']} | Region: {m['region']}\n"
        f"Description / Why Viral: {m['reason']}\n"
        f"Research Facts:\n{m.get('research_facts', 'N/A')}\n"
        f"Photo Keywords: {', '.join(m.get('visual_keywords') or []) or 'Auto'}\n\n"
        f"🌆 2) Evening Post (~06:30 PM IST) | Public Interest: {e.get('public_interest_score', 'N/A')}/40\n"
        f"Title: {e['topic']}\n"
        f"Source: {e['source']} | Region: {e['region']}\n"
        f"Description / Why Viral: {e['reason']}\n"
        f"Research Facts:\n{e.get('research_facts', 'N/A')}\n"
        f"Photo Keywords: {', '.join(e.get('visual_keywords') or []) or 'Auto'}\n\n"
        f"— {channel_label} Super Agent"
    )
    send_email_alert(email_subject, email_body)


if __name__ == "__main__":
    import argparse

    _p = argparse.ArgumentParser()
    _p.add_argument("--lang", choices=["bn", "en"], default="bn")
    _a = _p.parse_args()
    run_nightly_plan(lang=_a.lang)
