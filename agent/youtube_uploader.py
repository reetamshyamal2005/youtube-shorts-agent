"""Uploads finished Shorts to YouTube using the official free YouTube Data API v3."""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Any

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

from agent.config import AgentConfig
from agent.script_writer import ShortScript

logger = logging.getLogger(__name__)

SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
    "https://www.googleapis.com/auth/yt-analytics.readonly",
    "https://www.googleapis.com/auth/youtube.force-ssl",
]


def _load_credentials(config: AgentConfig, allow_interactive: bool = False) -> Credentials:
    creds: Credentials | None = None

    # 1. Prefer GitHub Actions / environment secret if present (keep token's own scopes so old tokens never break!)
    env_var = getattr(config, "token_env_var", "YOUTUBE_TOKEN_JSON") or "YOUTUBE_TOKEN_JSON"
    env_token = os.getenv(env_var, "").strip()
    if env_token:
        info = json.loads(env_token)
        token_scopes = info.get("scopes") or SCOPES
        creds = Credentials.from_authorized_user_info(info, token_scopes)
    elif config.token_file.exists():
        info = json.loads(config.token_file.read_text(encoding="utf-8"))
        token_scopes = info.get("scopes") or SCOPES
        creds = Credentials.from_authorized_user_info(info, token_scopes)

    # 2. Refresh if expired
    if creds and creds.expired and creds.refresh_token:
        logger.info("Refreshing YouTube OAuth token...")
        creds.refresh(Request())
        # Persist refreshed token locally if not running purely from env
        if not env_token:
            config.token_file.write_text(creds.to_json(), encoding="utf-8")

    # 3. Interactive first-time login (local PC only)
    if not creds or not creds.valid:
        if not allow_interactive:
            raise RuntimeError(
                "YouTube OAuth token missing or invalid!\n"
                "Run `python setup_auth.py` once on your PC to connect your YouTube channel.\n"
                "For GitHub Actions, store the contents of `token.json` in the "
                "`YOUTUBE_TOKEN_JSON` repository secret."
            )
        if not config.client_secrets_file.exists():
            raise RuntimeError(
                f"Missing `{config.client_secrets_file.name}`!\n"
                "Download your Desktop App OAuth client JSON from Google Cloud Console "
                "and save it as `client_secrets.json` in the project root."
            )
        flow = InstalledAppFlow.from_client_secrets_file(str(config.client_secrets_file), SCOPES)
        creds = flow.run_local_server(port=0)
        config.token_file.write_text(creds.to_json(), encoding="utf-8")
        logger.info("Saved YouTube OAuth token to %s", config.token_file)

    return creds


def validate_publish_at(publish_at: str | None) -> str | None:
    """Validate an RFC3339 UTC timestamp is in the future; return normalized ISO-UTC or None."""
    from datetime import datetime, timezone

    raw = str(publish_at or "").strip()
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        dt_utc = dt.astimezone(timezone.utc)
        if dt_utc <= datetime.now(timezone.utc):
            logger.warning("publishAt '%s' is not in the future; falling back to immediate publish.", raw)
            return None
        return dt_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
    except Exception:
        logger.warning("Invalid publishAt RFC3339 timestamp '%s'; falling back to immediate publish.", raw)
        return None


def upload_short_to_youtube(
    config: AgentConfig,
    video_path: Path,
    script: ShortScript,
    privacy_status: str | None = None,
    contains_synthetic_media: bool = False,
    publish_at: str | None = None,
) -> str:
    """Upload MP4 video to YouTube with optional native `publishAt` scheduled publishing."""
    privacy = (privacy_status or config.upload_privacy or "private").lower()
    if privacy not in {"public", "unlisted", "private"}:
        privacy = "private"

    status_body: dict[str, Any] = {
        "privacyStatus": privacy,
        "selfDeclaredMadeForKids": False,
        "containsSyntheticMedia": bool(contains_synthetic_media),
    }
    scheduled_utc = validate_publish_at(publish_at)
    if scheduled_utc:
        status_body["privacyStatus"] = "private"
        status_body["publishAt"] = scheduled_utc
        logger.info("Scheduled native YouTube publishAt=%s (privacy=private until release).", scheduled_utc)

    creds = _load_credentials(config, allow_interactive=False)
    youtube = build("youtube", "v3", credentials=creds)

    body: dict[str, Any] = {
        "snippet": {
            "title": script.title[:100],
            "description": script.description[:5000],
            "tags": script.tags[:20],
            "categoryId": script.category_id,
            "defaultLanguage": config.default_language,
            "defaultAudioLanguage": config.default_language,
        },
        "status": status_body,
    }

    media = MediaFileUpload(
        str(video_path),
        mimetype="video/mp4",
        resumable=True,
        chunksize=1024 * 1024 * 4,
    )

    request = youtube.videos().insert(part="snippet,status", body=body, media_body=media)
    logger.info("Uploading '%s' (privacy=%s)...", script.title, privacy)

    response = None
    while response is None:
        status, response = request.next_chunk()
        if status:
            logger.info("Upload progress: %d%%", int(status.progress() * 100))

    video_id = response["id"]
    logger.info("Uploaded successfully! https://youtube.com/shorts/%s", video_id)
    return video_id


def post_first_comment(config: AgentConfig, video_id: str, comment_text: str) -> bool:
    """Optionally post the first engaging A/B Bengali comment if `youtube.force-ssl` scope is granted.

    Costs 50 free YouTube quota units. Gracefully skips without failing if scope isn't authorized yet.
    """
    text = (comment_text or "").strip()
    if not text or not config.enable_auto_comment:
        return False
    try:
        creds = _load_credentials(config, allow_interactive=False)
        scopes = set(creds.scopes or [])
        if "https://www.googleapis.com/auth/youtube.force-ssl" not in scopes:
            logger.info("Auto-comment skipped (re-run setup_auth.py with youtube.force-ssl scope to enable).")
            return False
        youtube = build("youtube", "v3", credentials=creds)
        youtube.commentThreads().insert(
            part="snippet",
            body={
                "snippet": {
                    "videoId": video_id,
                    "topLevelComment": {"snippet": {"textOriginal": text[:280]}},
                }
            },
        ).execute()
        logger.info("Posted auto first comment on %s!", video_id)
        return True
    except Exception as exc:
        logger.debug("Auto-comment skipped safely: %s", str(exc)[:100])
        return False


def upload_srt_caption(config: AgentConfig, video_id: str, srt_path: Path, language: str = "bn") -> bool:
    """Optionally upload generated .srt subtitles via captions.insert when authorized."""
    if not config.enable_srt_upload or not srt_path.exists():
        return False
    try:
        creds = _load_credentials(config, allow_interactive=False)
        scopes = set(creds.scopes or [])
        if "https://www.googleapis.com/auth/youtube.force-ssl" not in scopes:
            return False
        youtube = build("youtube", "v3", credentials=creds)
        media = MediaFileUpload(str(srt_path), mimetype="application/x-subrip", resumable=False)
        cap_name = "English" if language == "en" else "Bengali"
        youtube.captions().insert(
            part="snippet",
            body={"snippet": {"videoId": video_id, "language": language, "name": cap_name, "isDraft": False}},
            media_body=media,
        ).execute()
        logger.info("Uploaded %s .srt captions for %s!", cap_name, video_id)
        return True
    except Exception as exc:
        logger.debug("SRT caption upload skipped safely: %s", str(exc)[:100])
        return False


def upload_thumbnail(config: AgentConfig, video_id: str, thumb_path: Path) -> bool:
    """Upload a custom 1280x720 thumbnail image via YouTube Data API v3 (100% free quota)."""
    if not thumb_path.exists():
        return False
    try:
        creds = _load_credentials(config, allow_interactive=False)
        youtube = build("youtube", "v3", credentials=creds)
        mime = "image/png" if thumb_path.suffix.lower() == ".png" else "image/jpeg"
        media = MediaFileUpload(str(thumb_path), mimetype=mime, resumable=False)
        youtube.thumbnails().set(videoId=video_id, media_body=media).execute()
        logger.info("Uploaded custom thumbnail for %s!", video_id)
        return True
    except Exception as exc:
        logger.debug("Custom thumbnail upload skipped safely: %s", str(exc)[:100])
        return False
