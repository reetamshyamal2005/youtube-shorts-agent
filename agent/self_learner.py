"""Lightweight self-learning memory that analyzes past runs and feeds lessons back into Gemini.

100% free, local JSON only (data/learnings.json). Never requires extra API keys or OAuth scopes.
"""

from __future__ import annotations

import json
import logging
from collections import Counter
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


def _fetch_youtube_performance_lessons(history: list[dict[str, Any]], config: Any = None) -> list[str]:
    """Read real views/likes/comments of our recent uploads (1 free API quota unit!).

    Gracefully returns [] if token doesn't yet have `youtube.readonly` scope.
    """
    video_map = {
        str(e["video_id"]): str(e.get("title") or e.get("topic") or "")
        for e in history[-40:]
        if e.get("video_id")
    }
    if not video_map:
        return []
    try:
        from googleapiclient.discovery import build

        from agent.config import AgentConfig
        from agent.youtube_uploader import _load_credentials

        cfg = config if config is not None else AgentConfig()
        creds = _load_credentials(cfg, allow_interactive=False)
        if not creds or not creds.valid:
            return []
        yt = build("youtube", "v3", credentials=creds)
        ids = ",".join(list(video_map.keys())[:45])
        resp = yt.videos().list(part="statistics", id=ids).execute()
        video_rows: list[dict[str, Any]] = []
        source_map = {
            str(e["video_id"]): str(e.get("source", "unknown"))
            for e in history[-40:]
            if e.get("video_id")
        }
        ranked: list[tuple[int, int, int, int, str]] = []
        for item in resp.get("items", []):
            vid = item.get("id", "")
            st = item.get("statistics", {})
            views = int(st.get("viewCount") or 0)
            likes = int(st.get("likeCount") or 0)
            comments = int(st.get("commentCount") or 0)
            eng_score = views + likes * 15 + comments * 30
            title = video_map.get(vid, vid)
            ranked.append((eng_score, views, likes, comments, title))
            video_rows.append(
                {
                    "video_id": vid,
                    "source": source_map.get(vid, "unknown"),
                    "title": title[:80],
                    "views": views,
                    "likes": likes,
                    "comments": comments,
                }
            )
        # Evolve the persistent safety-locked brain file with real YouTube metrics!
        try:
            from agent.brain import update_brain

            update_brain(cfg.data_dir, video_rows)
        except Exception:
            pass
        if not ranked:
            return []
        ranked.sort(key=lambda x: x[0], reverse=True)
        top_lines = [
            f"'{title[:55]}' ({views} views, {likes} likes, {comments} comments)"
            for _, views, likes, comments, title in ranked[:3]
        ]
        return [f"Top-performing Shorts on YOUR real channel: {'; '.join(top_lines)}. Emulate their hook energy & engagement!"]
    except Exception as exc:
        logger.debug("Real YouTube stats skipped (re-auth with youtube.readonly to enable): %s", str(exc)[:90])
        return []


def update_and_load_learnings(data_dir: Path, config: Any = None, lang: str = "bn") -> str:
    """Analyze run_log.jsonl + channel history and return concise improvement notes for the next Short."""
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

    # Formulate concise actionable feedback like a human creator reviewing their own channel
    lessons: list[str] = []
    if recent_titles:
        lessons.append(f"Avoid repeating the style/subject of recent titles: {' | '.join(recent_titles[-3:])}")
    if recent_entities:
        lessons.append(f"Recently covered subjects (pick a fresh angle/entity): {', '.join(recent_entities[-5:])}")
    if avg_dur and avg_dur < 28.0:
        lessons.append(f"Recent average duration was {avg_dur:.1f}s (slightly short). Aim for ~34-38s crisp storytelling.")
    elif avg_dur and avg_dur > 46.0:
        lessons.append(f"Recent average duration was {avg_dur:.1f}s (can lower replay rate). Tighten pacing to ~34-38s.")
    if match_pct and match_pct < 75.0:
        lessons.append("Choose concrete, well-known subjects for `topic_entity` so real licensed photos match cleanly.")
    if cat_counts:
        top_src, top_cnt = cat_counts.most_common(1)[0]
        lessons.append(f"Most used recent source is `{top_src}` ({top_cnt}x) — bring a fresh twist so every Short feels new.")

    # Pull REAL views, likes & comments from YouTube Data API v3 when `youtube.readonly` is authorized!
    lessons.extend(_fetch_youtube_performance_lessons(history, config=config))

    summary = "\n".join(f"- {l}" for l in lessons) if lessons else ""

    try:
        learnings_file.write_text(
            json.dumps(
                {
                    "total_uploads": len(history),
                    "recent_avg_duration_sec": round(avg_dur, 1),
                    "recent_photo_match_pct": round(match_pct, 1),
                    "top_recent_source": cat_counts.most_common(1)[0][0] if cat_counts else "",
                    "lessons": lessons,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
    except Exception as exc:
        logger.debug("Could not persist learnings.json: %s", exc)

    return summary
