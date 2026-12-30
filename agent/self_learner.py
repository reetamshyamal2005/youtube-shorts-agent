"""Free Self-Learning Memory with YouTube Analytics v2 Retention Feedback (Bangla Trendz & Global Trends).

100% free: uses YouTube Data API v3 (`youtube.readonly`) + optional YouTube Analytics API v2
(`yt-analytics.readonly`, gracefully skipped if an older token doesn't have that scope yet).
Stores separate channel state in `learnings.json` / `learnings_en.json` and
`agent_brain.json` / `agent_brain_en.json`.
"""

from __future__ import annotations

import json
import logging
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


def _fetch_youtube_analytics_retention(creds: Any, video_ids: list[str]) -> dict[str, dict[str, float]]:
    """Fetch last-28-day per-video retention & conversion from free YouTube Analytics API v2.

    Logs clear actionable diagnostics if `yt-analytics.readonly` scope is missing or the
    YouTube Analytics API is disabled in Google Cloud Console. Retries transient errors cleanly.
    """
    import time

    scopes = set(getattr(creds, "scopes", None) or [])
    if "https://www.googleapis.com/auth/yt-analytics.readonly" not in scopes:
        logger.info(
            "YouTube Analytics retention skipped: token is missing scope "
            "'https://www.googleapis.com/auth/yt-analytics.readonly'. "
            "Run `python setup_auth.py` once on PC and update YOUTUBE_TOKEN_JSON / YOUTUBE_TOKEN_JSON_EN to enable!"
        )
        return {}
    if not video_ids:
        return {}

    from googleapiclient.discovery import build

    ya = build("youtubeAnalytics", "v2", credentials=creds)
    end_d = datetime.now(timezone.utc).date()
    start_d = end_d - timedelta(days=28)
    ids_filter = ",".join(video_ids[:45])

    for attempt in range(3):
        try:
            resp = (
                ya.reports()
                .query(
                    ids="channel==MINE",
                    startDate=start_d.isoformat(),
                    endDate=end_d.isoformat(),
                    dimensions="video",
                    metrics="views,estimatedMinutesWatched,averageViewDuration,averageViewPercentage,likes,comments,shares,subscribersGained",
                    filters=f"video=={ids_filter}",
                    maxResults=50,
                )
                .execute()
            )
            out: dict[str, dict[str, float]] = {}
            for row in resp.get("rows", []) or []:
                if len(row) < 9:
                    continue
                vid = str(row[0])
                out[vid] = {
                    "views": float(row[1] or 0),
                    "minutes_watched": float(row[2] or 0),
                    "avg_view_duration": float(row[3] or 0),
                    "avg_view_pct": float(row[4] or 0),
                    "likes": float(row[5] or 0),
                    "comments": float(row[6] or 0),
                    "shares": float(row[7] or 0),
                    "subscribers_gained": float(row[8] or 0),
                }
            if out:
                logger.info("Loaded real YouTube Analytics retention for %d videos!", len(out))
            else:
                logger.info("YouTube Analytics API reachable, but 0 rows returned for last 28d yet (normal for very new videos).")
            return out
        except Exception as exc:
            err_s = str(exc)
            if "accessNotConfigured" in err_s or "has not been used in project" in err_s or "disabled" in err_s.lower():
                logger.warning(
                    "YouTube Analytics API is disabled in your Google Cloud Console project. "
                    "Enable 'YouTube Analytics API' (free) to unlock retention tracking! Details: %s",
                    err_s[:140],
                )
                return {}
            if attempt < 2:
                wait_s = 2 * (attempt + 1)
                logger.warning("YouTube Analytics transient error (attempt %d/3) — retrying in %ds: %s", attempt + 1, wait_s, err_s[:90])
                time.sleep(wait_s)
            else:
                logger.warning("YouTube Analytics v2 skipped after retries: %s", err_s[:120])
    return {}


def _fetch_youtube_performance_lessons(
    history: list[dict[str, Any]],
    logs: list[dict[str, Any]],
    config: Any = None,
    data_dir: Path | None = None,
    lang: str = "bn",
) -> tuple[list[str], list[dict[str, Any]]]:
    """Read real views/likes/comments + optional Analytics retention & evolve channel brain."""
    video_map = {
        str(e["video_id"]): str(e.get("title") or e.get("topic") or "")
        for e in history[-40:]
        if e.get("video_id")
    }
    if not video_map:
        return [], []

    dur_by_vid: dict[str, float] = {}
    for entry in logs[-80:]:
        evid = str(entry.get("video_id") or "")
        if evid and float(entry.get("duration_sec", 0) or 0) > 0:
            dur_by_vid[evid] = float(entry["duration_sec"])

    source_map = {
        str(e["video_id"]): str(e.get("source", "unknown"))
        for e in history[-40:]
        if e.get("video_id")
    }

    try:
        from googleapiclient.discovery import build

        from agent.brain import engagement_score, update_brain
        from agent.config import AgentConfig
        from agent.youtube_uploader import _load_credentials

        cfg = config if config is not None else AgentConfig()
        creds = _load_credentials(cfg, allow_interactive=False)
        if not creds or not creds.valid:
            return [], []

        yt = build("youtube", "v3", credentials=creds)
        vid_list = list(video_map.keys())[:45]
        resp = yt.videos().list(part="statistics", id=",".join(vid_list)).execute()
        retention_map = _fetch_youtube_analytics_retention(creds, vid_list)

        video_rows: list[dict[str, Any]] = []
        for item in resp.get("items", []):
            vid = item.get("id", "")
            stats = item.get("statistics", {})
            ret = retention_map.get(vid, {})
            row: dict[str, Any] = {
                "video_id": vid,
                "title": video_map.get(vid, ""),
                "source": source_map.get(vid, "unknown"),
                "views": int(stats.get("viewCount", 0) or 0),
                "likes": int(stats.get("likeCount", 0) or 0),
                "comments": int(stats.get("commentCount", 0) or 0),
                "shares": int(ret.get("shares", 0) or 0),
                "subscribers_gained": int(ret.get("subscribers_gained", 0) or 0),
                "avg_view_duration": round(float(ret.get("avg_view_duration", 0.0) or 0.0), 1),
                "avg_view_pct": round(float(ret.get("avg_view_pct", 0.0) or 0.0), 1),
                "duration_sec": round(dur_by_vid.get(vid, 0.0), 1),
            }
            row["score"] = engagement_score(row)
            video_rows.append(row)

        if not video_rows:
            return [], []

        brain: dict[str, Any] = {}
        if data_dir is not None:
            brain = update_brain(data_dir, video_stats=video_rows, lang=lang)

        ranked = sorted(video_rows, key=lambda r: float(r.get("score", 0)), reverse=True)
        top_lines = [
            (
                f"'{r['title'][:52]}' ({r['views']}v, {r['likes']}l, {r['comments']}c"
                + (f", ret={r['avg_view_pct']:.0f}%" if r["avg_view_pct"] > 0 else "")
                + ")"
            )
            for r in ranked[:3]
        ]
        lessons = [f"Top-performing Shorts on YOUR real channel: {'; '.join(top_lines)}. Emulate their hook energy & curiosity!"]
        avoid = brain.get("avoid_low_performers") or []
        cat_avg = brain.get("category_performance_avg") or {}
        if cat_avg:
            top_cats = ", ".join(list(cat_avg.keys())[:3])
            lessons.append(f"Strongest proven categories so far: {top_cats}.")
        if avoid:
            lessons.append(f"Lower-performing recent categories (only pick if HUGE breaking news): {', '.join(avoid[:3])}.")
        return lessons, video_rows
    except Exception as exc:
        logger.debug("Real YouTube stats skipped: %s", str(exc)[:90])
        return [], []


def update_and_load_learnings(data_dir: Path, config: Any = None, lang: str = "bn") -> str:
    """Analyze run_log.jsonl + channel history + YouTube API/Analytics and persist concise lessons."""
    is_en = (lang or "bn").strip().lower() == "en"
    history_file = data_dir / ("history_en.json" if is_en else "history.json")
    log_file = data_dir / "run_log.jsonl"
    learnings_file = data_dir / ("learnings_en.json" if is_en else "learnings.json")

    history: list[dict[str, Any]] = []
    if history_file.exists():
        try:
            history = json.loads(history_file.read_text(encoding="utf-8"))
        except Exception:
            history = []

    logs: list[dict[str, Any]] = []
    if log_file.exists():
        for line in log_file.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line:
                try:
                    logs.append(json.loads(line))
                except Exception:
                    pass

    recent_titles = [str(e.get("title", "")).strip() for e in history[-5:] if e.get("title")]
    recent_entities = [str(e.get("topic_entity", "")).strip() for e in history[-6:] if e.get("topic_entity")]
    cat_counts = Counter(str(e.get("source", "unknown")) for e in history[-15:])

    avg_dur = 0.0
    match_pct = 0.0
    if logs:
        durs = [float(e.get("duration_sec", 0)) for e in logs[-10:] if float(e.get("duration_sec", 0)) > 0]
        if durs:
            avg_dur = sum(durs) / len(durs)
        tot_s = sum(int(e.get("scenes_total", 0)) for e in logs[-10:])
        ex_s = sum(int(e.get("scenes_exact_media", 0)) for e in logs[-10:])
        if tot_s > 0:
            match_pct = ex_s / tot_s * 100.0

    lessons: list[str] = []
    if recent_titles:
        lessons.append(f"Avoid repeating the style/subject of recent titles: {' | '.join(recent_titles[-3:])}")
    if recent_entities:
        lessons.append(f"Recently covered subjects (pick a fresh angle/entity): {', '.join(recent_entities[-5:])}")
    if avg_dur and avg_dur < 28.0:
        lessons.append(f"Recent average duration was {avg_dur:.1f}s (slightly short). Aim for ~34-38s crisp storytelling.")
    elif avg_dur and avg_dur > 44.0:
        lessons.append(f"Recent average duration was {avg_dur:.1f}s (can lower replay rate). Tighten pacing to ~32-38s.")
    if match_pct and match_pct < 75.0:
        lessons.append("Choose concrete, well-known subjects for `topic_entity` so real licensed photos match cleanly.")
    if cat_counts:
        top_src, top_cnt = cat_counts.most_common(1)[0]
        lessons.append(f"Most used recent source is `{top_src}` ({top_cnt}x) — bring a fresh twist so every Short feels new.")

    yt_lessons, yt_rows = _fetch_youtube_performance_lessons(
        history, logs, config=config, data_dir=data_dir, lang=("en" if is_en else "bn")
    )
    lessons.extend(yt_lessons)

    summary = "\n".join(f"- {l}" for l in lessons) if lessons else ""

    try:
        from agent.history import atomic_write_json

        atomic_write_json(
            learnings_file,
            {
                "lang": "en" if is_en else "bn",
                "total_uploads": len(history),
                "analytics_videos_measured": sum(1 for r in yt_rows if r.get("avg_view_pct", 0) > 0),
                "recent_avg_duration_sec": round(avg_dur, 1),
                "recent_photo_match_pct": round(match_pct, 1),
                "top_recent_source": cat_counts.most_common(1)[0][0] if cat_counts else "",
                "lessons": lessons,
            },
        )
    except Exception as exc:
        logger.debug("Could not persist %s: %s", learnings_file.name, exc)

    return summary
