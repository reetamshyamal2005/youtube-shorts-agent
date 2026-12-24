"""Edits a user-provided moving anime clip into a polished 9:16 Bengali YouTube Short & uploads it."""

from __future__ import annotations

import logging
import shutil
import subprocess
from pathlib import Path

from agent.config import AgentConfig, resolve_media_binary
from agent.history import TopicHistory
from agent.script_writer import Scene, ShortScript
from agent.video_composer import _escape_filter_path, _write_ass_subtitles
from agent.voice_generator import generate_scene_voiceovers
from agent.youtube_uploader import upload_short_to_youtube

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-7s | %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("custom-anime-short")


def build_and_upload_custom_short(clip_path: Path, privacy: str = "public") -> None:
    config = AgentConfig()
    config.ensure_dirs()
    history = TopicHistory(config.history_file)

    ffmpeg = resolve_media_binary("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("FFmpeg not found!")

    work_dir = config.tmp_dir / "custom_anime_doorway"
    if work_dir.exists():
        shutil.rmtree(work_dir, ignore_errors=True)
    work_dir.mkdir(parents=True, exist_ok=True)

    # Polished Bengali script matching the glowing doorway Makoto Shinkai anime clip
    script = ShortScript(
        topic="Doorway Effect anime custom short",
        title="ঘরে ঢুকেই কেন ভুলে যান? ডোরওয়ে এফেক্ট! #Shorts",
        description=(
            "অন্য ঘরে গিয়ে হঠাৎ ভুলে যান কেন এসেছিলেন? জানুন চমকে দেওয়া বৈজ্ঞানিক রহস্য! "
            "এরকম আরও ট্রেন্ডিং ও অ্যানিমে ফ্যাক্টের জন্য Subscribe করুন!\n\n"
            "#Shorts #BanglaFacts #AnimeShorts #Trending #Psychology #DoorwayEffect #BrainFacts #AmazingFacts"
        ),
        tags=[
            "doorway effect bangla",
            "anime shorts bangla",
            "why we forget things bangla",
            "brain facts in bengali",
            "psychology facts bangla",
            "interesting facts bengali",
            "shorts bangla",
            "trending shorts",
            "viral shorts bangla",
            "science facts bengali",
            "makoto shinkai style",
        ],
        category_id="28",
        scenes=[
            Scene(
                narration="আচ্ছা, আপনার কি এমন হয়, এইমাত্র ঘরে ঢুকেছেন আর ভুলে গেছেন কী আনতে এসেছিলেন?",
                visual_query="glowing doorway anime",
                caption_highlight="ভুলে যান কেন?",
            ),
            Scene(
                narration="এটা কোনো বয়সজনিত সমস্যা নয়! একে বিজ্ঞানে বলে, ডোরওয়ে এফেক্ট।",
                visual_query="brain glowing anime",
                caption_highlight="ডোরওয়ে এফেক্ট!",
            ),
            Scene(
                narration="আপনি যখনই এক ঘর থেকে অন্য ঘরে যান, আপনার মস্তিষ্ক আগের ঘরের স্মৃতি মুছে নতুন ঘরের জন্য প্রস্তুতি নেয়।",
                visual_query="memory orbs doorway",
                caption_highlight="স্মৃতি মুছে যায়",
            ),
            Scene(
                narration="গবেষণায় দেখা গেছে, ঘরের দরজা বা দেওয়ালগুলোই আসলে আমাদের মস্তিষ্কে নতুন ফাইল খোলার সিগন্যাল পাঠায়।",
                visual_query="brain signal science",
                caption_highlight="মস্তিষ্কের সিগন্যাল",
            ),
            Scene(
                narration="আপনার সাথেও কি এমনটা প্রায়ই ঘটে? কমেন্টে জানান আর এরকম মজার তথ্যের জন্য সাবস্ক্রাইব করুন!",
                visual_query="anime question reaction",
                caption_highlight="কমেন্টে জানান",
            ),
        ],
    )

    # 1. Generate energetic Bengali neural voiceover
    logger.info("Step 1/4: Generating Bengali neural voiceover (%s %s)...", config.voice_name, config.voice_rate)
    audios = generate_scene_voiceovers(config, script, work_dir / "audio")
    total_dur = sum(a.duration for a in audios)
    logger.info("Total narration duration: %.2fs", total_dur)

    # Concatenate all scene voiceovers into one clean narration track
    audio_concat = work_dir / "audio_concat.txt"
    audio_lines = []
    for sa in audios:
        padded = work_dir / f"padded_{sa.index:02d}.m4a"
        subprocess.run(
            [
                ffmpeg,
                "-y",
                "-i",
                str(sa.audio_path),
                "-af",
                f"apad=whole_dur={sa.duration:.3f}",
                "-t",
                f"{sa.duration:.3f}",
                "-c:a",
                "aac",
                "-b:a",
                "192k",
                "-ar",
                "44100",
                str(padded),
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
        audio_lines.append(f"file '{padded.resolve().as_posix()}'")

    audio_concat.write_text("\n".join(audio_lines) + "\n", encoding="utf-8")
    merged_audio = work_dir / "narration.m4a"
    subprocess.run(
        [ffmpeg, "-y", "-f", "concat", "-safe", "0", "-i", str(audio_concat), "-c", "copy", str(merged_audio)],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )

    # 2. Build a seamless ping-pong loop (forward + reverse) so the 5s anime clip flows endlessly with ZERO jump!
    logger.info("Step 2/4: Creating seamless ping-pong anime loop...")
    pingpong = work_dir / "pingpong.mp4"
    subprocess.run(
        [
            ffmpeg,
            "-y",
            "-i",
            str(clip_path),
            "-filter_complex",
            "[0:v]split=2[f][r];[r]reverse[rev];[f][rev]concat=n=2:v=1:a=0,fps=30,format=yuv420p[v]",
            "-map",
            "[v]",
            "-an",
            "-c:v",
            "libx264",
            "-preset",
            "fast",
            "-crf",
            "18",
            str(pingpong),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )

    # 3. Write bold RicksClips-style pop-in Bengali ASS subtitles
    logger.info("Step 3/4: Composing 1080x1920 blurred-BG anime Short with bold Bengali subtitles...")
    ass_path = _write_ass_subtitles(config, audios, work_dir / "subtitles.ass")
    ass_filter = f"ass='{_escape_filter_path(ass_path)}'"
    progress_bar = (
        f"drawbox=x=0:y=0:w=iw:h=14:color=white@0.22:t=fill,"
        f"drawbox=x=0:y=0:w='iw*min(t/{max(0.5, total_dur):.2f},1)':h=14:color=0x00E5FF@0.95:t=fill"
    )

    # Pro blurred 9:16 background + crisp sharpened centered hero anime clip + subtle top/bottom vignette
    filter_complex = (
        "[0:v]split=2[bg_src][fg_src];"
        "[bg_src]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,"
        "gblur=sigma=28,eq=brightness=-0.20:saturation=1.30[bg];"
        "[fg_src]scale=1080:-2:flags=lanczos,unsharp=5:5:0.75:5:5:0.0,"
        "eq=contrast=1.08:saturation=1.18[fg];"
        "[bg][fg]overlay=(W-w)/2:(H-h)/2-70,"
        "drawbox=x=0:y=ih-580:w=iw:h=580:color=black@0.32:t=fill,"
        f"{progress_bar},{ass_filter},fade=t=in:st=0:d=0.25,fade=t=out:st={max(0.1, total_dur - 0.35):.2f}:d=0.35[v]"
    )

    output_video = config.output_dir / "custom_anime_doorway_short.mp4"
    subprocess.run(
        [
            ffmpeg,
            "-y",
            "-stream_loop",
            "-1",
            "-i",
            str(pingpong),
            "-i",
            str(merged_audio),
            "-filter_complex",
            filter_complex,
            "-map",
            "[v]",
            "-map",
            "1:a:0",
            "-t",
            f"{total_dur:.3f}",
            "-c:v",
            "libx264",
            "-preset",
            "medium",
            "-crf",
            "20",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-movflags",
            "+faststart",
            str(output_video),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    logger.info("Final custom anime Short saved: %s (%.1fs)", output_video, total_dur)

    # 4. Upload to YouTube as PUBLIC
    logger.info("Step 4/4: Uploading to YouTube (privacy=%s)...", privacy)
    video_id = upload_short_to_youtube(
        config=config,
        video_path=output_video,
        script=script,
        privacy_status=privacy,
    )
    history.record(
        topic=script.topic,
        title=script.title,
        video_id=video_id,
        source="pixverse_custom_anime",
        privacy=privacy,
    )
    shutil.rmtree(work_dir, ignore_errors=True)
    logger.info("DONE! Watch URL: https://youtube.com/shorts/%s", video_id)


if __name__ == "__main__":
    build_and_upload_custom_short(Path("assets/clips/pixverse_doorway.mp4"), privacy="public")
