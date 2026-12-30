"""Zero-cost Cross-Platform Repurpose Pack (Instagram Reels & Facebook Reels captions)."""

from __future__ import annotations

import logging
from pathlib import Path

from agent.script_writer import ShortScript

logger = logging.getLogger(__name__)


def export_crosspost_pack(script: ShortScript, out_path: Path, lang: str = "bn", watch_url: str = "") -> Path:
    """Export a clean .crosspost.txt pack for Instagram Reels & Facebook Reels (0 API cost)."""
    is_en = (lang or "bn").strip().lower() == "en"
    hook = (script.hook_headline or script.title).split("#")[0].strip()
    poll = (script.pinned_comment_text or "").strip()
    short_desc = script.description.split("\n")[0].strip()[:180]
    url_line = f"\nWatch full Short: {watch_url}" if watch_url else ""

    if is_en:
        ig_tags = "#Reels #InstagramReels #WorldNews #GlobalTrends #BreakingNews #Trending"
        fb_tags = "#FacebookReels #WorldNews #GlobalTrends #ViralNews #DailyUpdate"
        cta = "Follow for daily 40-second world updates!"
    else:
        ig_tags = "#Reels #BanglaReels #BanglaNews #Trending #BanglaFacts #Kolkata"
        fb_tags = "#FacebookReels #BanglaNews #BanglaTrendz #TrendingBangla #Viral"
        cta = "প্রতিদিন ৪০ সেকেন্ডে তাজা খবর পেতে Follow করুন!"

    content = (
        f"=== CROSS-PLATFORM REPURPOSE PACK ({'EN' if is_en else 'BN'}) ===\n"
        f"Topic: {script.topic}\n"
        f"Hook Text: {hook}\n"
        f"Winning Title: {script.title}\n"
        f"{url_line}\n\n"
        f"--- INSTAGRAM REELS CAPTION ---\n"
        f"{hook}\n\n"
        f"{short_desc}\n"
        f"{poll}\n\n"
        f"{cta}\n\n"
        f"{ig_tags}\n\n"
        f"--- FACEBOOK REELS CAPTION ---\n"
        f"{hook} — {short_desc}\n\n"
        f"{poll}\n"
        f"{cta}\n\n"
        f"{fb_tags}\n"
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(content, encoding="utf-8")
    logger.info("Exported cross-platform repurpose pack: %s", out_path.name)
    return out_path
