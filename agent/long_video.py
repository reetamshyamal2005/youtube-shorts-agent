"""100% FREE Sunday Weekly Top 5 Long Video Generator (16:9, 1920x1080, ~4-5 min).

Builds a crisp broadcast-style Top 5 Breaking News Roundup (Intro + News 1-5 + Outro)
with exact timestamped YouTube Chapters, pure Indian Bengali (`bn`) or global English (`en`),
real copyright-safe Wikipedia/Wikimedia photos, and FFmpeg + libass rendering.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import shutil
import subprocess
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from google import genai
from google.genai import types

from agent.config import AgentConfig, resolve_media_binary
from agent.daily_planner import _fetch_all_sources
from agent.history import TopicHistory
from agent.media_fetcher import _fetch_wikipedia_lead_image, _search_wikimedia_commons, _verify_image_relevance
from agent.notifier import send_alert, send_email_alert
from agent.script_writer import Scene, ShortScript
from agent.voice_generator import _synthesize_one, _trim_silence, probe_duration
from agent.thumbnail_maker import make_long_thumbnail
from agent.youtube_uploader import upload_short_to_youtube, upload_thumbnail

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-7s | %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("long-video")

LONG_W, LONG_H, LONG_FPS = 1920, 1080, 24


@dataclass
class LongSegment:
    label: str  # e.g. "INTRO", "NEWS 1/5", "OUTRO"
    chapter_title: str
    narration: str
    visual_query: str
    audio_path: Path | None = None
    duration: float = 0.0
    image_path: Path | None = None


def _fmt_chapter_time(seconds: float) -> str:
    s = max(0, int(seconds))
    return f"{s // 60}:{s % 60:02d}"


def _fmt_ass_time(seconds: float) -> str:
    cs = max(0, int(round(seconds * 100)))
    h = cs // 360000
    m = (cs % 360000) // 6000
    s = (cs % 6000) // 100
    c = cs % 100
    return f"{h}:{m:02d}:{s:02d}.{c:02d}"


_BORING_PHONE_MARKERS = (
    "dummy unit", "dummy units", "camera specs", "battery", "mah", "snapdragon",
    "geekbench", "renders leaked", "phone leak", "redmi", "realme", "iqoo",
    "oneplus", "vivo ", "oppo ", "poco ", "moto ", "smartphone launch",
)


def _is_boring_phone_fluff(title: str) -> bool:
    tl = (title or "").lower()
    return any(m in tl for m in _BORING_PHONE_MARKERS)


def _select_top5_stories(config: AgentConfig, lang: str) -> list[dict[str, str]]:
    """Collect 5 distinct high-interest recent stories tailored to channel audience (en=Global, bn=World+India)."""
    is_en = (lang or "bn").strip().lower() == "en"
    blocked = (
        "bangladesh", "pakistan", "dhaka", "karachi", "lahore", "islamabad",
        "sheikh hasina", "মুহাম্মদ ইউনূস", "বাংলাদেশ", "পাকিস্তান",
    )
    stories: list[dict[str, str]] = []
    seen: set[str] = set()

    # 1. Start with fresh live 24h headlines (newest-first, no boring phone leaks, no foreign scrapers!)
    try:
        from agent.daily_planner import _is_clean_english_publisher

        live = _fetch_all_sources(config)
        # Sort newest-first
        def _age_key(cand: Any) -> float:
            t = str(getattr(cand, "traffic", "") or "").strip().lower()
            if t.endswith("h"):
                try:
                    return float(t[:-1])
                except Exception:
                    pass
            return 12.0

        live.sort(key=_age_key)
        for c in live:
            k = c.title.strip().lower()
            if any(b in k for b in blocked) or k in seen:
                continue
            if not _is_clean_english_publisher(c.title) or _is_boring_phone_fluff(c.title):
                continue
            # Global Trends: skip routine domestic Indian news (keep only global/science/space/sports/entertainment!)
            if is_en and c.source == "india_top":
                continue
            seen.add(k)
            stories.append({"title": c.title, "context": f"{c.source} ({c.region}, {c.traffic})"})
            if len(stories) >= 24:
                break
    except Exception as exc:
        logger.warning("Live feed fetch warning: %s", exc)

    # 2. Only fall back to recent history if fewer than 10 fresh <=24h stories were found
    if len(stories) < 10:
        hist_path = config.data_dir / ("history_en.json" if is_en else "history.json")
        hist = TopicHistory(hist_path)
        for e in reversed(hist.entries[-12:]):
            t = str(e.get("topic", "")).strip()
            k = t.lower()
            if t and k not in seen and not any(b in k for b in blocked) and not _is_boring_phone_fluff(t):
                seen.add(k)
                stories.append({"title": t, "context": str(e.get("source", "top_news"))})
            if len(stories) >= 30:
                break

    return stories


def _generate_long_script(config: AgentConfig, candidates: list[dict[str, str]], lang: str) -> tuple[str, str, list[str], list[LongSegment]]:
    is_en = lang == "en"
    channel = "Global Trends" if is_en else "Bangla Trendz"
    lang_rule = (
        "Write EVERYTHING in crystal-clear, authoritative global English (like a top TV news anchor)."
        if is_en
        else (
            "Write EVERYTHING in pure, crystal-clear standard Indian Bengali (পশ্চিমবঙ্গের স্পষ্ট ও প্রমিত বাংলা). "
            "STRICTLY avoid Bangladeshi dialect words (use জল, স্নান, নিমন্ত্রণ, বন্ধু/আপনি). "
            "Put `visual_query` in exact English words."
        )
    )
    audience_rule = (
        "AUDIENCE RULE (Global Trends — US, UK, Europe, Asia): Prioritize WORLD-FAMOUS global stories "
        "(Space/NASA/James Webb/SpaceX, Football/Ronaldo/Messi/Mbappe/Yamal, Major Global Science/Wildlife/History, "
        "Giant World Events, Viral Gaming/Anime). Do NOT pick local domestic India news UNLESS it is truly BIG/INTERNATIONAL "
        "(e.g. ISRO global mission, major international impact, world record). Skip boring smartphone spec leaks!"
        if is_en
        else (
            "AUDIENCE RULE (Bangla Trendz — Indian Bengali audience): Pick the BEST mix of BIG WORLD news AND BIG INDIA news "
            "(Football/Cricket mega stars like Ronaldo/Messi/Kohli, Space/ISRO/NASA/James Webb, Major World Events, "
            "Surprising Science/Wildlife/History, Big Entertainment/Viral moments). Indian viewers follow BOTH world & India! "
            "Skip boring smartphone spec leaks!"
        )
    )
    prompt = f"""
You are the lead news anchor & executive producer for '{channel}'.
{audience_rule}
From the candidate headlines below, pick the **5 BIGGEST, MOST INTERESTING, DISTINCT, HIGH-RETENTION** news stories and write a **4 to 5 minute Sunday Top 5 Weekly News Roundup** YouTube video (16:9 long format).

Rules:
- {lang_rule}
- **QUALITY FLOOR (`>= 45/50`):** Internally score every candidate on 5 signals (`name_recognition`, `emotion_curiosity`, `comment_debate`, `visual_appeal`, `channel_fit_history`, each 1–10). Pick ONLY the **5 strongest stories targeting `45+/50`** — reject mediocre, niche, or low-interest filler!
- STRICTLY exclude any Bangladesh or Pakistan news.
- Do NOT invent fake numbers or defamatory claims — stick strictly to known facts in each headline.
- Structure EXACTLY 7 segments:
  1. `INTRO` (~40-50 spoken words): Sharp welcome to the Top 5 biggest news stories of the week.
  2. `NEWS 1/5` (~105-125 spoken words): Detailed, engaging breakdown (what happened, key facts, why it matters).
  3. `NEWS 2/5` (~105-125 spoken words)
  4. `NEWS 3/5` (~105-125 spoken words)
  5. `NEWS 4/5` (~105-125 spoken words)
  6. `NEWS 5/5` (~105-125 spoken words)
  7. `OUTRO` (~45-55 spoken words): Quick wrap-up, ask viewers which story surprised them most (1-5) in comments, and invite them to Subscribe!
- `title`: Catchy, truthful, high-CTR 45-68 char title (strongest words first).
- `description_intro`: First 2 crisp lines (~150 chars) summarizing the Top 5 stories with search keywords.
- `tags`: 8-12 clean search tags.

Return STRICT JSON ONLY:
{{
  "title": "...",
  "description_intro": "...",
  "tags": ["...", "..."],
  "segments": [
    {{"label": "INTRO", "chapter_title": "...", "narration": "...", "visual_query": "..."}},
    {{"label": "NEWS 1/5", "chapter_title": "...", "narration": "...", "visual_query": "..."}},
    {{"label": "NEWS 2/5", "chapter_title": "...", "narration": "...", "visual_query": "..."}},
    {{"label": "NEWS 3/5", "chapter_title": "...", "narration": "...", "visual_query": "..."}},
    {{"label": "NEWS 4/5", "chapter_title": "...", "narration": "...", "visual_query": "..."}},
    {{"label": "NEWS 5/5", "chapter_title": "...", "narration": "...", "visual_query": "..."}},
    {{"label": "OUTRO", "chapter_title": "...", "narration": "...", "visual_query": "..."}}
  ]
}}

Candidate Headlines:
{json.dumps(candidates[:22], ensure_ascii=False, indent=2)}
""".strip()

    client = genai.Client(api_key=config.gemini_api_key)
    data: dict[str, Any] | None = None
    for model_name in (config.gemini_model, "gemini-3.5-flash-lite", "gemini-3.6-flash", "gemini-3.7-flash", "gemini-3.8-flash"):
        try:
            resp = client.models.generate_content(
                model=model_name,
                contents=prompt,
                config=types.GenerateContentConfig(response_mime_type="application/json", temperature=0.5),
            )
            from agent.script_writer import _parse_gemini_json

            data = _parse_gemini_json(resp.text)
            logger.info("Long video script generated via %s!", model_name)
            break
        except Exception as exc:
            logger.warning("Long script model %s busy: %s", model_name, str(exc)[:80])

    if not data or not data.get("segments"):
        raise RuntimeError("Failed to generate weekly long video script.")

    segments = [
        LongSegment(
            label=str(s.get("label", f"PART {i+1}")).strip()[:20],
            chapter_title=str(s.get("chapter_title", f"Story {i}")).strip()[:60],
            narration=str(s.get("narration", "")).strip(),
            visual_query=str(s.get("visual_query", "breaking news world")).strip() or "world news",
        )
        for i, s in enumerate(data["segments"])
        if str(s.get("narration", "")).strip()
    ]
    title = str(data.get("title", f"{channel} Weekly Top 5 News")).strip()[:95]
    desc_intro = str(data.get("description_intro", "")).strip()
    tags = [str(t).strip() for t in (data.get("tags") or []) if str(t).strip()][:12]
    return title, desc_intro, tags, segments


def _fetch_segment_photo(config: AgentConfig, seg: LongSegment, media_dir: Path, idx: int) -> Path | None:
    media_dir.mkdir(parents=True, exist_ok=True)
    # 1. Exact Wikipedia REST lead image
    try:
        m = _fetch_wikipedia_lead_image(seg.visual_query, media_dir, idx)
        if m and m.path.exists():
            if _verify_image_relevance(config, m.path, seg.chapter_title or seg.visual_query):
                return m.path
            m.path.unlink(missing_ok=True)
    except Exception:
        pass
    # 2. Wikimedia Commons search (Vision-Judge verified!)
    try:
        m = _search_wikimedia_commons(seg.visual_query, media_dir, idx)
        if m and m.path.exists():
            if _verify_image_relevance(config, m.path, seg.chapter_title or seg.visual_query):
                return m.path
            m.path.unlink(missing_ok=True)
    except Exception:
        pass
    # 3. Simple clean fallback keyword
    try:
        fallback_q = "breaking news studio globe" if seg.label in ("INTRO", "OUTRO") else "world news"
        m = _search_wikimedia_commons(fallback_q, media_dir, idx)
        if m and m.path.exists():
            return m.path
    except Exception:
        pass
    return None


def _make_placeholder_card(out_path: Path, channel: str, label: str) -> Path:
    from PIL import Image, ImageDraw, ImageFont

    img = Image.new("RGB", (LONG_W, LONG_H), (10, 22, 48))
    d = ImageDraw.Draw(img)
    d.rectangle((0, 0, LONG_W, 18), fill=(0, 229, 255))
    d.rectangle((0, LONG_H - 18, LONG_W, LONG_H), fill=(255, 64, 129))
    try:
        font_big = ImageFont.truetype("C:/Windows/Fonts/segoeuib.ttf", 96)
        font_sub = ImageFont.truetype("C:/Windows/Fonts/segoeui.ttf", 48)
    except Exception:
        font_big = ImageFont.load_default()
        font_sub = ImageFont.load_default()
    d.text((120, 420), channel.upper(), font=font_big, fill=(255, 255, 255))
    d.text((120, 540), label, font=font_sub, fill=(0, 229, 255))
    img.save(out_path, quality=92)
    return out_path


def _build_weekly_thumbnail(out_path: Path, bg_image: Path | None, channel: str, headline: str) -> Path:
    """Build a crisp 1280x720 high-CTR YouTube thumbnail with Pillow (100% free)."""
    from PIL import Image, ImageDraw, ImageFont, ImageOps

    tw, th = 1280, 720
    if bg_image and bg_image.exists():
        try:
            base = Image.open(bg_image).convert("RGB")
            img = ImageOps.fit(base, (tw, th), method=Image.Resampling.LANCZOS)
        except Exception:
            img = Image.new("RGB", (tw, th), (10, 22, 48))
    else:
        img = Image.new("RGB", (tw, th), (10, 22, 48))

    overlay = Image.new("RGBA", (tw, th), (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    od.rectangle((0, 0, tw, th), fill=(6, 12, 28, 125))
    od.rectangle((0, th - 260, tw, th), fill=(6, 12, 28, 210))
    img = Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")

    d = ImageDraw.Draw(img)
    d.rectangle((0, 0, tw, 12), fill=(0, 229, 255))
    d.rectangle((0, th - 12, tw, th), fill=(255, 64, 129))
    d.rounded_rectangle((46, 44, 370, 118), radius=16, fill=(255, 213, 79))

    def _font(sz: int, bold: bool = True) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
        for p in (
            "C:/Windows/Fonts/segoeuib.ttf" if bold else "C:/Windows/Fonts/segoeui.ttf",
            "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        ):
            if Path(p).exists():
                return ImageFont.truetype(p, sz)
        return ImageFont.load_default()

    f_badge = _font(44, True)
    f_ch = _font(36, True)
    f_title = _font(64, True)
    d.text((70, 56), "TOP 5 NEWS", font=f_badge, fill=(10, 16, 30))
    d.text((400, 62), channel.upper(), font=f_ch, fill=(0, 229, 255))

    short_head = headline.split("#")[0].strip()[:44]
    d.text((52, th - 200), short_head, font=f_title, fill=(255, 255, 255))
    d.text((52, th - 102), "WEEKLY BREAKING ROUNDUP", font=f_ch, fill=(255, 213, 79))
    img.save(out_path, quality=93, optimize=True)
    return out_path


def _write_segment_ass(ass_path: Path, channel: str, seg: LongSegment, font_name: str) -> None:
    dur = max(1.0, seg.duration)
    # Show short clean subtitle lines (split narration into 3-4 readable lower-third chunks)
    words = seg.narration.split()
    chunk_size = 11
    chunks = [" ".join(words[i : i + chunk_size]) for i in range(0, len(words), chunk_size)] or [seg.narration]
    per_chunk = dur / len(chunks)
    lines = [
        "[Script Info]",
        "ScriptType: v4.00+",
        f"PlayResX: {LONG_W}",
        f"PlayResY: {LONG_H}",
        "WrapStyle: 0",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        f"Style: Brand,{font_name},34,&H00FFFFFF,&H00FFFFFF,&H00000000,&HB0121828,1,0,0,0,100,100,1,0,3,2,0,7,48,48,38,1",
        f"Style: Badge,{font_name},40,&H00001820,&H00001820,&H0000E5FF,&H0000E5FF,1,0,0,0,100,100,1,0,3,10,0,9,48,48,38,1",
        f"Style: Cap,{font_name},48,&H00FFFFFF,&H00FFFFFF,&H00000000,&HC00B1020,1,0,0,0,100,100,0,0,3,3,1,2,90,90,56,1",
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
        f"Dialogue: 2,{_fmt_ass_time(0.0)},{_fmt_ass_time(dur)},Brand,,0,0,0,,{channel}  •  WEEKLY TOP 5",
        f"Dialogue: 2,{_fmt_ass_time(0.0)},{_fmt_ass_time(dur)},Badge,,0,0,0,,  {seg.label}  ",
    ]
    for i, ch in enumerate(chunks):
        st = i * per_chunk
        en = min(dur, (i + 1) * per_chunk)
        safe = ch.replace("\n", " ").replace("{", "(").replace("}", ")")
        lines.append(f"Dialogue: 1,{_fmt_ass_time(st)},{_fmt_ass_time(en)},Cap,,0,0,0,,{safe}")
    ass_path.write_text("\n".join(lines), encoding="utf-8")


def _escape_ass_path(path: Path) -> str:
    return str(path.resolve()).replace("\\", "/").replace(":", "\\:")


def _render_segment(seg: LongSegment, work_dir: Path, idx: int, channel: str, font_name: str) -> Path:
    ffmpeg = resolve_media_binary("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("ffmpeg not found!")
    ass_path = work_dir / f"seg_{idx:02d}.ass"
    _write_segment_ass(ass_path, channel, seg, font_name)
    out_mp4 = work_dir / f"seg_{idx:02d}.mp4"
    frames = max(LONG_FPS, int(round(seg.duration * LONG_FPS)))
    zoom_expr = "min(zoom+0.0005,1.08)" if idx % 2 == 0 else "if(eq(on,1),1.08,max(zoom-0.0005,1.0))"
    vf = (
        f"scale={LONG_W}:{LONG_H}:force_original_aspect_ratio=increase,"
        f"crop={LONG_W}:{LONG_H},"
        f"zoompan=z='{zoom_expr}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s={LONG_W}x{LONG_H}:fps={LONG_FPS},"
        f"format=yuv420p,"
        f"ass='{_escape_ass_path(ass_path)}'"
    )
    subprocess.run(
        [
            ffmpeg, "-y",
            "-loop", "1", "-i", str(seg.image_path),
            "-i", str(seg.audio_path),
            "-vf", vf,
            "-t", f"{seg.duration:.3f}",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "128k", "-ar", "44100", "-ac", "2",
            "-shortest",
            str(out_mp4),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    logger.info("Rendered 16:9 segment %s (%.1fs)", seg.label, seg.duration)
    return out_mp4


def run_weekly_long_video(lang: str = "bn", skip_upload: bool = False, privacy: str = "public") -> None:
    lang = (lang or "bn").strip().lower()
    is_en = lang == "en"
    config = AgentConfig()
    if is_en:
        config.default_language = "en"
        config.channel_name = "Global Trends"
        config.history_file = config.data_dir / "history_en.json"
        config.token_file = config.root_dir / "token_en.json"
        config.token_env_var = "YOUTUBE_TOKEN_JSON_EN"
        voices = ["en-US-AndrewNeural", "en-US-AvaNeural"]
        rate = "+8%"
        font_name = "Segoe UI" if Path("C:/Windows/Fonts/segoeui.ttf").exists() else "Noto Sans"
    else:
        config.default_language = "bn"
        config.channel_name = "Bangla Trendz"
        voices = ["bn-IN-BashkarNeural", "bn-IN-TanishaaNeural"]
        rate = "+10%"
        font_name = "Nirmala UI" if Path("C:/Windows/Fonts/Nirmala.ttf").exists() else "Noto Sans Bengali"
    config.ensure_dirs()

    run_id = datetime.now().strftime("%Y%m%d_%H%M%S")
    work_dir = config.tmp_dir / f"long_{lang}_{run_id}"
    work_dir.mkdir(parents=True, exist_ok=True)

    candidates = _select_top5_stories(config, lang)
    if len(candidates) < 5:
        raise RuntimeError(f"Need at least 5 stories, found {len(candidates)}")

    title, desc_intro, tags, segments = _generate_long_script(config, candidates, lang)
    logger.info("[%s] Title: %s (%d segments)", config.channel_name, title, len(segments))

    # Synthesize audio per segment
    for i, seg in enumerate(segments):
        a_path = work_dir / f"seg_{i:02d}.mp3"
        voice = voices[i % len(voices)]
        asyncio.run(_synthesize_one(seg.narration, voice, rate, a_path))
        _trim_silence(a_path)
        seg.audio_path = a_path
        seg.duration = probe_duration(a_path) + 0.35

    # Fetch copyright-safe real photo per segment
    last_good: Path | None = None
    for i, seg in enumerate(segments):
        p = _fetch_segment_photo(config, seg, work_dir / "media", i)
        if p:
            seg.image_path = p
            last_good = p
        elif last_good:
            seg.image_path = last_good
        else:
            seg.image_path = _make_placeholder_card(work_dir / f"card_{i:02d}.jpg", config.channel_name, seg.label)

    # Render & concatenate 16:9 clips
    clips = [_render_segment(seg, work_dir, i, config.channel_name, font_name) for i, seg in enumerate(segments)]
    concat_txt = work_dir / "concat.txt"
    concat_txt.write_text("\n".join(f"file '{c.resolve()}'" for c in clips), encoding="utf-8")

    ffmpeg = resolve_media_binary("ffmpeg")
    raw_out = work_dir / "joined.mp4"
    subprocess.run(
        [ffmpeg, "-y", "-f", "concat", "-safe", "0", "-i", str(concat_txt), "-c", "copy", str(raw_out)],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )

    out_video = config.output_dir / f"weekly_top5_{lang}_{run_id}.mp4"
    bgm_candidates = [
        config.music_dir / "soft_news_bed.mp3",
        config.music_dir / "ambient_tech_pulse.mp3",
    ]
    bgm_file = next((p for p in bgm_candidates if p.exists()), None)
    mixed_ok = False
    if bgm_file is not None:
        try:
            logger.info("Mixing broadcast news BGM (%s) with sidechain ducking + -14 LUFS...", bgm_file.name)
            fc = (
                "[1:a]volume=0.06,aloop=loop=-1:size=2e+09[bg];"
                "[bg][0:a]sidechaincompress=threshold=0.025:ratio=6:attack=40:release=350[ducked];"
                "[0:a][ducked]amix=inputs=2:duration=first:dropout_transition=2,"
                "loudnorm=I=-14:TP=-1.5:LRA=11[aout]"
            )
            subprocess.run(
                [
                    ffmpeg, "-y",
                    "-i", str(raw_out),
                    "-i", str(bgm_file),
                    "-filter_complex", fc,
                    "-map", "0:v", "-map", "[aout]",
                    "-c:v", "copy", "-c:a", "aac", "-b:a", "128k",
                    "-shortest",
                    str(out_video),
                ],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
            )
            mixed_ok = out_video.exists() and out_video.stat().st_size > 10000
        except Exception as exc:
            logger.warning("BGM ducking fallback to voice-only loudnorm: %s", str(exc)[:80])
            out_video.unlink(missing_ok=True)
    if not mixed_ok:
        subprocess.run(
            [
                ffmpeg, "-y", "-i", str(raw_out),
                "-af", "loudnorm=I=-14:TP=-1.5:LRA=11",
                "-c:v", "copy", "-c:a", "aac", "-b:a", "128k",
                str(out_video),
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
    total_dur = probe_duration(out_video)

    # Build exact YouTube Chapters
    chapters: list[str] = []
    cursor = 0.0
    for seg in segments:
        chapters.append(f"{_fmt_chapter_time(cursor)} {seg.label} - {seg.chapter_title}")
        cursor += seg.duration

    hashtags = "#WorldNews #GlobalTrends #Top5News" if is_en else "#BanglaNews #Top5News #WorldNewsBangla"
    description = f"{desc_intro}\n\nChapters:\n" + "\n".join(chapters) + f"\n\n{hashtags}"

    logger.info("Weekly Long Video ready: %s (%.1fs = %.2f min)", out_video, total_dur, total_dur / 60.0)

    thumb_path = config.output_dir / f"weekly_top5_{lang}_{run_id}_thumb.jpg"
    hero_img = next((s.image_path for s in segments if s.label.startswith("NEWS 1") and s.image_path), segments[0].image_path)
    try:
        make_long_thumbnail(
            thumb_path,
            hero_img,
            config.channel_name,
            title,
            fallback_entity="WEEKLY TOP 5 NEWS",
            lang=lang,
        )
        logger.info("Custom 1280x720 thumbnail ready: %s", thumb_path.name)
    except Exception as exc:
        logger.warning("Thumbnail generation skipped: %s", str(exc)[:80])

    if skip_upload:
        logger.info("Upload skipped (--skip-upload). Saved at: %s", out_video)
        return

    script_obj = ShortScript(
        topic="Weekly Top 5 News Roundup",
        title=title,
        description=description[:4900],
        tags=tags,
        category_id="25",
        scenes=[Scene(narration=s.narration, visual_query=s.visual_query) for s in segments],
    )
    vid = upload_short_to_youtube(config, out_video, script_obj, privacy_status=privacy)
    if thumb_path.exists():
        upload_thumbnail(config, vid, thumb_path)
        thumb_path.unlink(missing_ok=True)
    watch_url = f"https://youtu.be/{vid}"
    msg = (
        f"📺 [{config.channel_name}] Sunday Weekly Top 5 Uploaded!\n"
        f"Title: {title}\n"
        f"URL: {watch_url}\n"
        f"Duration: {total_dur/60.0:.2f} min"
    )
    send_alert(msg)
    send_email_alert(f"[{config.channel_name}] Weekly Top 5 Posted!", msg)
    out_video.unlink(missing_ok=True)
    shutil.rmtree(work_dir, ignore_errors=True)
    logger.info("Done! Watch URL: %s", watch_url)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--lang", choices=["bn", "en"], default="bn")
    p.add_argument("--skip-upload", action="store_true")
    p.add_argument("--privacy", choices=["public", "unlisted", "private"], default="public")
    args = p.parse_args()
    run_weekly_long_video(lang=args.lang, skip_upload=args.skip_upload, privacy=args.privacy)
