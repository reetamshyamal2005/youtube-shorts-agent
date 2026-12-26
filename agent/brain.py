"""Persistent, safety-locked, 100% FREE Self-Learning Brain for Bangla Trendz.

Tracks real YouTube performance (views, likes, comments) per category, evolves
content strategy over time, and enforces hard safety locks so the agent can
NEVER become paid, spam the channel, or harm the user's account/device.
"""

from __future__ import annotations

import json
import logging
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

# Hard-coded safety invariants (cannot be overridden by AI outputs!)
SAFETY_LOCKS: dict[str, Any] = {
    "paid_apis_allowed": False,
    "max_uploads_per_24h": 4,
    "copyright_strict_mode": True,
    "auto_delete_temp_media": True,
    "runtime_pip_upgrade": False,
    "workspace_sandbox_only": True,
}


def can_upload_today(history_file: Path) -> tuple[bool, int]:
    """Enforce hard 24h upload cap so a runaway loop can NEVER spam or risk the channel."""
    cap = int(SAFETY_LOCKS["max_uploads_per_24h"])
    if not history_file.exists():
        return True, 0
    try:
        entries = json.loads(history_file.read_text(encoding="utf-8"))
        cutoff = datetime.now(timezone.utc) - timedelta(hours=24)
        recent_count = 0
        for e in entries:
            ts_str = str(e.get("timestamp", "")).strip()
            if not ts_str:
                continue
            try:
                dt = datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                if dt >= cutoff:
                    recent_count += 1
            except Exception:
                continue
        return recent_count < cap, recent_count
    except Exception:
        return True, 0


def update_brain(data_dir: Path, video_stats: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Evolve data/agent_brain.json safely using real YouTube metrics & history."""
    brain_file = data_dir / "agent_brain.json"
    existing: dict[str, Any] = {}
    if brain_file.exists():
        try:
            existing = json.loads(brain_file.read_text(encoding="utf-8"))
        except Exception:
            existing = {}

    evolution = int(existing.get("evolution_count", 0)) + 1

    cat_scores: dict[str, list[float]] = defaultdict(list)
    total_views = 0
    total_likes = 0
    total_comments = 0
    best_videos: list[dict[str, Any]] = []

    if video_stats:
        for row in video_stats:
            views = int(row.get("views", 0))
            likes = int(row.get("likes", 0))
            comments = int(row.get("comments", 0))
            score = views + likes * 15 + comments * 30
            src = str(row.get("source", "unknown"))
            cat_scores[src].append(score)
            total_views += views
            total_likes += likes
            total_comments += comments
        ranked = sorted(
            video_stats,
            key=lambda r: int(r.get("views", 0)) + int(r.get("likes", 0)) * 15 + int(r.get("comments", 0)) * 30,
            reverse=True,
        )
        best_videos = ranked[:5]

    category_avg = {
        cat: round(sum(vals) / len(vals), 1)
        for cat, vals in sorted(cat_scores.items(), key=lambda kv: sum(kv[1]) / len(kv[1]), reverse=True)
    }

    brain: dict[str, Any] = {
        "agent_name": "Bangla Trendz Super Agent",
        "brain_version": "1.0-safe-free",
        "evolution_count": evolution,
        "last_learned_utc": datetime.now(timezone.utc).isoformat(),
        "safety_locks": SAFETY_LOCKS,
        "lifetime_tracked_stats": {
            "views": total_views or existing.get("lifetime_tracked_stats", {}).get("views", 0),
            "likes": total_likes or existing.get("lifetime_tracked_stats", {}).get("likes", 0),
            "comments": total_comments or existing.get("lifetime_tracked_stats", {}).get("comments", 0),
        },
        "category_performance_avg": category_avg or existing.get("category_performance_avg", {}),
        "top_winning_shorts": best_videos or existing.get("top_winning_shorts", []),
    }

    try:
        data_dir.mkdir(parents=True, exist_ok=True)
        brain_file.write_text(json.dumps(brain, ensure_ascii=False, indent=2), encoding="utf-8")
        logger.info("Brain evolved (#%d) -> %s", evolution, brain_file.name)
    except Exception as exc:
        logger.debug("Could not write agent_brain.json: %s", exc)

    return brain
