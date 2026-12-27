"""100% FREE Micro-SFX Manager for Bangla Trendz.

Supports local `assets/sfx/` files (`whoosh.mp3`, `pop.mp3`, `ding.mp3`).
Automatically synthesizes clean, crisp, copyright-free SFX via FFmpeg when
missing so runs NEVER fail offline or hit rate limits.
"""

from __future__ import annotations

import logging
import subprocess
from pathlib import Path

from agent.config import resolve_media_binary

logger = logging.getLogger(__name__)


def _synth_sfx(ffmpeg: str, expr: str, dur: float, af: str, out_path: Path) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            ffmpeg,
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"aevalsrc={expr}:s=44100:d={dur:.2f}",
            "-af",
            af,
            "-c:a",
            "libmp3lame",
            "-b:a",
            "128k",
            str(out_path),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )


def ensure_sfx_assets(sfx_dir: Path) -> dict[str, Path]:
    """Ensure crisp free transition & UI SFX exist in assets/sfx/. Returns name -> Path map."""
    sfx_dir.mkdir(parents=True, exist_ok=True)
    ffmpeg = resolve_media_binary("ffmpeg")
    assets: dict[str, Path] = {}

    specs: list[tuple[str, str, float, str]] = [
        # Subtle airy transition whoosh
        (
            "whoosh.mp3",
            r"0.35*(random(0)-0.5)*sin(PI*t/0.30)",
            0.30,
            "bandpass=f=900:width_type=h:w=1100,afade=t=in:st=0:d=0.06,afade=t=out:st=0.14:d=0.16",
        ),
        # Soft punchy pop for Hook headline & Subscribe CTA
        (
            "pop.mp3",
            r"0.45*sin(2*PI*(520-260*t)*t)*exp(-22*t)",
            0.16,
            "lowpass=f=2200,afade=t=out:st=0.08:d=0.08",
        ),
        # Bright gentle chime/ding for key moments
        (
            "ding.mp3",
            r"0.32*(sin(2*PI*1046*t)+0.4*sin(2*PI*1568*t))*exp(-7*t)",
            0.35,
            "afade=t=out:st=0.20:d=0.15",
        ),
    ]

    for fname, expr, dur, af in specs:
        fpath = sfx_dir / fname
        if not fpath.exists() and ffmpeg:
            try:
                _synth_sfx(ffmpeg, expr, dur, af, fpath)
                logger.info("Synthesized free SFX: %s", fpath.name)
            except Exception as exc:
                logger.debug("Could not synthesize %s: %s", fname, exc)
        if fpath.exists():
            assets[fpath.stem] = fpath

    return assets
