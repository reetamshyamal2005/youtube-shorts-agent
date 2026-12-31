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


def engagement_score(row: dict[str, Any]) -> float:
    """Compute engagement score factoring views, likes, comments, shares, subs & retention."""
    views = int(row.get("views", 0) or 0)
    likes = int(row.get("likes", 0) or 0)
    comments = int(row.get("comments", 0) or 0)
    shares = int(row.get("shares", 0) or 0)
    subs = int(row.get("subscribers_gained", 0) or 0)
    avg_pct = float(row.get("avg_view_pct", 0.0) or 0.0)
    base = views + likes * 15 + comments * 30 + shares * 40 + subs * 80
    # Boost videos with real measured retention (avg_view_pct > 0)
    if avg_pct > 0:
        retention_mult = max(0.6, min(1.8, avg_pct / 65.0))
        base *= retention_mult
    return round(base, 1)


def update_brain(
    data_dir: Path,
    video_stats: list[dict[str, Any]] | None = None,
    lang: str = "bn",
) -> dict[str, Any]:
    """Evolve channel brain JSON safely using real YouTube metrics, retention & history."""
    is_en = (lang or "bn").strip().lower() == "en"
    brain_file = data_dir / ("agent_brain_en.json" if is_en else "agent_brain.json")
    agent_name = "Global Trends Super Agent" if is_en else "Bangla Trendz Super Agent"
    existing: dict[str, Any] = {}
    if brain_file.exists():
        try:
            existing = json.loads(brain_file.read_text(encoding="utf-8"))
        except Exception:
            existing = {}

    evolution = int(existing.get("evolution_count", 0)) + 1

    cat_scores: dict[str, list[float]] = defaultdict(list)
    cat_retention: dict[str, list[float]] = defaultdict(list)
    title_len_scores: dict[str, list[float]] = defaultdict(list)
    dur_bucket_scores: dict[str, list[float]] = defaultdict(list)
    hook_scores: dict[str, list[float]] = defaultdict(list)
    total_views = 0
    total_likes = 0
    total_comments = 0
    total_shares = 0
    total_subs_gained = 0
    best_videos: list[dict[str, Any]] = []

    if video_stats:
        for row in video_stats:
            views = int(row.get("views", 0) or 0)
            likes = int(row.get("likes", 0) or 0)
            comments = int(row.get("comments", 0) or 0)
            shares = int(row.get("shares", 0) or 0)
            subs = int(row.get("subscribers_gained", 0) or 0)
            avg_pct = float(row.get("avg_view_pct", 0.0) or 0.0)
            score = engagement_score(row)
            row["score"] = score

            src = str(row.get("source", "unknown"))
            cat_scores[src].append(score)
            if avg_pct > 0:
                cat_retention[src].append(avg_pct)

            title = str(row.get("title", "")).strip()
            clean_len = len(title.replace("#Shorts", "").strip())
            if clean_len <= 42:
                t_bucket = "short_<=42"
            elif clean_len <= 62:
                t_bucket = "sweet_43_62"
            else:
                t_bucket = "long_>62"
            title_len_scores[t_bucket].append(score)

            if "?" in title or "কি" in title or "কেন" in title:
                hook_scores["question"].append(score)
            elif "!" in title or "গোপন" in title or "secret" in title.lower():
                hook_scores["reveal_shock"].append(score)
            else:
                hook_scores["statement"].append(score)

            dur = float(row.get("duration_sec", 0.0) or 0.0)
            if dur > 0:
                if dur < 30:
                    d_bucket = "<30s"
                elif dur <= 42:
                    d_bucket = "30_42s"
                else:
                    d_bucket = ">42s"
                dur_bucket_scores[d_bucket].append(score)

            total_views += views
            total_likes += likes
            total_comments += comments
            total_shares += shares
            total_subs_gained += subs

        ranked = sorted(video_stats, key=lambda r: float(r.get("score", 0)), reverse=True)
        best_videos = ranked[:6]

    category_avg = {
        cat: round(sum(vals) / len(vals), 1)
        for cat, vals in sorted(cat_scores.items(), key=lambda kv: sum(kv[1]) / len(kv[1]), reverse=True)
    }
    retention_by_source = {
        cat: round(sum(vals) / len(vals), 1)
        for cat, vals in sorted(cat_retention.items(), key=lambda kv: sum(kv[1]) / len(kv[1]), reverse=True)
    }
    overall_avg = (sum(category_avg.values()) / len(category_avg)) if category_avg else 0.0
    top_sources_list = list(category_avg.keys())[:4]
    top_sources_set = set(top_sources_list)
    winning_patterns = {
        "top_sources": top_sources_list,
        "title_length_avg": {k: round(sum(v) / len(v), 1) for k, v in title_len_scores.items()},
        "hook_style_avg": {k: round(sum(v) / len(v), 1) for k, v in hook_scores.items()},
        "duration_bucket_avg": {k: round(sum(v) / len(v), 1) for k, v in dur_bucket_scores.items()},
    }
    # Never contradict top_sources by listing the same category as low-performing!
    avoid_low_performers = [
        cat for cat, avg in category_avg.items()
        if cat not in top_sources_set and overall_avg > 0 and avg < overall_avg * 0.45 and len(cat_scores[cat]) >= 2
    ]

    brain: dict[str, Any] = {
        "agent_name": agent_name,
        "lang": "en" if is_en else "bn",
        "brain_version": "2.0-retention-free",
        "evolution_count": evolution,
        "last_learned_utc": datetime.now(timezone.utc).isoformat(),
        "safety_locks": SAFETY_LOCKS,
        "lifetime_tracked_stats": {
            "views": total_views or existing.get("lifetime_tracked_stats", {}).get("views", 0),
            "likes": total_likes or existing.get("lifetime_tracked_stats", {}).get("likes", 0),
            "comments": total_comments or existing.get("lifetime_tracked_stats", {}).get("comments", 0),
            "shares": total_shares or existing.get("lifetime_tracked_stats", {}).get("shares", 0),
            "subscribers_gained": total_subs_gained or existing.get("lifetime_tracked_stats", {}).get("subscribers_gained", 0),
        },
        "category_performance_avg": category_avg or existing.get("category_performance_avg", {}),
        "retention_by_source": retention_by_source or existing.get("retention_by_source", {}),
        "winning_patterns": winning_patterns if video_stats else existing.get("winning_patterns", {}),
        "avoid_low_performers": avoid_low_performers if video_stats else existing.get("avoid_low_performers", []),
        "top_winning_shorts": best_videos or existing.get("top_winning_shorts", []),
    }

    try:
        from agent.history import atomic_write_json

        atomic_write_json(brain_file, brain)
        logger.info("Brain evolved (#%d, %s) -> %s", evolution, brain["lang"], brain_file.name)
    except Exception as exc:
        logger.debug("Could not write %s: %s", brain_file.name, exc)

    return brain
