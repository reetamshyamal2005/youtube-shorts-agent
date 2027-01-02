"""Composes 9:16 YouTube Shorts MP4 using FFmpeg with HarfBuzz/libass Bengali subtitles."""

from __future__ import annotations

import logging
import platform
import random
import shutil
import subprocess
from pathlib import Path

from agent.config import AgentConfig, resolve_media_binary
from agent.media_fetcher import SceneMedia
from agent.voice_generator import SceneAudio

logger = logging.getLogger(__name__)

# Centralized YouTube Shorts 9:16 (1080x1920) UI Safe-Zone Constants
SAFE_TOP_Y = 300
SAFE_BOTTOM_Y = 1500
SAFE_SIDE_MARGIN = 90


def clamp_to_safe_zone(y: int, element_h: int = 0) -> int:
    """Clamp a vertical Y coordinate strictly inside [SAFE_TOP_Y, SAFE_BOTTOM_Y]."""
    hi = max(SAFE_TOP_Y, SAFE_BOTTOM_Y - max(0, element_h))
    return max(SAFE_TOP_Y, min(hi, int(y)))


def _ffmpeg_bin() -> str:
    binary = resolve_media_binary("ffmpeg")
    if not binary:
        raise RuntimeError(
            "FFmpeg not found on PATH!\n"
            "  Windows: winget install Gyan.FFmpeg  (then restart terminal)\n"
            "  Ubuntu/Linux: sudo apt-get install -y ffmpeg"
        )
    return binary


def ensure_ffmpeg_available() -> None:
    _ffmpeg_bin()
    if not resolve_media_binary("ffprobe"):
        raise RuntimeError(
            "ffprobe not found on PATH!\n"
            "  Windows: winget install Gyan.FFmpeg  (then restart terminal)\n"
            "  Ubuntu/Linux: sudo apt-get install -y ffmpeg"
        )


def _pick_font_name(config: AgentConfig) -> str:
    if config.subtitle_font_name:
        return config.subtitle_font_name
    if config.default_language == "en":
        if platform.system().lower() == "windows":
            return "Segoe UI"
        return "Noto Sans"
    if platform.system().lower() == "windows":
        # Built into Windows 10/11 with full Bengali conjunct support
        return "Nirmala UI"
    return "Noto Sans Bengali"


def _ass_timestamp(seconds: float) -> str:
    total_cs = max(0, int(round(seconds * 100)))
    hours = total_cs // 360000
    minutes = (total_cs % 360000) // 6000
    secs = (total_cs % 6000) // 100
    cs = total_cs % 100
    return f"{hours}:{minutes:02d}:{secs:02d}.{cs:02d}"


def _escape_ass_text(text: str) -> str:
    return text.replace("\\", r"\\").replace("{", r"\{").replace("}", r"\}").replace("\n", " ").strip()


def _split_into_chunks(text: str, max_words: int = 5) -> list[str]:
    words = text.split()
    if not words:
        return []
    return [" ".join(words[i : i + max_words]) for i in range(0, len(words), max_words)]


def _write_ass_subtitles(
    config: AgentConfig,
    audios: list[SceneAudio],
    ass_path: Path,
    hook_headline: str = "",
) -> Path:
    """Create styled ASS subtitles in 9:16 Safe Zone (Y=300..1500) with HarfBuzz Bengali shaping."""
    font_name = _pick_font_name(config)
    header = f"""[Script Info]
Title: YouTube Shorts Bengali Subtitles
ScriptType: v4.00+
PlayResX: {config.video_width}
PlayResY: {config.video_height}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Caption,{font_name},68,&H00FFFFFF,&H0000FFFF,&H00000000,&HBB000000,-1,0,0,0,100,100,0,0,1,7,4,2,80,140,470,1
Style: CaptionAlt,{font_name},70,&H0000EAFF,&H0000FFFF,&H00000000,&HBB000000,-1,0,0,0,100,100,0,0,1,7,4,2,80,140,470,1
Style: Highlight,{font_name},54,&H0000D5FF,&H0000D5FF,&H00000000,&HAA000000,-1,0,0,0,100,100,0,0,1,6,3,8,70,70,310,1
Style: HookBadge,{font_name},72,&H0000EAFF,&H00FFFFFF,&H00000000,&HCC000000,-1,0,0,0,100,100,0,0,3,10,4,5,70,70,0,1
Style: BrandHUD,{font_name},34,&H00FFE500,&H00FFFFFF,&H00000000,&H99000000,-1,0,0,0,100,100,1,0,3,6,0,7,48,48,110,1
Style: StepHUD,{font_name},34,&H00FFFFFF,&H0000FFFF,&H00000000,&H99000000,-1,0,0,0,100,100,1,0,3,6,0,9,48,48,110,1
Style: SubscribeCTA,{font_name},42,&H00FFFFFF,&H0000FFFF,&H000000CC,&HCC0000AA,-1,0,0,0,100,100,1,0,3,4,0,2,80,140,395,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines: list[str] = []
    cursor = 0.0
    total_scenes = len(audios)
    total_est = sum(a.duration for a in audios)

    # Consistent top-left channel watermark HUD (matches style-sheet.md)
    if total_est > 0:
        lines.append(
            f"Dialogue: 2,{_ass_timestamp(0.0)},{_ass_timestamp(total_est)},BrandHUD,,0,0,0,,{config.channel_name}"
        )

    # Golden 3-second scroll-stopping Hook Headline badge (0.0s -> 2.5s, centered inside 9:16 Safe Zone!)
    if config.enable_hook_headline and hook_headline.strip():
        hk_anim = r"{\pos(540,760)\fad(70,220)\fscx78\fscy78\t(0,140,\fscx108\fscy108)\t(140,240,\fscx100\fscy100)}"
        lines.append(
            f"Dialogue: 3,{_ass_timestamp(0.0)},{_ass_timestamp(min(2.5, total_est))},HookBadge,,0,0,0,,{hk_anim}{_escape_ass_text(hook_headline)}"
        )

    for s_idx, sa in enumerate(audios):
        scene_start = cursor
        scene_end = cursor + sa.duration

        # Top-right scene progress indicator (e.g. 01/06) boosts retention till the final scene
        lines.append(
            f"Dialogue: 2,{_ass_timestamp(scene_start)},{_ass_timestamp(scene_end)},StepHUD,,0,0,0,,{s_idx + 1:02d}/{total_scenes:02d}"
        )

        if sa.caption_highlight:
            hl_text = _escape_ass_text(sa.caption_highlight)
            # Bouncy pop-in scale + fade animation like viral Shorts badges
            hl_anim = r"{\fad(120,100)\fscx75\fscy75\t(0,140,\fscx108\fscy108)\t(140,220,\fscx100\fscy100)}"
            lines.append(
                f"Dialogue: 1,{_ass_timestamp(scene_start)},{_ass_timestamp(scene_end)},Highlight,,0,0,0,,{hl_anim}{hl_text}"
            )

        # Fast-paced 3-word viral captions with KARAOKE active-word highlight using WordBoundary!
        # Keep each word's Bengali conjuncts intact inside libass/HarfBuzz (no glyph splitting).
        cap_anim = r"{\fad(55,45)\fscx88\fscy88\t(0,95,\fscx105\fscy105)\t(95,155,\fscx100\fscy100)}"
        if sa.word_timings and config.enable_karaoke:
            wt = sa.word_timings
            for pos in range(0, len(wt), 3):
                group = wt[pos : pos + 3]
                for active_i, active_w in enumerate(group):
                    t_start = scene_start + active_w.start
                    if active_i + 1 < len(group):
                        t_end = scene_start + group[active_i + 1].start
                    elif pos + 3 < len(wt):
                        nxt = scene_start + wt[pos + 3].start
                        t_end = nxt - 0.01 if (nxt - (scene_start + active_w.end)) < 0.40 else scene_start + active_w.end
                    else:
                        t_end = scene_end - 0.03
                    t_end = min(scene_end - 0.02, max(t_start + 0.12, t_end))

                    # Highlight ONLY the currently spoken word in electric yellow, rest crisp white
                    parts: list[str] = []
                    for j, w in enumerate(group):
                        safe_w = _escape_ass_text(w.text)
                        if j == active_i:
                            parts.append(r"{\c&H0000EAFF&\fscx108\fscy108}" + safe_w + r"{\c&H00FFFFFF&\fscx100\fscy100}")
                        else:
                            parts.append(safe_w)
                    line_anim = cap_anim if active_i == 0 else ""
                    lines.append(
                        f"Dialogue: 0,{_ass_timestamp(t_start)},{_ass_timestamp(t_end)},Caption,,0,0,0,,{line_anim}{' '.join(parts)}"
                    )
        elif sa.word_timings:
            wt = sa.word_timings
            for grp_idx, pos in enumerate(range(0, len(wt), 3)):
                group = wt[pos : pos + 3]
                t_start = scene_start + group[0].start
                t_end = scene_start + group[-1].end
                if pos + 3 < len(wt):
                    next_start = scene_start + wt[pos + 3].start
                    if next_start > t_end and (next_start - t_end) < 0.45:
                        t_end = next_start - 0.02
                t_end = min(scene_end - 0.03, max(t_start + 0.18, t_end))
                chunk_text = " ".join(w.text for w in group)
                style_name = "CaptionAlt" if grp_idx % 2 == 1 else "Caption"
                lines.append(
                    f"Dialogue: 0,{_ass_timestamp(t_start)},{_ass_timestamp(t_end)},{style_name},,0,0,0,,{cap_anim}{_escape_ass_text(chunk_text)}"
                )
        else:
            chunks = _split_into_chunks(sa.narration, max_words=3)
            if chunks:
                weights = [max(1, len(c)) for c in chunks]
                total_weight = sum(weights)
                t = scene_start
                usable = max(0.4, sa.duration - 0.10)
                for i, (chunk, w) in enumerate(zip(chunks, weights)):
                    dur = usable * (w / total_weight)
                    t_end = scene_end - 0.04 if i == len(chunks) - 1 else min(scene_end - 0.04, t + dur)
                    style_name = "CaptionAlt" if i % 2 == 1 else "Caption"
                    lines.append(
                        f"Dialogue: 0,{_ass_timestamp(t)},{_ass_timestamp(t_end)},{style_name},,0,0,0,,{cap_anim}{_escape_ass_text(chunk)}"
                    )
                    t = t_end

        cursor = scene_end

    # Subtle animated Subscribe pill during the final 3.8 seconds to boost subscribers
    total_dur = cursor
    if total_dur >= 6.0:
        cta_start = max(0.0, total_dur - 3.8)
        cta_anim = r"{\fad(200,250)\fscx85\fscy85\t(0,180,\fscx105\fscy105)\t(180,320,\fscx100\fscy100)}"
        lines.append(
            f"Dialogue: 2,{_ass_timestamp(cta_start)},{_ass_timestamp(total_dur)},SubscribeCTA,,0,0,0,,{cta_anim}LIKE 👍  •  COMMENT 💬  •  SUBSCRIBE 🔔"
        )

    ass_path.write_text(header + "\n".join(lines) + "\n", encoding="utf-8-sig")
    return ass_path


def _pick_character_host(characters_dir: Path, topic: str = "", narration: str = "") -> Path | None:
    """Pick a topic-matched 2D cartoon HUMAN host character (up to 8 topic modes)."""
    if not characters_dir.exists():
        return None
    available = {p.stem.lower(): p for p in characters_dir.iterdir() if p.suffix.lower() == ".png"}
    if not available:
        return None

    text = f"{topic} {narration}".lower()
    mode_keywords: list[tuple[str, tuple[str, ...]]] = [
        ("space", ("space", "isro", "nasa", "iss", "astronaut", "moon", "mars", "rocket", "orbit", "galaxy", "chandrayaan", "gaganyaan", "মহাকাশ", "ইসরো", "নাসা", "নভোচারী", "রকেট", "গগনযান", "চন্দ্রযান")),
        ("science", ("science", "scientist", "brain", "research", "study", "dna", "biology", "physics", "bacteria", "health", "medicine", "doctor", "psychology", "বিজ্ঞান", "বিজ্ঞানী", "মস্তিষ্ক", "গবেষণা", "আবিষ্কার", "স্বাস্থ্য")),
        ("tech", ("tech", "ai", "robot", "apple", "google", "iphone", "game", "gaming", "ps5", "xbox", "switch", "fortnite", "minecraft", "gta", "software", "chip", "টেক", "গেম", "রোবট", "স্মার্টফোন")),
        ("sports", ("cricket", "football", "ipl", "fifa", "olympic", "virat", "rohit", "messi", "ronaldo", "match", "world cup", "stadium", "player", "sport", "ক্রিকেট", "ফুটবল", "খেলা", "ম্যাচ", "বিশ্বকাপ", "চ্যাম্পিয়ন")),
        ("nature", ("nature", "animal", "wildlife", "ocean", "sea", "forest", "cyclone", "weather", "rain", "earthquake", "volcano", "plant", "river", "bird", "catfish", "shark", "প্রকৃতি", "প্রাণী", "সমুদ্র", "ঘূর্ণিঝড়", "বৃষ্টি", "আবহাওয়া", "জঙ্গল")),
        ("history", ("history", "ancient", "temple", "heritage", "myth", "empire", "king", "archaeology", "pyramid", "museum", "culture", "festival", "anime", "movie", "cinema", "ইতিহাস", "প্রাচীন", "মন্দির", "ঐতিহ্য", "রহস্য", "রাজা", "সিনেমা")),
        ("finance", ("gold", "silver", "stock", "market", "sensex", "nifty", "economy", "bank", "money", "rupee", "price", "sebi", "tax", "business", "investment", "সোনা", "টাকা", "বাজার", "ব্যাংক", "অর্থনীতি", "শেয়ার", "দাম")),
    ]
    for mode, keywords in mode_keywords:
        if mode in available and any(k in text for k in keywords):
            return available[mode]
    if "news" in available:
        return available["news"]
    return sorted(available.values())[0]


def _pick_mascot(mascot_dir: Path, idx: int, narration: str = "") -> Path | None:
    """Legacy stick-figure mascot selector (kept unused when ENABLE_MASCOT=false)."""
    return None


def _render_scene_clip(
    config: AgentConfig,
    media: SceneMedia,
    audio: SceneAudio,
    clip_path: Path,
    topic: str = "",
) -> Path:
    """Render a single 1080x1920 scene segment synced with its Bengali narration audio."""
    w, h, fps = config.video_width, config.video_height, config.video_fps
    dur = audio.duration
    frames = max(1, int(round(dur * fps)))

    mascot_path = (
        _pick_character_host(config.characters_dir, topic, audio.narration)
        if config.enable_character_host
        else (_pick_mascot(config.mascot_dir, media.index, audio.narration) if config.enable_mascot else None)
    )

    if media.kind == "video":
        vf = (
            f"scale={w}:{h}:force_original_aspect_ratio=increase,"
            f"crop={w}:{h},setsar=1,fps={fps},"
            f"eq=brightness=-0.08:saturation=1.08"
        )
        if mascot_path:
            # Lively breathing + bouncy hop + smooth slide-in + gentle sway so mascot feels truly alive!
            mc_x = "if(lt(t,0.40),W-w-18+(1-t/0.40)*300,W-w-22+14*sin(t*2.4))"
            mc_y = "H-h-92+20*abs(sin(t*3.1))-10+6*sin(t*6.2)"
            mc_scale = "w='300*(1+0.035*sin(t*4.2))':h='-1':eval=frame"
            cmd = [
                _ffmpeg_bin(),
                "-y",
                "-stream_loop",
                "-1",
                "-i",
                str(media.path),
                "-i",
                str(audio.audio_path),
                "-loop",
                "1",
                "-i",
                str(mascot_path),
                "-filter_complex",
                f"[0:v]{vf}[bg];[2:v]scale={mc_scale}[mc];[bg][mc]overlay=x='{mc_x}':y='{mc_y}'[v]",
                "-map",
                "[v]",
                "-map",
                "1:a:0",
                "-af",
                f"apad=whole_dur={dur:.3f}",
                "-t",
                f"{dur:.3f}",
                "-c:v",
                "libx264",
                "-preset",
                "fast",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                "-b:a",
                "192k",
                "-ar",
                "44100",
                str(clip_path),
            ]
        else:
            cmd = [
                _ffmpeg_bin(),
                "-y",
                "-stream_loop",
                "-1",
                "-i",
                str(media.path),
                "-i",
                str(audio.audio_path),
                "-vf",
                vf,
                "-map",
                "0:v:0",
                "-map",
                "1:a:0",
                "-af",
                f"apad=whole_dur={dur:.3f}",
                "-t",
                f"{dur:.3f}",
                "-c:v",
                "libx264",
                "-preset",
                "fast",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                "-b:a",
                "192k",
                "-ar",
                "44100",
                str(clip_path),
            ]
    else:
        # Smoothstep / cosine eased camera motion (zero jitter, silky viral Shorts feel!)
        denom = max(1, frames - 1)
        p = f"(on/{denom})"
        ease = f"(0.5-0.5*cos(PI*{p}))"  # smooth start & finish
        motion_mode = media.index % 4
        if config.enable_eased_motion:
            if motion_mode == 0:
                zp = (
                    f"zoompan=z='1.02+0.16*{ease}':"
                    f"x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
                    f"d={frames}:s={w}x{h}:fps={fps}"
                )
            elif motion_mode == 1:
                zp = (
                    f"zoompan=z='1.18-0.16*{ease}':"
                    f"x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
                    f"d={frames}:s={w}x{h}:fps={fps}"
                )
            elif motion_mode == 2:
                zp = (
                    f"zoompan=z='1.14':"
                    f"x='(iw-iw/zoom)*{ease}':y='ih/2-(ih/zoom/2)':"
                    f"d={frames}:s={w}x{h}:fps={fps}"
                )
            else:
                zp = (
                    f"zoompan=z='1.14':"
                    f"x='(iw-iw/zoom)*(1-{ease})':y='ih/2-(ih/zoom/2)':"
                    f"d={frames}:s={w}x{h}:fps={fps}"
                )
        else:
            zp = (
                f"zoompan=z='min(zoom+0.0022,1.22)':"
                f"x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
                f"d={frames}:s={w}x{h}:fps={fps}"
            )

        # At most ONE subtle lightweight overlay per scene (gentle warm/cool glow shimmer)
        overlay_fx = ""
        if config.enable_glow_overlay:
            glow_color = "0x00E5FF@0.06" if media.index % 2 == 0 else "0xFFD166@0.06"
            overlay_fx = f",drawbox=x=0:y=0:w=iw:h=ih:color={glow_color}:t=fill"

        fade_out_start = max(0.1, dur - 0.16)
        # Smart 9:16 framing: portrait images stay full-bleed; wide/landscape photos (16:9 / 4:3)
        # use blurred background fill so NOTHING important (faces, logos, text) gets cropped off!
        is_landscape = False
        try:
            from PIL import Image as _PilImg

            with _PilImg.open(media.path) as _im:
                iw, ih = _im.size
                is_landscape = ih > 0 and (iw / ih) > 1.05
        except Exception:
            is_landscape = False

        if is_landscape:
            # Blur-fit landscape photo cleanly inside 9:16 canvas (zero horizontal cropping!)
            bg_fit = (
                f"split=2[fg_src][bg_src];"
                f"[bg_src]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},boxblur=24:2,eq=brightness=-0.12[bg_blur];"
                f"[fg_src]scale={w}:{h}:force_original_aspect_ratio=decrease[fg_fit];"
                f"[bg_blur][fg_fit]overlay=(W-w)/2:(H-h)/2,"
                f"scale={w * 2}:{h * 2},"
                f"{zp},"
                f"unsharp=3:3:0.45:3:3:0.0,"
                f"setsar=1,eq=brightness=-0.04:contrast=1.06:saturation=1.20"
                f"{overlay_fx},"
                f"fade=t=in:st=0:d=0.14,fade=t=out:st={fade_out_start:.2f}:d=0.16"
            )
            vf = bg_fit
        else:
            vf = (
                f"scale={w * 2}:{h * 2}:force_original_aspect_ratio=increase,"
                f"crop={w * 2}:{h * 2},"
                f"{zp},"
                f"unsharp=3:3:0.45:3:3:0.0,"
                f"setsar=1,eq=brightness=-0.04:contrast=1.06:saturation=1.20"
                f"{overlay_fx},"
                f"fade=t=in:st=0:d=0.14,fade=t=out:st={fade_out_start:.2f}:d=0.16"
            )
        if mascot_path:
            # Lively breathing + bouncy hop + smooth slide-in + gentle sway so mascot feels truly alive!
            mc_x = "if(lt(t,0.40),W-w-18+(1-t/0.40)*300,W-w-22+14*sin(t*2.4))"
            mc_y = "H-h-92+20*abs(sin(t*3.1))-10+6*sin(t*6.2)"
            mc_scale = "w='300*(1+0.035*sin(t*4.2))':h='-1':eval=frame"
            cmd = [
                _ffmpeg_bin(),
                "-y",
                "-loop",
                "1",
                "-i",
                str(media.path),
                "-i",
                str(audio.audio_path),
                "-loop",
                "1",
                "-i",
                str(mascot_path),
                "-filter_complex",
                f"[0:v]{vf}[bg];[2:v]scale={mc_scale}[mc];[bg][mc]overlay=x='{mc_x}':y='{mc_y}'[v]",
                "-map",
                "[v]",
                "-map",
                "1:a:0",
                "-af",
                f"apad=whole_dur={dur:.3f}",
                "-t",
                f"{dur:.3f}",
                "-c:v",
                "libx264",
                "-preset",
                "fast",
                "-crf",
                "16",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                "-b:a",
                "192k",
                "-ar",
                "48000",
                str(clip_path),
            ]
        else:
            cmd = [
                _ffmpeg_bin(),
                "-y",
                "-loop",
                "1",
                "-i",
                str(media.path),
                "-i",
                str(audio.audio_path),
                "-vf",
                vf,
                "-map",
                "0:v:0",
                "-map",
                "1:a:0",
                "-af",
                f"apad=whole_dur={dur:.3f}",
                "-t",
                f"{dur:.3f}",
                "-c:v",
                "libx264",
                "-preset",
                "fast",
                "-crf",
                "16",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                "-b:a",
                "192k",
                "-ar",
                "48000",
                str(clip_path),
            ]

    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    return clip_path


def _pick_bgm(music_dir: Path) -> Path | None:
    if not music_dir.exists():
        return None
    tracks = [p for p in music_dir.iterdir() if p.suffix.lower() in {".mp3", ".wav", ".m4a"}]
    return random.choice(tracks) if tracks else None


def _escape_filter_path(path: Path) -> str:
    """Escape a filesystem path for FFmpeg filter_complex/subtitles on Windows & Linux."""
    s = path.resolve().as_posix()
    s = s.replace(":", r"\:")
    s = s.replace("'", r"\'")
    return s


def compose_short_video(
    config: AgentConfig,
    medias: list[SceneMedia],
    audios: list[SceneAudio],
    work_dir: Path,
    output_path: Path,
    hook_headline: str = "",
    topic: str = "",
) -> Path:
    """Combine all scene clips, burn Bengali subtitles, mix optional BGM, and save final MP4."""
    ensure_ffmpeg_available()
    work_dir.mkdir(parents=True, exist_ok=True)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    # 1. Render each scene clip
    clip_paths: list[Path] = []
    for media, audio in zip(medias, audios):
        clip_path = work_dir / f"clip_{media.index:02d}.mp4"
        _render_scene_clip(config, media, audio, clip_path, topic=topic)
        clip_paths.append(clip_path)
        logger.info("Rendered clip %s (%.2fs)", clip_path.name, audio.duration)

    # 2. Concatenate scene clips (use smooth varied xfade transitions when enabled, fallback to concat!)
    merged_path = work_dir / "merged.mp4"
    xfade_ok = False
    if config.enable_xfade and len(clip_paths) >= 2:
        try:
            td = 0.28  # crisp transition duration (seconds)
            trans_list = ["slideleft", "fade", "wipeleft", "smoothup"]
            inputs: list[str] = []
            for p in clip_paths:
                inputs.extend(["-i", str(p)])

            # Chain video xfade filters while keeping audio strictly aligned via acrossfade
            v_chains: list[str] = []
            a_chains: list[str] = []
            offset = audios[0].duration - td
            last_v = "[0:v]"
            last_a = "[0:a]"
            for i in range(1, len(clip_paths)):
                tr = trans_list[(i - 1) % len(trans_list)]
                out_v = f"[vx{i}]"
                out_a = f"[ax{i}]"
                v_chains.append(
                    f"{last_v}[{i}:v]xfade=transition={tr}:duration={td:.2f}:offset={max(0.1, offset):.3f}{out_v}"
                )
                a_chains.append(
                    f"{last_a}[{i}:a]acrossfade=d={td:.2f}{out_a}"
                )
                last_v = out_v
                last_a = out_a
                if i < len(clip_paths) - 1:
                    offset += audios[i].duration - td

            fc = ";".join(v_chains + a_chains)
            subprocess.run(
                [
                    _ffmpeg_bin(),
                    "-y",
                    *inputs,
                    "-filter_complex",
                    fc,
                    "-map",
                    last_v,
                    "-map",
                    last_a,
                    "-c:v",
                    "libx264",
                    "-preset",
                    "fast",
                    "-crf",
                    "16",
                    "-pix_fmt",
                    "yuv420p",
                    "-c:a",
                    "aac",
                    "-b:a",
                    "192k",
                    "-ar",
                    "48000",
                    str(merged_path),
                ],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
            )
            xfade_ok = True
            logger.info("Applied smooth varied xfade transitions across %d scenes.", len(clip_paths))
        except Exception as exc:
            logger.warning("xfade transition failed (%s); falling back to clean concat.", str(exc)[:100])

    if not xfade_ok:
        concat_file = work_dir / "concat.txt"
        concat_lines = [f"file '{p.resolve().as_posix()}'" for p in clip_paths]
        concat_file.write_text("\n".join(concat_lines) + "\n", encoding="utf-8")
        subprocess.run(
            [
                _ffmpeg_bin(),
                "-y",
                "-f",
                "concat",
                "-safe",
                "0",
                "-i",
                str(concat_file),
                "-c",
                "copy",
                str(merged_path),
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )

    # Shift subtitle timing slightly when xfade overlapped scenes so audio & karaoke stay 100% synced!
    if xfade_ok and len(audios) >= 2:
        from dataclasses import replace

        adjusted = [
            replace(a, duration=a.duration - (0.28 if i < len(audios) - 1 else 0.0))
            for i, a in enumerate(audios)
        ]
    else:
        adjusted = audios

    # 3. Generate Bengali ASS subtitles (karaoke active-word highlight + 9:16 Safe Zone + Hook badge)
    ass_path = _write_ass_subtitles(config, adjusted, work_dir / "subtitles.ass", hook_headline=hook_headline)
    ass_filter = f"ass='{_escape_filter_path(ass_path)}'"
    if config.subtitle_font_path:
        fonts_dir = Path(config.subtitle_font_path).resolve().parent
        ass_filter += f":fontsdir='{_escape_filter_path(fonts_dir)}'"

    # 4. Burn subtitles + dark bottom vignette + animated top progress bar + pro audio mastering + SFX
    total_dur = sum(a.duration for a in adjusted)
    bgm = _pick_bgm(config.music_dir)
    progress_bar = (
        f"drawbox=x=0:y=0:w=iw:h=14:color=white@0.22:t=fill,"
        f"drawbox=x=0:y=0:w='iw*min(t/{max(0.5, total_dur):.2f},1)':h=14:color=0x00E5FF@0.95:t=fill"
    )
    vf_chain = f"drawbox=x=0:y=ih-620:w=iw:h=620:color=black@0.38:t=fill,{progress_bar},{ass_filter}"

    # Ensure free Micro-SFX clips exist if enabled
    sfx_map: dict[str, Path] = {}
    if config.enable_sfx:
        try:
            from agent.sfx_manager import ensure_sfx_assets

            sfx_map = ensure_sfx_assets(config.sfx_dir)
        except Exception as exc:
            logger.debug("SFX skipped safely: %s", exc)

    # Pre-encode to temp file if running true 2-pass loudnorm after mix
    render_target = work_dir / "pre_loudnorm.mp4" if config.enable_loudnorm else output_path
    # Skip 1-pass inline loudnorm when 2-pass will run cleanly on the final mix
    loudnorm_af = ""

    if bgm and config.bgm_volume > 0:
        logger.info(
            "Mixing BGM: %s (vol=%.2f, ducking=%s, loudnorm=%s, sfx=%s)",
            bgm.name,
            config.bgm_volume,
            config.enable_audio_ducking,
            config.enable_loudnorm,
            bool(sfx_map),
        )
        wave_fc = (
            f"[0:a]showwaves=s=680x56:mode=cline:colors=0x00E5FF@0.88:rate={config.video_fps},colorkey=0x000000:0.12:0.15[wv];"
            f"[v0][wv]overlay=x=(W-w)/2:y=H-365[v];"
            if config.enable_waveform
            else ""
        )
        v_out_label = "[v0]" if config.enable_waveform else "[v]"

        # Pro BGM sidechain ducking (BGM automatically dips when narrator speaks!)
        if config.enable_audio_ducking:
            audio_mix = (
                f"[0:a]asplit=2[voice_main][voice_sc];"
                f"[1:a]volume={config.bgm_volume * 1.4:.3f},afade=t=out:st={max(0, total_dur - 1.5):.2f}:d=1.5[bgm_raw];"
                f"[bgm_raw][voice_sc]sidechaincompress=threshold=0.03:ratio=6:attack=40:release=320[bgm_duck];"
                f"[voice_main][bgm_duck]amix=inputs=2:duration=first:dropout_transition=2"
            )
        else:
            audio_mix = (
                f"[1:a]volume={config.bgm_volume:.3f},afade=t=out:st={max(0, total_dur - 1.5):.2f}:d=1.5[bgm];"
                f"[0:a][bgm]amix=inputs=2:duration=first:dropout_transition=2"
            )

        extra_inputs: list[str] = []
        sfx_chains: list[str] = []
        sfx_labels: list[str] = []
        in_idx = 2

        if sfx_map.get("pop"):
            extra_inputs.extend(["-i", str(sfx_map["pop"])])
            sfx_chains.append(f"[{in_idx}:a]volume={config.sfx_volume:.2f},adelay=50|50[sfx_pop]")
            sfx_labels.append("[sfx_pop]")
            in_idx += 1

        if sfx_map.get("whoosh") and len(adjusted) >= 2:
            # Play a subtle whoosh right at the first scene cut transition
            first_cut_ms = max(200, int((adjusted[0].duration - 0.12) * 1000))
            extra_inputs.extend(["-i", str(sfx_map["whoosh"])])
            sfx_chains.append(f"[{in_idx}:a]volume={config.sfx_volume:.2f},adelay={first_cut_ms}|{first_cut_ms}[sfx_wh]")
            sfx_labels.append("[sfx_wh]")
            in_idx += 1

        if sfx_labels:
            sfx_fc = ";".join(sfx_chains) + ";"
            n_mix = 1 + len(sfx_labels)
            audio_final = (
                f"{audio_mix}[base_a];{sfx_fc}"
                f"[base_a]{''.join(sfx_labels)}amix=inputs={n_mix}:duration=first:normalize=0{loudnorm_af}[a]"
            )
        else:
            audio_final = f"{audio_mix}{loudnorm_af}[a]"

        cmd = [
            _ffmpeg_bin(),
            "-y",
            "-i",
            str(merged_path),
            "-stream_loop",
            "-1",
            "-i",
            str(bgm),
            *extra_inputs,
            "-filter_complex",
            f"[0:v]{vf_chain}{v_out_label};{wave_fc}{audio_final}",
            "-map",
            "[v]",
            "-map",
            "[a]",
            "-t",
            f"{total_dur:.3f}",
            "-c:v",
            "libx264",
            "-preset",
            "medium",
            "-crf",
            "18",
            "-profile:v",
            "high",
            "-level",
            "4.1",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-ar",
            "48000",
            "-movflags",
            "+faststart",
            str(render_target),
        ]
    else:
        cmd = [
            _ffmpeg_bin(),
            "-y",
            "-i",
            str(merged_path),
            "-vf",
            vf_chain,
            "-c:v",
            "libx264",
            "-preset",
            "medium",
            "-crf",
            "18",
            "-profile:v",
            "high",
            "-level",
            "4.1",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-ar",
            "48000",
            "-movflags",
            "+faststart",
            str(render_target),
        ]

    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    if config.enable_loudnorm:
        _apply_two_pass_loudnorm(render_target, output_path)
    logger.info("Final YouTube Short ready: %s (%.1fs)", output_path, total_dur)
    return output_path


def _apply_two_pass_loudnorm(input_mp4: Path, output_mp4: Path) -> None:
    """Apply true 2-pass EBU R128 loudness normalization (-14 LUFS) with 1-pass safe fallback."""
    import json as _json
    import re as _re

    ff = _ffmpeg_bin()
    # Pass 1: measure integrated loudness JSON
    measured: dict[str, str] | None = None
    try:
        p1 = subprocess.run(
            [
                ff, "-y", "-i", str(input_mp4),
                "-af", "loudnorm=I=-14:TP=-1.5:LRA=11:print_format=json",
                "-f", "null", "-",
            ],
            capture_output=True,
            text=True,
            timeout=90,
        )
        m = _re.search(r"\{\s*\"input_i\".*?\}", p1.stderr or "", _re.DOTALL)
        if m:
            measured = _json.loads(m.group(0))
    except Exception as exc:
        logger.debug("2-pass loudnorm measurement skipped: %s", exc)

    if measured and all(k in measured for k in ("input_i", "input_tp", "input_lra", "input_thresh", "target_offset")):
        af = (
            f"loudnorm=I=-14:TP=-1.5:LRA=11:"
            f"measured_I={measured['input_i']}:"
            f"measured_TP={measured['input_tp']}:"
            f"measured_LRA={measured['input_lra']}:"
            f"measured_thresh={measured['input_thresh']}:"
            f"offset={measured['target_offset']}:linear=true"
        )
        mode_lbl = "2-pass linear"
    else:
        af = "loudnorm=I=-14:TP=-1.5:LRA=11"
        mode_lbl = "1-pass fallback"

    subprocess.run(
        [
            ff, "-y", "-i", str(input_mp4),
            "-af", af,
            "-c:v", "copy",
            "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
            "-movflags", "+faststart",
            str(output_mp4),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    logger.info("Applied %s EBU R128 loudnorm (-14 LUFS).", mode_lbl)
