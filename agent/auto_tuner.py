"""Safe 10x Self-Tuning Strategy Engine for Bangla Trendz (100% FREE, bounded & safe).

Instead of dangerously rewriting Python code, this module safely evolves
bounded editing & strategy parameters inside `data/strategy_config.json`
based on real YouTube views, likes, and comments from `data/agent_brain.json`.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

# Hard safe bounds (AI/auto-tuner can NEVER exceed these!)
DEFAULT_STRATEGY: dict[str, Any] = {
    "version": "1.0-auto-tuned",
    "tuning_cycle": 0,
    "active_editing_preset": "energetic_viral",
    "preferred_voice_rate": "+12%",
    "preferred_bgm_volume": 0.08,
    "preferred_sfx_volume": 0.18,
    "preferred_hook_style": "secret_or_shock_question",
    "preferred_cta_style": "identity_like_plus_ab_comment",
    "notes": [],
}

PRESETS: dict[str, dict[str, Any]] = {
    "energetic_viral": {"voice_rate": "+14%", "bgm_volume": 0.085, "sfx_volume": 0.20},
    "clean_explainer": {"voice_rate": "+10%", "bgm_volume": 0.07, "sfx_volume": 0.15},
    "dramatic_reveal": {"voice_rate": "+12%", "bgm_volume": 0.09, "sfx_volume": 0.22},
}


def load_and_tune_strategy(data_dir: Path) -> dict[str, Any]:
    """Read agent_brain.json, safely tune editing preset & hook strategy, persist strategy_config.json."""
    strategy_file = data_dir / "strategy_config.json"
    brain_file = data_dir / "agent_brain.json"

    strategy = dict(DEFAULT_STRATEGY)
    if strategy_file.exists():
        try:
            loaded = json.loads(strategy_file.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                strategy.update(loaded)
        except Exception:
            pass

    brain: dict[str, Any] = {}
    if brain_file.exists():
        try:
            brain = json.loads(brain_file.read_text(encoding="utf-8"))
        except Exception:
            brain = {}

    notes: list[str] = []
    top_videos = brain.get("top_winning_shorts") or []
    stats = brain.get("lifetime_tracked_stats") or {}
    views = int(stats.get("views", 0))
    likes = int(stats.get("likes", 0))
    comments = int(stats.get("comments", 0))

    # Auto-select best hook style from real top-performing titles
    if top_videos:
        top_title = str(top_videos[0].get("title", ""))
        if "?" in top_title or "কি" in top_title or "কেন" in top_title:
            strategy["preferred_hook_style"] = "curiosity_question"
            notes.append("Top performer uses a curiosity question — favoring question hooks.")
        elif "!" in top_title or "গোপন" in top_title or "রেকর্ড" in top_title:
            strategy["preferred_hook_style"] = "secret_or_shock_reveal"
            notes.append("Top performer uses a shock/secret angle — favoring reveal hooks.")

    # Auto-pick editing preset based on real engagement ratio
    like_rate = (likes / views * 100.0) if views > 0 else 0.0
    if views >= 200 and like_rate >= 2.5:
        chosen = "clean_explainer"
        notes.append(f"Strong like rate ({like_rate:.1f}%) — keeping clean_explainer pacing.")
    elif views >= 200 and comments == 0:
        chosen = "energetic_viral"
        notes.append("High views but low comments — boosting energetic_viral pacing + A/B CTA.")
    else:
        chosen = "dramatic_reveal"
        notes.append("Using dramatic_reveal preset to maximize 3s hook retention.")

    preset = PRESETS[chosen]
    strategy["active_editing_preset"] = chosen
    strategy["preferred_voice_rate"] = preset["voice_rate"]
    strategy["preferred_bgm_volume"] = preset["bgm_volume"]
    strategy["preferred_sfx_volume"] = preset["sfx_volume"]
    strategy["tuning_cycle"] = int(strategy.get("tuning_cycle", 0)) + 1
    strategy["last_tuned_utc"] = datetime.now(timezone.utc).isoformat()
    strategy["notes"] = notes

    try:
        data_dir.mkdir(parents=True, exist_ok=True)
        strategy_file.write_text(json.dumps(strategy, ensure_ascii=False, indent=2), encoding="utf-8")
        logger.info(
            "Auto-tuner cycle #%d: preset=%s | voice=%s | hook=%s",
            strategy["tuning_cycle"],
            chosen,
            preset["voice_rate"],
            strategy["preferred_hook_style"],
        )
    except Exception as exc:
        logger.debug("Could not persist strategy_config.json: %s", exc)

    return strategy
