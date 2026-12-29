"""Generates 100% free neural Bengali voiceovers per scene using edge-tts."""

from __future__ import annotations

import asyncio
import json
import logging
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import edge_tts

from agent.config import AgentConfig, resolve_media_binary
from agent.script_writer import ShortScript

logger = logging.getLogger(__name__)


@dataclass
class WordTiming:
    text: str
    start: float  # seconds relative to scene start
    end: float


@dataclass
class SceneAudio:
    index: int
    audio_path: Path
    duration: float
    narration: str
    caption_highlight: str
    word_timings: list[WordTiming] = field(default_factory=list)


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


async def _synthesize_one(text: str, voice: str, rate: str, out_path: Path) -> list[WordTiming]:
    """Synthesize speech to MP3 with WordBoundary timings, retries, and alternate free voice fallback."""
    if voice.startswith("en-"):
        voice_candidates = [voice, "en-US-GuyNeural", "en-US-JennyNeural", "en-IN-PrabhatNeural", "en-US-AvaNeural"]
    else:
        voice_candidates = [voice, "bn-IN-BashkarNeural", "bn-IN-TanishaaNeural"]

    # Deduplicate while preserving order
    unique_voices: list[str] = []
    for v in voice_candidates:
        if v not in unique_voices:
            unique_voices.append(v)

    last_exc: Exception | None = None
    for v_idx, candidate_voice in enumerate(unique_voices):
        max_attempts = 2 if v_idx == 0 else 1
        for attempt in range(max_attempts):
            word_timings: list[WordTiming] = []
            try:
                communicate = edge_tts.Communicate(
                    text=text, voice=candidate_voice, rate=rate, boundary="WordBoundary"
                )
                with out_path.open("wb") as audio_file:
                    async for chunk in communicate.stream():
                        ctype = chunk.get("type")
                        if ctype == "audio":
                            audio_file.write(chunk["data"])
                        elif ctype == "WordBoundary":
                            w_text = str(chunk.get("text", "")).strip()
                            offset_s = float(chunk.get("offset", 0)) / 10_000_000.0
                            dur_s = max(0.08, float(chunk.get("duration", 0)) / 10_000_000.0)
                            if w_text:
                                word_timings.append(
                                    WordTiming(text=w_text, start=offset_s, end=offset_s + dur_s)
                                )
                if out_path.exists() and out_path.stat().st_size > 1000:
                    if candidate_voice != voice:
                        logger.info("Voice fallback succeeded using %s (primary %s failed).", candidate_voice, voice)
                    return word_timings
                raise RuntimeError("edge-tts returned empty audio stream.")
            except TypeError:
                # Fallback for older edge-tts without `boundary=` kwarg
                communicate = edge_tts.Communicate(text=text, voice=candidate_voice, rate=rate)
                await communicate.save(str(out_path))
                if out_path.exists() and out_path.stat().st_size > 1000:
                    return word_timings
            except Exception as exc:
                last_exc = exc
                out_path.unlink(missing_ok=True)
                wait_s = 2 * (attempt + v_idx + 1)
                logger.warning(
                    "edge-tts drop on %s (attempt %d, %s) — retrying in %ds...",
                    candidate_voice,
                    attempt + 1,
                    type(exc).__name__,
                    wait_s,
                )
                await asyncio.sleep(wait_s)

    raise last_exc or RuntimeError(f"All edge-tts retries failed for voice {voice}")


def _trim_silence(audio_path: Path) -> None:
    """Trim dead silence (>0.35s) using FFmpeg silenceremove to keep Shorts snappy."""
    ffmpeg = resolve_media_binary("ffmpeg")
    if not ffmpeg or not audio_path.exists():
        return
    trimmed = audio_path.with_suffix(".trim.mp3")
    try:
        subprocess.run(
            [
                ffmpeg,
                "-y",
                "-i",
                str(audio_path),
                "-af",
                "silenceremove=start_periods=1:start_silence=0.15:start_threshold=-45dB:"
                "stop_periods=-1:stop_duration=0.35:stop_threshold=-45dB",
                "-c:a",
                "libmp3lame",
                "-b:a",
                "128k",
                str(trimmed),
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
        if trimmed.exists() and trimmed.stat().st_size > 2000:
            trimmed.replace(audio_path)
    except Exception:
        trimmed.unlink(missing_ok=True)


def _srt_timestamp(seconds: float) -> str:
    ms_total = max(0, int(round(seconds * 1000)))
    h = ms_total // 3_600_000
    m = (ms_total % 3_600_000) // 60_000
    s = (ms_total % 60_000) // 1000
    ms = ms_total % 1000
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def export_srt_from_audios(audios: list[SceneAudio], out_path: Path, xfade_overlap: float = 0.0) -> Path:
    """Export clean .srt subtitle file directly from edge-tts WordBoundary timings."""
    blocks: list[str] = []
    idx = 1
    cursor = 0.0
    for s_i, sa in enumerate(audios):
        if sa.word_timings:
            wt = sa.word_timings
            for pos in range(0, len(wt), 4):
                grp = wt[pos : pos + 4]
                st = cursor + grp[0].start
                en = cursor + max(grp[0].start + 0.25, grp[-1].end)
                text = " ".join(w.text for w in grp)
                blocks.append(f"{idx}\n{_srt_timestamp(st)} --> {_srt_timestamp(en)}\n{text}\n")
                idx += 1
        else:
            st = cursor
            en = cursor + max(0.5, sa.duration - 0.1)
            blocks.append(f"{idx}\n{_srt_timestamp(st)} --> {_srt_timestamp(en)}\n{sa.narration}\n")
            idx += 1
        cursor += sa.duration - (xfade_overlap if s_i < len(audios) - 1 else 0.0)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(blocks), encoding="utf-8")
    return out_path


async def _synthesize_all(
    script: ShortScript,
    voices: list[str],
    rate: str,
    work_dir: Path,
    trim_silence: bool = True,
) -> list[SceneAudio]:
    work_dir.mkdir(parents=True, exist_ok=True)
    results: list[SceneAudio] = []

    for idx, scene in enumerate(script.scenes):
        voice = voices[idx % len(voices)]
        audio_path = work_dir / f"scene_{idx:02d}.mp3"
        timings = await _synthesize_one(scene.narration, voice, rate, audio_path)
        if trim_silence:
            _trim_silence(audio_path)
        duration = probe_duration(audio_path)
        # Small breathing pad at end of each scene for natural Shorts pacing
        results.append(
            SceneAudio(
                index=idx,
                audio_path=audio_path,
                duration=duration + 0.18,
                narration=scene.narration,
                caption_highlight=scene.caption_highlight,
                word_timings=timings,
            )
        )
        logger.info(
            "Scene %d audio generated (%s): %.2fs (%d word timestamps)",
            idx,
            voice,
            duration,
            len(timings),
        )

    return results


def generate_scene_voiceovers(
    config: AgentConfig,
    script: ShortScript,
    work_dir: Path,
) -> list[SceneAudio]:
    """Synchronously generate multi-person neural voiceover clips matching channel language."""
    raw_voices = config.voice_names if config.voice_names else [config.voice_name]
    if config.default_language == "en":
        voices = [v for v in raw_voices if v.startswith(("en-US-", "en-GB-", "en-IN-"))] or [
            "en-US-AndrewNeural",
            "en-US-AvaNeural",
        ]
    else:
        voices = [v for v in raw_voices if v.startswith("bn-IN-")] or [
            "bn-IN-BashkarNeural",
            "bn-IN-TanishaaNeural",
        ]
    return asyncio.run(
        _synthesize_all(
            script=script,
            voices=voices,
            rate=config.voice_rate,
            work_dir=work_dir,
            trim_silence=config.enable_silence_trim,
        )
    )
