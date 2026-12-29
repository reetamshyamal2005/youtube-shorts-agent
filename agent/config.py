"""Central configuration loader for the YouTube Shorts Super Agent."""

from __future__ import annotations

import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parent.parent
load_dotenv(ROOT_DIR / ".env")


def resolve_media_binary(name: str) -> str | None:
    """Find ffmpeg/ffprobe on PATH or inside the standard Windows WinGet install folder."""
    found = shutil.which(name)
    if found:
        return found
    local_app_data = os.getenv("LOCALAPPDATA", "")
    if local_app_data:
        winget_dir = Path(local_app_data) / "Microsoft" / "WinGet" / "Packages"
        if winget_dir.exists():
            matches = sorted(winget_dir.glob(f"Gyan.FFmpeg*/**/bin/{name}.exe"), reverse=True)
            if matches:
                return str(matches[0])
    return None


@dataclass
class AgentConfig:
    # Directories
    root_dir: Path = ROOT_DIR
    data_dir: Path = field(default_factory=lambda: ROOT_DIR / "data")
    output_dir: Path = field(default_factory=lambda: ROOT_DIR / "output")
    tmp_dir: Path = field(default_factory=lambda: ROOT_DIR / "tmp")
    music_dir: Path = field(default_factory=lambda: ROOT_DIR / "assets" / "music")
    animations_dir: Path = field(default_factory=lambda: ROOT_DIR / "assets" / "animations")
    mascot_dir: Path = field(default_factory=lambda: ROOT_DIR / "assets" / "mascot")
    characters_dir: Path = field(default_factory=lambda: ROOT_DIR / "assets" / "characters")
    sfx_dir: Path = field(default_factory=lambda: ROOT_DIR / "assets" / "sfx")
    history_file: Path = field(default_factory=lambda: ROOT_DIR / "data" / "history.json")
    client_secrets_file: Path = field(default_factory=lambda: ROOT_DIR / "client_secrets.json")
    token_file: Path = field(default_factory=lambda: ROOT_DIR / "token.json")

    # API Keys (Free tiers)
    gemini_api_key: str = field(default_factory=lambda: os.getenv("GEMINI_API_KEY", "").strip())
    gemini_model: str = field(default_factory=lambda: os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip())
    pexels_api_key: str = field(default_factory=lambda: os.getenv("PEXELS_API_KEY", "").strip())
    pixabay_api_key: str = field(default_factory=lambda: os.getenv("PIXABAY_API_KEY", "").strip())
    youtube_api_key: str = field(default_factory=lambda: os.getenv("YOUTUBE_API_KEY", "").strip())

    # Trend Settings
    trend_regions: list[str] = field(
        default_factory=lambda: [
            r.strip().upper()
            for r in os.getenv("TREND_REGIONS", "IN").split(",")
            if r.strip()
        ]
    )

    # Voice Settings (edge-tts free multi-person Bengali neural voices: Male + Female)
    voice_name: str = field(default_factory=lambda: os.getenv("VOICE_NAME", "bn-IN-BashkarNeural").strip())
    voice_names: list[str] = field(
        default_factory=lambda: [
            v.strip()
            for v in os.getenv(
                "VOICE_NAMES",
                "bn-IN-BashkarNeural,bn-IN-TanishaaNeural",
            ).split(",")
            if v.strip()
        ]
    )
    voice_rate: str = field(default_factory=lambda: os.getenv("VOICE_RATE", "+12%").strip())

    # Video Specs (YouTube Shorts 9:16 vertical)
    video_width: int = 1080
    video_height: int = 1920
    video_fps: int = 30
    visual_style: str = field(default_factory=lambda: os.getenv("VISUAL_STYLE", "anime_mix").strip().lower())
    # Safer copyright default: skip news og:image scraping unless explicitly enabled
    allow_news_og_image: bool = field(
        default_factory=lambda: os.getenv("ALLOW_NEWS_OG_IMAGE", "false").strip().lower() in {"1", "true", "yes"}
    )
    # Animation effect toggles (all 100% free pure FFmpeg/libass, fast on CPU)
    enable_eased_motion: bool = field(
        default_factory=lambda: os.getenv("ENABLE_EASED_MOTION", "true").strip().lower() in {"1", "true", "yes"}
    )
    enable_karaoke: bool = field(
        default_factory=lambda: os.getenv("ENABLE_KARAOKE", "true").strip().lower() in {"1", "true", "yes"}
    )
    enable_xfade: bool = field(
        default_factory=lambda: os.getenv("ENABLE_XFADE", "true").strip().lower() in {"1", "true", "yes"}
    )
    # Off by default so real photos keep crisp natural colors (no red/blue/green tint wash)
    enable_glow_overlay: bool = field(
        default_factory=lambda: os.getenv("ENABLE_GLOW_OVERLAY", "false").strip().lower() in {"1", "true", "yes"}
    )
    enable_mascot: bool = field(
        default_factory=lambda: os.getenv("ENABLE_MASCOT", "false").strip().lower() in {"1", "true", "yes"}
    )
    enable_character_host: bool = field(
        default_factory=lambda: os.getenv("ENABLE_CHARACTER_HOST", "true").strip().lower() in {"1", "true", "yes"}
    )
    enable_waveform: bool = field(
        default_factory=lambda: os.getenv("ENABLE_WAVEFORM", "true").strip().lower() in {"1", "true", "yes"}
    )
    # High-retention viral upgrades (100% free pure FFmpeg/stdlib)
    enable_sfx: bool = field(
        default_factory=lambda: os.getenv("ENABLE_SFX", "true").strip().lower() in {"1", "true", "yes"}
    )
    sfx_volume: float = field(default_factory=lambda: float(os.getenv("SFX_VOLUME", "0.18")))
    enable_audio_ducking: bool = field(
        default_factory=lambda: os.getenv("ENABLE_AUDIO_DUCKING", "true").strip().lower() in {"1", "true", "yes"}
    )
    enable_loudnorm: bool = field(
        default_factory=lambda: os.getenv("ENABLE_LOUDNORM", "true").strip().lower() in {"1", "true", "yes"}
    )
    enable_hook_headline: bool = field(
        default_factory=lambda: os.getenv("ENABLE_HOOK_HEADLINE", "true").strip().lower() in {"1", "true", "yes"}
    )
    enable_silence_trim: bool = field(
        default_factory=lambda: os.getenv("ENABLE_SILENCE_TRIM", "true").strip().lower() in {"1", "true", "yes"}
    )
    enable_srt_upload: bool = field(
        default_factory=lambda: os.getenv("ENABLE_SRT_UPLOAD", "true").strip().lower() in {"1", "true", "yes"}
    )
    # Auto-activates once user re-auths token.json with `youtube.force-ssl` scope
    enable_auto_comment: bool = field(
        default_factory=lambda: os.getenv("ENABLE_AUTO_COMMENT", "false").strip().lower() in {"1", "true", "yes"}
    )
    subtitle_font_name: str = field(default_factory=lambda: os.getenv("SUBTITLE_FONT_NAME", "").strip())
    subtitle_font_path: str = field(default_factory=lambda: os.getenv("SUBTITLE_FONT_PATH", "").strip())
    bgm_volume: float = field(default_factory=lambda: float(os.getenv("BGM_VOLUME", "0.08")))

    # Upload Settings
    upload_privacy: str = field(default_factory=lambda: os.getenv("UPLOAD_PRIVACY", "private").strip().lower())
    default_language: str = field(default_factory=lambda: os.getenv("DEFAULT_LANGUAGE", "bn").strip().lower())
    channel_name: str = field(default_factory=lambda: os.getenv("CHANNEL_NAME", "Bangla Trendz").strip() or "Bangla Trendz")
    token_env_var: str = field(default_factory=lambda: os.getenv("YOUTUBE_TOKEN_ENV", "YOUTUBE_TOKEN_JSON").strip() or "YOUTUBE_TOKEN_JSON")

    def ensure_dirs(self) -> None:
        for path in (self.data_dir, self.output_dir, self.tmp_dir, self.music_dir):
            path.mkdir(parents=True, exist_ok=True)
