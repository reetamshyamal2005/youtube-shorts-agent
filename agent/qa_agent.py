"""Automated QA / Quality-Check sub-agent that verifies every Short before public upload."""

from __future__ import annotations

import json
import logging
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from agent.config import resolve_media_binary
from agent.script_writer import ShortScript

logger = logging.getLogger(__name__)


@dataclass
class QAReport:
    passed: bool
    issues: list[str] = field(default_factory=list)
    duration: float = 0.0
    width: int = 0
    height: int = 0
    size_mb: float = 0.0
    has_audio: bool = False


def inspect_short_before_upload(video_path: Path, script: ShortScript) -> QAReport:
    """Verify video integrity, resolution, duration, audio stream, and SEO metadata."""
    issues: list[str] = []

    if not video_path.exists():
        return QAReport(passed=False, issues=["Video file missing!"])

    size_bytes = video_path.stat().st_size
    size_mb = size_bytes / (1024 * 1024)
    if size_bytes < 100_000:
        issues.append(f"Video file too small ({size_bytes} bytes)")

    duration = 0.0
    width = 0
    height = 0
    has_video = False
    has_audio = False

    ffprobe = resolve_media_binary("ffprobe")
    if ffprobe:
        try:
            out = subprocess.check_output(
                [ffprobe, "-v", "error", "-show_format", "-show_streams", "-of", "json", str(video_path)],
                text=True,
                timeout=20,
            )
            data = json.loads(out)
            duration = float(data.get("format", {}).get("duration") or 0.0)
            for stream in data.get("streams", []):
                ctype = stream.get("codec_type")
                if ctype == "video":
                    has_video = True
                    width = int(stream.get("width") or 0)
                    height = int(stream.get("height") or 0)
                elif ctype == "audio":
                    has_audio = True
        except Exception as exc:
            issues.append(f"ffprobe failed: {exc}")
    else:
        issues.append("ffprobe unavailable for QA check")

    if not has_video:
        issues.append("Missing video stream")
    if not has_audio:
        issues.append("Missing audio stream")
    if duration < 8.0:
        issues.append(f"Duration too short for Shorts ({duration:.1f}s)")
    if duration > 60.5:
        issues.append(f"Duration exceeds 60s Shorts limit ({duration:.1f}s)")
    if width and height and width > height:
        issues.append(f"Not vertical 9:16 ({width}x{height})")

    if not script.title.strip():
        issues.append("Empty YouTube title")
    if not script.description.strip():
        issues.append("Empty YouTube description")

    passed = len(issues) == 0
    if passed:
        logger.info(
            "QA PASSED: %.1fs | %dx%d | %.2f MB | audio=OK | title=%s",
            duration,
            width,
            height,
            size_mb,
            script.title[:50],
        )
    else:
        logger.warning("QA FAILED: %s", "; ".join(issues))

    return QAReport(
        passed=passed,
        issues=issues,
        duration=duration,
        width=width,
        height=height,
        size_mb=size_mb,
        has_audio=has_audio,
    )
