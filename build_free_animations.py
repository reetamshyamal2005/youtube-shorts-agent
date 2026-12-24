"""Generates 6 100% FREE, copyright-safe, seamless 1080x1920 animated video backgrounds using FFmpeg.

Saved to `assets/animations/` and automatically used by the daily YouTube Shorts agent
whenever stock/AI media isn't available for a scene (zero API cost, zero watermarks!).
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from agent.config import resolve_media_binary

OUT_DIR = Path("assets/animations")

# (filename, hue/color expression using FFmpeg geq/gradients/noise motion, duration_sec)
THEMES = [
    ("anime_sunset_glow.mp4", "c0=0x1e1b4b:c1=0xbe123c:c2=0xf59e0b:c3=0x312e81", 0.35),
    ("neon_cyber_wave.mp4", "c0=0x090d16:c1=0x06b6d4:c2=0x7c3aed:c3=0x0f172a", 0.45),
    ("shonen_crimson_energy.mp4", "c0=0x1a0505:c1=0xdc2626:c2=0xf97316:c3=0x450a0a", 0.50),
    ("aurora_emerald_flow.mp4", "c0=0x042f2e:c1=0x10b981:c2=0x0284c7:c3=0x0f172a", 0.32),
    ("electric_violet_pulse.mp4", "c0=0x0f0720:c1=0x9333ea:c2=0xec4899:c3=0x1e1b4b", 0.40),
    ("royal_gold_drama.mp4", "c0=0x111827:c1=0xd97706:c2=0xfacc15:c3=0x1f2937", 0.30),
]


def main() -> None:
    ffmpeg = resolve_media_binary("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("FFmpeg not found!")

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    w, h, fps, dur = 1080, 1920, 30, 8

    for name, colors, speed in THEMES:
        out_path = OUT_DIR / name
        # Smooth animated diagonal gradient + drifting film/bokeh shimmer
        # Works cleanly on every FFmpeg build with `gradients` source filter
        vf = (
            f"gradients=s={w}x{h}:r={fps}:{colors}:type=linear:speed={speed}:duration={dur},"
            "eq=contrast=1.12:saturation=1.22,"
            "noise=alls=6:allf=t+u,"
            "drawbox=x='mod(t*180,iw)':y='ih*0.25+80*sin(t*1.5)':w=220:h=220:color=white@0.08:t=fill,"
            "drawbox=x='iw-mod(t*140,iw)':y='ih*0.65+90*cos(t*1.2)':w=280:h=280:color=white@0.07:t=fill,"
            "format=yuv420p"
        )
        cmd = [
            ffmpeg,
            "-y",
            "-f",
            "lavfi",
            "-i",
            vf.split(",eq=")[0],
            "-vf",
            "eq=" + vf.split(",eq=", 1)[1],
            "-t",
            str(dur),
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "24",
            "-an",
            "-movflags",
            "+faststart",
            str(out_path),
        ]
        print(f"Generating {name}...")
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        print(f"  -> OK ({out_path.stat().st_size // 1024} KB)")

    print(f"\nAll {len(THEMES)} free animated backgrounds saved to {OUT_DIR.resolve()}!")


if __name__ == "__main__":
    main()
