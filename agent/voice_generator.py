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


import os
import re


VOCAL_POLISH_CHAIN = (
    "highpass=f=80,"
    "equalizer=f=220:t=q:w=1.2:g=1.5,"
    "equalizer=f=3200:t=q:w=1.5:g=2.5,"
    "acompressor=threshold=-18dB:ratio=3:attack=10:release=120,"
    "alimiter=limit=0.95"
)


def _bump_rate(base_rate: str, delta_pct: int) -> str:
    """Shift an edge-tts percentage rate string (e.g. '+12%' + 2 -> '+14%')."""
    m = re.match(r"^([+-]?\d+)%$", (base_rate or "+0%").strip())
    if not m:
        return base_rate or "+0%"
    val = max(-20, min(25, int(m.group(1)) + delta_pct))
    return f"+{val}%" if val >= 0 else f"{val}%"


def shift_word_timings(timings: list[WordTiming], offset_sec: float, max_dur: float | None = None) -> list[WordTiming]:
    """Shift WordBoundary timestamps left by trimmed leading silence so karaoke stays locked."""
    if not timings:
        return []
    shift = max(0.0, float(offset_sec))
    out: list[WordTiming] = []
    for wt in timings:
        st = max(0.0, wt.start - shift)
        en = max(st + 0.08, wt.end - shift)
        if max_dur is not None and max_dur > 0.2:
            if st >= max_dur:
                continue
            en = min(max_dur, en)
        out.append(WordTiming(text=wt.text, start=st, end=en))
    return out


async def _synthesize_one(
    text: str,
    voice: str,
    rate: str,
    out_path: Path,
    pitch: str = "+0Hz",
) -> list[WordTiming]:
    """Synthesize speech with WordBoundary timings, scene prosody, retries & free voice fallback."""
    if voice.startswith("en-"):
        voice_candidates = [voice, "en-US-GuyNeural", "en-US-JennyNeural", "en-IN-PrabhatNeural", "en-US-AvaNeural"]
    else:
        voice_candidates = [voice, "bn-IN-BashkarNeural", "bn-IN-TanishaaNeural"]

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
                kwargs: dict[str, str] = {"text": text, "voice": candidate_voice, "rate": rate, "boundary": "WordBoundary"}
                if pitch and pitch != "+0Hz":
                    kwargs["pitch"] = pitch
                try:
                    communicate = edge_tts.Communicate(**kwargs)
                except TypeError:
                    # Gracefully drop pitch/boundary on older edge-tts versions
                    kwargs.pop("pitch", None)
                    try:
                        communicate = edge_tts.Communicate(**kwargs)
                    except TypeError:
                        kwargs.pop("boundary", None)
                        communicate = edge_tts.Communicate(**kwargs)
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


def _detect_leading_silence(audio_path: Path, threshold_db: str = "-45dB") -> float:
    """Measure leading silence duration in seconds via FFmpeg silencedetect (for karaoke sync)."""
    ffmpeg = resolve_media_binary("ffmpeg")
    if not ffmpeg or not audio_path.exists():
        return 0.0
    try:
        proc = subprocess.run(
            [
                ffmpeg,
                "-i",
                str(audio_path),
                "-af",
                f"silencedetect=noise={threshold_db}:d=0.05",
                "-f",
                "null",
                "-",
            ],
            capture_output=True,
            text=True,
            timeout=15,
        )
        m_start = re.search(r"silence_start:\s*([0-9.]+)", proc.stderr or "")
        m_end = re.search(r"silence_end:\s*([0-9.]+)", proc.stderr or "")
        if m_start and m_end and float(m_start.group(1)) <= 0.05:
            return max(0.0, float(m_end.group(1)))
    except Exception:
        pass
    return 0.0


def _process_to_wav(
    raw_mp3: Path,
    out_wav: Path,
    trim_silence: bool = True,
    vocal_polish: bool = True,
) -> float:
    """Convert raw TTS MP3 to lossless PCM 48kHz WAV with optional trim + broadcast vocal polish.

    Returns measured leading-silence offset (seconds) so WordTimings can stay locked.
    """
    ffmpeg = resolve_media_binary("ffmpeg")
    if not ffmpeg or not raw_mp3.exists():
        return 0.0

    lead_trim = 0.0
    filters: list[str] = []
    if trim_silence:
        detected = _detect_leading_silence(raw_mp3)
        if detected > 0.15:
            lead_trim = max(0.0, detected - 0.15)
        filters.append(
            "silenceremove=start_periods=1:start_silence=0.15:start_threshold=-45dB:"
            "stop_periods=-1:stop_duration=0.35:stop_threshold=-45dB"
        )
    if vocal_polish:
        filters.append(VOCAL_POLISH_CHAIN)

    cmd = [ffmpeg, "-y", "-i", str(raw_mp3)]
    if filters:
        cmd.extend(["-af", ",".join(filters)])
    cmd.extend(["-c:a", "pcm_s16le", "-ar", "48000", "-ac", "1", str(out_wav)])

    try:
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        if out_wav.exists() and out_wav.stat().st_size > 4000:
            raw_mp3.unlink(missing_ok=True)
            return lead_trim
    except Exception:
        out_wav.unlink(missing_ok=True)
    return 0.0


def _trim_silence(audio_path: Path) -> None:
    """Backwards-compatible silence trim helper (used by long_video.py)."""
    wav_tmp = audio_path.with_suffix(".trim.wav")
    if audio_path.suffix.lower() == ".wav":
        _process_to_wav(audio_path, wav_tmp, trim_silence=True, vocal_polish=False)
        if wav_tmp.exists():
            wav_tmp.replace(audio_path)
        return
    ffmpeg = resolve_media_binary("ffmpeg")
    if not ffmpeg or not audio_path.exists():
        return
    trimmed = audio_path.with_suffix(".trim.mp3")
    try:
        subprocess.run(
            [
                ffmpeg, "-y", "-i", str(audio_path),
                "-af", "silenceremove=start_periods=1:start_silence=0.15:start_threshold=-45dB:"
                "stop_periods=-1:stop_duration=0.35:stop_threshold=-45dB",
                "-c:a", "libmp3lame", "-b:a", "128k", str(trimmed),
            ],
            check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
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
    vocal_polish = os.getenv("ENABLE_VOCAL_POLISH", "true").strip().lower() in {"1", "true", "yes"}
    total_scenes = len(script.scenes)

    for idx, scene in enumerate(script.scenes):
        voice = voices[idx % len(voices)]
        # Scene-wise emotional prosody: hook brighter/faster, CTA warmer
        if idx == 0:
            scene_rate, scene_pitch = _bump_rate(rate, 2), "+2Hz"
        elif idx == total_scenes - 1:
            scene_rate, scene_pitch = rate, "-1Hz"
        else:
            scene_rate, scene_pitch = rate, "+0Hz"

        raw_mp3 = work_dir / f"scene_{idx:02d}.mp3"
        final_wav = work_dir / f"scene_{idx:02d}.wav"
        timings = await _synthesize_one(scene.narration, voice, scene_rate, raw_mp3, pitch=scene_pitch)
        lead_trimmed = _process_to_wav(raw_mp3, final_wav, trim_silence=trim_silence, vocal_polish=vocal_polish)
        audio_path = final_wav if final_wav.exists() else raw_mp3
        duration = probe_duration(audio_path)
        if lead_trimmed > 0.0:
            timings = shift_word_timings(timings, lead_trimmed, max_dur=duration)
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
            "Scene %d audio generated (%s, rate=%s, pitch=%s, wav=%s): %.2fs (%d words, trim_shift=%.2fs)",
            idx,
            voice,
            scene_rate,
            scene_pitch,
            audio_path.suffix == ".wav",
            duration,
            len(timings),
            lead_trimmed,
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
