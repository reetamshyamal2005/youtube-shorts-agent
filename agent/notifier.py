"""Optional 100% FREE Telegram / Discord run alerts for Bangla Trendz.

Uses only the existing `requests` library. Silently skips when env vars are empty.
"""

from __future__ import annotations

import logging
import os

import requests

logger = logging.getLogger(__name__)


def send_alert(message: str) -> None:
    """Send a short upload/error notification to Telegram and/or Discord if configured."""
    tg_token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    tg_chat = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    discord_url = os.getenv("DISCORD_WEBHOOK_URL", "").strip()

    if tg_token and tg_chat:
        try:
            requests.post(
                f"https://api.telegram.org/bot{tg_token}/sendMessage",
                json={"chat_id": tg_chat, "text": message[:3900], "disable_web_page_preview": False},
                timeout=10,
            )
        except Exception as exc:
            logger.debug("Telegram alert skipped: %s", str(exc)[:80])

    if discord_url:
        try:
            requests.post(discord_url, json={"content": message[:1900]}, timeout=10)
        except Exception as exc:
            logger.debug("Discord alert skipped: %s", str(exc)[:80])
