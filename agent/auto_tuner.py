"""Safe Self-Tuning Strategy Engine for Bangla Trendz & Global Trends (100% FREE, bounded & safe).

Safely evolves bounded editing, pacing, duration & hook parameters inside
`data/strategy_config.json` (bn) and `data/strategy_config_en.json` (en) using
real YouTube retention, like-rate, shares, and subscriber conversion data.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

# Hard safe bounds (auto-tuner can NEVER exceed these!)
VOICE_RATE_MIN, VOICE_RATE_MAX = 6, 18
BGM_MIN, BGM_MAX = 0.05, 0.11
SFX_MIN, SFX_MAX = 0.12, 0.24
DUR_MIN, DUR_MAX = 26, 44

DEFAULT_STRATEGY: dict[str, Any] = {
    "version": "2.0-retention-auto-tuned",
    "tuning_cycle": 0,
    "active_editing_preset": "energetic_viral",
    "preferred_voice_rate": "+12%",
    "preferred_bgm_volume": 0.08,
    "preferred_sfx_volume": 0.18,
    "preferred_hook_style": "curiosity_question",
    "preferred_cta_style": "identity_like_plus_ab_comment",
    "preferred_duration_sec": 36,
    "top_categories": [],
    "low_categories": [],
    "notes": [],
}

PRESETS: dict[str, dict[str, Any]] = {
    "energetic_viral": {"voice_rate": 14, "bgm_volume": 0.085, "sfx_volume": 0.20},
    "clean_explainer": {"voice_rate": 10, "bgm_volume": 0.07, "sfx_volume": 0.15},
    "dramatic_reveal": {"voice_rate": 12, "bgm_volume": 0.09, "sfx_volume": 0.22},
}


def _clamp(val: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, val))


def load_and_tune_strategy(data_dir: Path, lang: str = "bn") -> dict[str, Any]:
    """Read channel brain JSON, safely tune preset/duration/hook strategy, persist strategy_config*.json."""
    is_en = (lang or "bn").strip().lower() == "en"
    strategy_file = data_dir / ("strategy_config_en.json" if is_en else "strategy_config.json")
    brain_file = data_dir / ("agent_brain_en.json" if is_en else "agent_brain.json")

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
    cat_avg = brain.get("category_performance_avg") or {}
    ret_by_src = brain.get("retention_by_source") or {}
    win_pat = brain.get("winning_patterns") or {}
    avoid_low = brain.get("avoid_low_performers") or []

    views = int(stats.get("views", 0) or 0)
    likes = int(stats.get("likes", 0) or 0)
    comments = int(stats.get("comments", 0) or 0)

    # Real retention signal when YouTube Analytics API scope is granted
    avg_retention = (sum(float(v) for v in ret_by_src.values()) / len(ret_by_src)) if ret_by_src else 0.0
    like_rate = (likes / views * 100.0) if views > 0 else 0.0

    # Auto-select best hook style from measured winning patterns (fallback to top title)
    hook_avg = win_pat.get("hook_style_avg") or {}
    if hook_avg:
        best_hook = max(hook_avg.items(), key=lambda kv: float(kv[1]))[0]
        hook_map = {
            "question": "curiosity_question",
            "reveal_shock": "secret_or_shock_reveal",
            "statement": "bold_breaking_lead",
        }
        strategy["preferred_hook_style"] = hook_map.get(best_hook, "curiosity_question")
        notes.append(f"Winning hook pattern from real stats: {strategy['preferred_hook_style']}.")
    elif top_videos:
        top_title = str(top_videos[0].get("title", ""))
        if "?" in top_title or "কি" in top_title or "কেন" in top_title:
            strategy["preferred_hook_style"] = "curiosity_question"
            notes.append("Top performer uses a curiosity question — favoring question hooks.")
        elif "!" in top_title or "গোপন" in top_title or "রেকর্ড" in top_title:
            strategy["preferred_hook_style"] = "secret_or_shock_reveal"
            notes.append("Top performer uses a shock/secret angle — favoring reveal hooks.")

    # Auto-pick editing preset & CTA style based on real retention + like-rate
    if avg_retention > 0 and avg_retention < 60.0:
        chosen = "energetic_viral"
        strategy["preferred_duration_sec"] = int(_clamp(30, DUR_MIN, DUR_MAX))
        strategy["preferred_cta_style"] = "fast_ab_poll_question"
        notes.append(f"Measured retention {avg_retention:.1f}% (<60%) — tightening pacing to ~30s.")
    elif avg_retention >= 75.0 or (views >= 200 and like_rate >= 2.5):
        chosen = "clean_explainer"
        strategy["preferred_duration_sec"] = int(_clamp(38, DUR_MIN, DUR_MAX))
        strategy["preferred_cta_style"] = "identity_like_plus_ab_comment"
        notes.append(f"Strong engagement (like={like_rate:.1f}%, ret={avg_retention:.1f}%) — keeping clean_explainer.")
    elif views >= 200 and comments == 0:
        chosen = "energetic_viral"
        strategy["preferred_duration_sec"] = int(_clamp(34, DUR_MIN, DUR_MAX))
        strategy["preferred_cta_style"] = "direct_1_word_debate_question"
        notes.append("Good views but low comments — boosting energetic_viral + 1-word debate CTA.")
    else:
        chosen = "dramatic_reveal"
        strategy["preferred_duration_sec"] = int(_clamp(36, DUR_MIN, DUR_MAX))
        strategy["preferred_cta_style"] = "identity_like_plus_ab_comment"
        notes.append("Using dramatic_reveal preset to maximize 3s hook retention.")

    preset = PRESETS[chosen]
    v_rate = int(_clamp(preset["voice_rate"], VOICE_RATE_MIN, VOICE_RATE_MAX))
    bgm_v = round(_clamp(preset["bgm_volume"], BGM_MIN, BGM_MAX), 3)
    sfx_v = round(_clamp(preset["sfx_volume"], SFX_MIN, SFX_MAX), 3)

    strategy["lang"] = "en" if is_en else "bn"
    strategy["active_editing_preset"] = chosen
    strategy["preferred_voice_rate"] = f"+{v_rate}%"
    strategy["preferred_bgm_volume"] = bgm_v
    strategy["preferred_sfx_volume"] = sfx_v
    strategy["top_categories"] = list(cat_avg.keys())[:4]
    strategy["low_categories"] = list(avoid_low)[:4]
    strategy["tuning_cycle"] = int(strategy.get("tuning_cycle", 0)) + 1
    strategy["last_tuned_utc"] = datetime.now(timezone.utc).isoformat()
    strategy["notes"] = notes

    try:
        data_dir.mkdir(parents=True, exist_ok=True)
        strategy_file.write_text(json.dumps(strategy, ensure_ascii=False, indent=2), encoding="utf-8")
        logger.info(
            "Auto-tuner (%s) cycle #%d: preset=%s | voice=%s | dur=%ds | hook=%s",
            strategy["lang"],
            strategy["tuning_cycle"],
            chosen,
            strategy["preferred_voice_rate"],
            strategy["preferred_duration_sec"],
            strategy["preferred_hook_style"],
        )
    except Exception as exc:
        logger.debug("Could not persist %s: %s", strategy_file.name, exc)

    return strategy
