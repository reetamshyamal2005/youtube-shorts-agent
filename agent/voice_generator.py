"""Generates 100% free neural Bengali voiceovers per scene using edge-tts."""

from __future__ import annotations

import asyncio
import json
import logging
import subprocess
from dataclasses import dataclass
from pathlib import Path

import edge_tts

from agent.config import AgentConfig, resolve_media_binary
from agent.script_writer import ShortScript

logger = logging.getLogger(__name__)


@dataclass
class SceneAudio:
    index: int
    audio_path: Path
    duration: float
    narration: str
    caption_highlight: str


def probe_duration(media_path: Path) -> float:
    """Return exact duration of an audio/video file in seconds via ffprobe."""
    ffprobe_bin = resolve_media_binary("ffprobe")
    if not ffprobe_bin:
        raise RuntimeError(
            "ffprobe not found! Install FFmpeg with: winget install Gyan.FFmpeg"
        )
    cmd = [
        ffprobe_bin,
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "json",
        str(media_path),
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, check=True)
    data = json.loads(result.stdout)
    return max(0.5, float(data["format"]["duration"]))


async def _synthesize_one(text: str, voice: str, rate: str, out_path: Path) -> None:
    communicate = edge_tts.Communicate(text=text, voice=voice, rate=rate)
    await communicate.save(str(out_path))


async def _synthesize_all(
    script: ShortScript,
    voices: list[str],
    rate: str,
    work_dir: Path,
) -> list[SceneAudio]:
    work_dir.mkdir(parents=True, exist_ok=True)
    results: list[SceneAudio] = []

    for idx, scene in enumerate(script.scenes):
        voice = voices[idx % len(voices)]
        audio_path = work_dir / f"scene_{idx:02d}.mp3"
        await _synthesize_one(scene.narration, voice, rate, audio_path)
        duration = probe_duration(audio_path)
        # Small breathing pad at end of each scene for natural Shorts pacing
        results.append(
            SceneAudio(
                index=idx,
                audio_path=audio_path,
                duration=duration + 0.18,
                narration=scene.narration,
                caption_highlight=scene.caption_highlight,
            )
        )
        logger.info("Scene %d audio generated (%s): %.2fs", idx, voice, duration)

    return results


def generate_scene_voiceovers(
    config: AgentConfig,
    script: ShortScript,
    work_dir: Path,
) -> list[SceneAudio]:
    """Synchronously generate multi-person Bengali neural voiceover clips for every scene."""
    voices = config.voice_names if config.voice_names else [config.voice_name]
    return asyncio.run(
        _synthesize_all(
            script=script,
            voices=voices,
            rate=config.voice_rate,
            work_dir=work_dir,
        )
    )
