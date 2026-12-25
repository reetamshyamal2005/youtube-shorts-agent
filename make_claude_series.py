"""Renders, QA-checks, and uploads the 4 custom 10-second 9:16 Bengali anime Shorts."""

from __future__ import annotations

import asyncio
import json
import logging
import shutil
import subprocess
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from agent.config import AgentConfig, resolve_media_binary
from agent.history import TopicHistory
from agent.qa_agent import inspect_short_before_upload
from agent.script_writer import Scene, ShortScript, _clean_description, _clean_tags, _clean_title
from agent.video_composer import _ass_timestamp, _escape_ass_text, _escape_filter_path, _pick_font_name
from agent.voice_generator import _synthesize_one, probe_duration
from agent.youtube_uploader import upload_short_to_youtube

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-7s | %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("claude-anime-series")


@dataclass
class SeriesItem:
    slug: str
    image_path: Path
    voice: str
    voice_rate: str
    narration: str
    captions: list[tuple[float, float, str]]  # (start_ratio, end_ratio, text)
    show_text: bool
    bgm_file: str
    title: str
    description: str
    tags: list[str]
    category_id: str
    source_tag: str
    zoom_mode: str  # "push" | "pull" | "pan_up" | "split_glow"


SERIES_ITEMS = [
    SeriesItem(
        slug="recap_2026",
        image_path=Path("assets/series/recap_2026.jpg"),
        voice="bn-IN-BashkarNeural",
        voice_rate="+16%",
        narration="সুপারমুন, জঙ্গল, গেমিং আর ক্রিকেট! ২০২৬ এর কোন মুহূর্তটা সেরা?",
        captions=[
            (0.00, 0.30, "২০২৬ ইন ১০ সেকেন্ড!"),
            (0.30, 0.62, "সুপারমুন • গেমিং • ক্রিকেট"),
            (0.62, 1.00, "কোন মুহূর্তটা সেরা?"),
        ],
        show_text=True,
        bgm_file="ambient_tech_pulse.mp3",
        title="২০২৬ ইন ১০ সেকেন্ড! আপনার সেরা মুহূর্ত কোনটা? #Shorts",
        description=(
            "২০২৬ সালের সেরা সব মুহূর্ত মাত্র ১০ সেকেন্ডে! সুপারমুন, প্রকৃতি, গেমিং আর ক্রিকেট—আপনার কোনটা সেরা? "
            "কমেন্টে জানান আর ২০২৭-এর আরও অ্যানিমে Shorts-এর জন্য Subscribe করুন!\n\n"
            "#Shorts #2026Recap #AnimeShorts #BanglaShorts #Trending #2027"
        ),
        tags=["2026 recap", "bangla anime shorts", "2026 in 10 seconds", "year end recap", "bangla shorts", "2027"],
        category_id="24",
        source_tag="series_2026_recap",
        zoom_mode="push",
    ),
    SeriesItem(
        slug="hanuman_ep1",
        image_path=Path("assets/series/hanuman_ep1.jpg"),
        voice="bn-IN-BashkarNeural",
        voice_rate="+12%",
        narration="ছোট্ট হনুমান সূর্যকে পাকা ফল ভেবে আকাশে লাফ দিলেন! এরপর কী হলো? পর্ব দুইয়ে!",
        captions=[
            (0.00, 0.34, "পর্ব ১: ছোট্ট হনুমান"),
            (0.34, 0.68, "সূর্যকে পাকা ফল ভেবে লাফ!"),
            (0.68, 1.00, "এরপর কী? পর্ব ২ আসছে!"),
        ],
        show_text=True,
        bgm_file="soft_news_bed.mp3",
        title="ছোট্ট হনুমান আর সূর্য! পর্ব ১ | অ্যানিমে সিরিজ #Shorts",
        description=(
            "ছোট্ট হনুমান সূর্যকে পাকা ফল ভেবে আকাশে লাফ দিলেন! এরপর কী হলো? "
            "পর্ব ২ দেখতে এখনই Subscribe করুন!\n\n"
            "#Shorts #Hanuman #BalHanuman #BanglaAnime #AnimeSeries #BanglaShorts"
        ),
        tags=["bal hanuman", "hanuman anime", "bangla anime series", "episode 1", "hanuman story bangla", "shorts"],
        category_id="24",
        source_tag="series_hanuman_ep1",
        zoom_mode="pan_up",
    ),
    SeriesItem(
        slug="doorway_girl",
        image_path=Path("assets/series/doorway_girl.jpg"),
        voice="bn-IN-TanishaaNeural",
        voice_rate="+14%",
        narration="ঘরে ঢুকেই ভুলে গেলেন কেন এসেছিলেন? একে বলে ডোরওয়ে এফেক্ট—মস্তিষ্ক নতুন ঘরে রিসেট হয়! আপনার সাথেও হয়?",
        captions=[
            (0.00, 0.32, "ঘরে ঢুকেই সব ভুলে যান?"),
            (0.32, 0.70, "ডোরওয়ে এফেক্ট! মস্তিষ্ক রিসেট হয়"),
            (0.70, 1.00, "আপনার সাথেও হয়?"),
        ],
        show_text=True,
        bgm_file="ambient_tech_pulse.mp3",
        title="ঘরে ঢুকেই সব ভুলে যান কেন? ডোরওয়ে এফেক্ট! #Shorts",
        description=(
            "একে বলে ডোরওয়ে এফেক্ট—নতুন ঘরে ঢুকলেই মস্তিষ্ক আগের ফাইল বন্ধ করে রিসেট হয়! "
            "আপনার সাথেও হয়? কমেন্টে জানান ও Subscribe করুন!\n\n"
            "#Shorts #BanglaFacts #DoorwayEffect #AnimeShorts #PsychologyFacts #BanglaShorts"
        ),
        tags=["doorway effect bangla", "bangla facts", "anime narrator", "brain reset", "bangla shorts", "psychology"],
        category_id="28",
        source_tag="series_bangla_facts",
        zoom_mode="pull",
    ),
    SeriesItem(
        slug="nostalgia_split",
        image_path=Path("assets/series/nostalgia_split.jpg"),
        voice="bn-IN-BashkarNeural",
        voice_rate="+10%",
        narration="২০১৬ থেকে ২০২৬—পুরোনো ফোন থেকে নতুন নিয়নে। ১০ বছরে কী বদলালো?",
        captions=[],  # No text requested!
        show_text=False,
        bgm_file="soft_news_bed.mp3",
        title="২০১৬ বনাম ২০২৬: ১০ বছরে কী বদলালো? #Shorts",
        description=(
            "২০১৬-এর উষ্ণ স্মৃতি থেকে ২০২৬-এর আধুনিক নিয়ন—এই ১০ বছরে আপনার জীবনে কী বদলালো? "
            "কমেন্টে জানান!\n\n"
            "#Shorts #Nostalgia #2016vs2026 #AnimeShorts #BanglaShorts #Trending"
        ),
        tags=["2016 vs 2026", "nostalgia anime", "bangla nostalgia", "10 years challenge", "bangla shorts"],
        category_id="24",
        source_tag="series_nostalgia",
        zoom_mode="push",
    ),
]


def _write_minimal_ass(config: AgentConfig, item: SeriesItem, total_dur: float, ass_path: Path) -> Path:
    font_name = _pick_font_name(config)
    header = f"""[Script Info]
Title: {item.slug}
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 0

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Pop,{font_name},66,&H00FFFFFF,&H0000FFFF,&H00000000,&HBB000000,-1,0,0,0,100,100,0,0,1,7,4,2,65,65,280,1
Style: PopAlt,{font_name},68,&H0000EAFF,&H0000FFFF,&H00000000,&HBB000000,-1,0,0,0,100,100,0,0,1,7,4,2,65,65,280,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines: list[str] = []
    anim = r"{\fad(80,80)\fscx86\fscy86\t(0,140,\fscx106\fscy106)\t(140,210,\fscx100\fscy100)}"
    for i, (r_start, r_end, text) in enumerate(item.captions):
        st = "PopAlt" if i % 2 == 1 else "Pop"
        lines.append(
            f"Dialogue: 1,{_ass_timestamp(total_dur * r_start)},{_ass_timestamp(total_dur * r_end)},{st},,0,0,0,,"
            f"{anim}{_escape_ass_text(text)}"
        )
    ass_path.write_text(header + "\n".join(lines) + "\n", encoding="utf-8-sig")
    return ass_path


def render_and_upload_all(skip_upload: bool = False) -> None:
    config = AgentConfig()
    config.ensure_dirs()
    history = TopicHistory(config.history_file)
    ffmpeg = resolve_media_binary("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("FFmpeg not found!")

    for item in SERIES_ITEMS:
        if not item.image_path.exists():
            logger.error("Missing artwork for %s: %s", item.slug, item.image_path)
            continue

        work_dir = config.tmp_dir / f"series_{item.slug}"
        if work_dir.exists():
            shutil.rmtree(work_dir, ignore_errors=True)
        work_dir.mkdir(parents=True, exist_ok=True)

        # 1. Voiceover
        voice_path = work_dir / "voice.mp3"
        asyncio.run(_synthesize_one(item.narration, item.voice, item.voice_rate, voice_path))
        voice_dur = probe_duration(voice_path)
        # Keep each video tight & punchy (~10 seconds or natural voice finish)
        total_dur = max(10.0, round(voice_dur + 0.55, 2))
        fps = 30
        frames = int(round(total_dur * fps))

        # 2. Smooth 9:16 hook zoom/pan animation for seamless replayable loop
        if item.zoom_mode == "push":
            zp = (
                f"zoompan=z='min(zoom+0.0020,1.22)':"
                f"x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s=1080x1920:fps={fps}"
            )
        elif item.zoom_mode == "pull":
            zp = (
                f"zoompan=z='if(eq(on,1),1.20,max(1.0,zoom-0.0018))':"
                f"x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s=1080x1920:fps={fps}"
            )
        else:  # pan_up (Hanuman soaring into the sky!)
            zp = (
                f"zoompan=z='1.18':"
                f"x='iw/2-(iw/zoom/2)':y='(ih-ih/zoom)*(1-on/{max(1, frames)})':d={frames}:s=1080x1920:fps={fps}"
            )

        vf_parts = [
            "scale=2160:3840:force_original_aspect_ratio=increase",
            "crop=2160:3840",
            zp,
            "setsar=1",
            "eq=contrast=1.06:saturation=1.16",
            f"fade=t=in:st=0:d=0.18",
            f"fade=t=out:st={max(0.2, total_dur - 0.30):.2f}:d=0.30",
        ]
        if item.show_text and item.captions:
            ass_path = _write_minimal_ass(config, item, total_dur, work_dir / "cap.ass")
            vf_parts.append(f"ass='{_escape_filter_path(ass_path)}'")

        vf_chain = ",".join(vf_parts)
        bgm_path = config.music_dir / item.bgm_file
        out_video = config.output_dir / f"{item.slug}.mp4"

        if bgm_path.exists():
            cmd = [
                ffmpeg, "-y",
                "-loop", "1", "-i", str(item.image_path),
                "-i", str(voice_path),
                "-stream_loop", "-1", "-i", str(bgm_path),
                "-filter_complex",
                f"[0:v]{vf_chain}[v];"
                f"[1:a]apad=whole_dur={total_dur:.3f}[va];"
                f"[2:a]volume=0.12,afade=t=in:st=0:d=0.4,afade=t=out:st={max(0.2, total_dur - 0.8):.2f}:d=0.8[bgm];"
                f"[va][bgm]amix=inputs=2:duration=first:dropout_transition=1[a]",
                "-map", "[v]", "-map", "[a]",
                "-t", f"{total_dur:.3f}",
                "-c:v", "libx264", "-preset", "medium", "-crf", "20",
                "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k",
                "-movflags", "+faststart", str(out_video),
            ]
        else:
            cmd = [
                ffmpeg, "-y",
                "-loop", "1", "-i", str(item.image_path),
                "-i", str(voice_path),
                "-vf", vf_chain,
                "-af", f"apad=whole_dur={total_dur:.3f}",
                "-map", "0:v:0", "-map", "1:a:0",
                "-t", f"{total_dur:.3f}",
                "-c:v", "libx264", "-preset", "medium", "-crf", "20",
                "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k",
                "-movflags", "+faststart", str(out_video),
            ]

        logger.info("Rendering %s (%.1fs)...", item.slug, total_dur)
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)

        script = ShortScript(
            topic=item.title,
            title=_clean_title(item.title),
            description=_clean_description(item.description),
            tags=_clean_tags(item.tags),
            category_id=item.category_id,
            scenes=[Scene(narration=item.narration, visual_query=item.slug)],
        )
        qa = inspect_short_before_upload(out_video, script)
        video_id: str | None = None

        if not skip_upload and qa.passed:
            video_id = upload_short_to_youtube(config, out_video, script, privacy_status="public")
            history.record(
                topic=item.slug,
                title=script.title,
                video_id=video_id,
                source=item.source_tag,
                privacy="public",
            )
            audit_file = config.data_dir / "run_log.jsonl"
            with audit_file.open("a", encoding="utf-8") as af:
                af.write(
                    json.dumps(
                        {
                            "timestamp": datetime.now().isoformat(),
                            "topic": item.slug,
                            "source": item.source_tag,
                            "topic_entity": item.slug,
                            "title": script.title,
                            "video_id": video_id,
                            "scenes_total": 1,
                            "scenes_exact_media": 1,
                            "qa_passed": qa.passed,
                            "duration_sec": round(qa.duration, 1),
                            "privacy": "public",
                        },
                        ensure_ascii=False,
                    )
                    + "\n"
                )
            out_video.unlink(missing_ok=True)
            logger.info("Uploaded & cleaned up %s -> https://youtube.com/shorts/%s", item.slug, video_id)
        elif not qa.passed:
            logger.error("QA failed for %s: %s", item.slug, qa.issues)
        else:
            logger.info("Saved locally (--skip-upload): %s", out_video)

        shutil.rmtree(work_dir, ignore_errors=True)


if __name__ == "__main__":
    import sys

    render_and_upload_all(skip_upload="--skip-upload" in sys.argv)
