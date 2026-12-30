"""Optional 100% FREE Telegram / Discord / Gmail SMTP alerts for Bangla Trendz.

Uses only stdlib (`smtplib`) + existing `requests`. Silently skips when env vars are empty.
"""

from __future__ import annotations

import logging
import os
import smtplib
import ssl
from email.message import EmailMessage
from pathlib import Path

import requests

logger = logging.getLogger(__name__)


def send_email_alert(subject: str, body: str, attachment_path: Path | None = None) -> bool:
    """Send a free email via Gmail SMTP SSL using App Password env vars (with optional PDF attachment).

    Required env vars (keep in GitHub Secrets / .env, never commit!):
      - SMTP_USER: sender Gmail address
      - SMTP_PASS: 16-char Google App Password
      - ALERT_EMAIL_TO: recipient email (defaults to SMTP_USER if unset)
    """
    smtp_user = os.getenv("SMTP_USER", "").strip()
    smtp_pass = os.getenv("SMTP_PASS", "").strip()
    to_addr = os.getenv("ALERT_EMAIL_TO", "").strip() or smtp_user
    if not (smtp_user and smtp_pass and to_addr):
        return False

    smtp_host = os.getenv("SMTP_HOST", "smtp.gmail.com").strip() or "smtp.gmail.com"
    smtp_port = int(os.getenv("SMTP_PORT", "465") or "465")

    msg = EmailMessage()
    msg["Subject"] = subject[:180]
    msg["From"] = smtp_user
    msg["To"] = to_addr
    msg.set_content(body)

    if attachment_path and Path(attachment_path).exists():
        ap = Path(attachment_path)
        subtype = "pdf" if ap.suffix.lower() == ".pdf" else "octet-stream"
        msg.add_attachment(
            ap.read_bytes(),
            maintype="application" if subtype == "pdf" else "application",
            subtype=subtype,
            filename=ap.name,
        )

    try:
        context = ssl.create_default_context()
        with smtplib.SMTP_SSL(smtp_host, smtp_port, context=context, timeout=15) as server:
            server.login(smtp_user, smtp_pass)
            server.send_message(msg)
        logger.info("Nightly email summary sent successfully.")
        return True
    except Exception as exc:
        logger.warning("Email alert skipped: %s", str(exc)[:100])
        return False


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
