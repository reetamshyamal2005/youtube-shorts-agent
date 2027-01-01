"""100% FREE Viral Bengali Quiz / Brain-Teaser / Mini-Game YouTube Shorts Generator."""

from __future__ import annotations

import json
import logging
import random
import shutil
import subprocess
from pathlib import Path
from typing import Any

from google import genai
from google.genai import types

from agent.config import AgentConfig, resolve_media_binary
from agent.history import TopicHistory
from agent.qa_agent import inspect_short_before_upload
from agent.script_writer import Scene, ShortScript, _clean_description, _clean_tags, _clean_title
from agent.video_composer import _escape_ass_text, _escape_filter_path, _pick_bgm, _pick_font_name, _ass_timestamp
from agent.voice_generator import _synthesize_one, probe_duration
from agent.youtube_uploader import upload_short_to_youtube

import asyncio

logger = logging.getLogger(__name__)

QUIZ_THEMES = [
    "সাধারণ জ্ঞান (General Knowledge - India & World)",
    "ক্রিকেট ও স্পোর্টস চ্যালেঞ্জ (Cricket & Sports)",
    "সাইন্স ও স্পেস কুইজ (Science & Space)",
    "বাংলা বুদ্ধির ধাঁধা (Bengali Brain Riddle)",
    "গেমিং ও টেক কুইজ (Gaming & Tech)",
    "প্রকৃতি ও প্রাণী কুইজ (Nature & Animals)",
    "অ্যানিমে ফ্যান কুইজ (Anime Trivia)",
]


def _generate_quiz_json(config: AgentConfig) -> dict[str, Any]:
    client = genai.Client(api_key=config.gemini_api_key)
    theme = random.choice(QUIZ_THEMES)
    prompt = f"""
Create ONE super engaging, fun, viral **Bengali Quiz / Brain-Teaser Short** on the theme: "{theme}".
Rules:
- Natural conversational Bengali script (বাংলা লিপি).
- Question should be short, intriguing, and easy to read on a phone screen (max 14 words).
- Exactly 4 short options (A, B, C, D) in Bengali (each 1-4 words).
- Only ONE option is strictly correct and factually verified.
- `explanation`: 1 short exciting sentence explaining the answer (max 16 words).
- `title`: Catchy Bengali title ending with `#Shorts` (max 85 chars).
- `description`: Engaging Bengali description asking viewers to comment if they got it right.
- `tags`: 8-12 relevant tags (Bengali + English).

Return STRICT JSON ONLY:
{{
  "theme": "{theme}",
  "question": "...",
  "options": ["...", "...", "...", "..."],
  "correct_index": 0,
  "explanation": "...",
  "title": "...",
  "description": "...",
  "tags": ["...", "..."]
}}
""".strip()

    for model_name in (config.gemini_model, "gemini-3.5-flash-lite", "gemini-3.8-flash"):
        try:
            resp = client.models.generate_content(
                model=model_name,
                contents=prompt,
                config=types.GenerateContentConfig(response_mime_type="application/json", temperature=0.8),
            )
            from agent.script_writer import _parse_gemini_json

            data = _parse_gemini_json(resp.text)
            if data.get("question") and isinstance(data.get("options"), list) and len(data["options"]) == 4:
                return data
        except Exception as exc:
            logger.warning("Quiz gen busy on %s: %s", model_name, str(exc)[:80])
    raise RuntimeError("Could not generate Bengali quiz question from Gemini.")


def _make_tick_track(ffmpeg: str, out_path: Path, seconds: float = 3.0) -> None:
    """Synthesize a clean 3-second countdown beep track using FFmpeg (100% free)."""
    expr = r"0.28*sin(2*PI*880*t)*exp(-14*mod(t\,1))*lt(mod(t\,1)\,0.22)"
    subprocess.run(
        [
            ffmpeg,
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"aevalsrc={expr}:s=44100:d={seconds:.2f}",
            "-c:a",
            "aac",
            "-b:a",
            "128k",
            str(out_path),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )


def run_quiz_short(config: AgentConfig, history: TopicHistory, skip_upload: bool = False, privacy: str | None = None) -> str | None:
    """Generate, QA-check, and optionally upload a viral Bengali Quiz Short."""
    ffmpeg = resolve_media_binary("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("FFmpeg not found!")

    work_dir = config.tmp_dir / "quiz_run"
    if work_dir.exists():
        shutil.rmtree(work_dir, ignore_errors=True)
    work_dir.mkdir(parents=True, exist_ok=True)

    logger.info("Generating viral Bengali Quiz Short...")
    quiz = _generate_quiz_json(config)
    question = str(quiz["question"]).strip()
    options = [str(o).strip() for o in quiz["options"][:4]]
    correct_idx = max(0, min(3, int(quiz.get("correct_index", 0))))
    letters = ["A", "B", "C", "D"]
    correct_text = f"{letters[correct_idx]}. {options[correct_idx]}"
    explanation = str(quiz.get("explanation", "")).strip()

    voices = config.voice_names if config.voice_names else ["bn-IN-BashkarNeural", "bn-IN-TanishaaNeural"]
    male_voice = voices[0]
    female_voice = voices[1] if len(voices) > 1 else voices[0]

    q_narration = (
        f"চ্যালেঞ্জ টাইম! {question} "
        f"অপশন এ: {options[0]}। অপশন বি: {options[1]}। "
        f"অপশন সি: {options[2]}। অপশন ডি: {options[3]}। ভাবার সময় মাত্র তিন সেকেন্ড!"
    )
    a_narration = f"সঠিক উত্তর হলো, {correct_text}! {explanation} আপনার উত্তর ঠিক হলে কমেন্টে লিখুন আর সাবস্ক্রাইব করুন!"

    q_audio = work_dir / "q.mp3"
    a_audio = work_dir / "a.mp3"
    tick_audio = work_dir / "tick.m4a"
    asyncio.run(_synthesize_one(q_narration, male_voice, config.voice_rate, q_audio))
    asyncio.run(_synthesize_one(a_narration, female_voice, config.voice_rate, a_audio))
    _make_tick_track(ffmpeg, tick_audio, seconds=3.2)

    q_dur = probe_duration(q_audio) + 0.25
    t_dur = 3.2
    a_dur = probe_duration(a_audio) + 0.35
    total_dur = q_dur + t_dur + a_dur

    # Concatenate question audio + 3s countdown tick + answer reveal audio
    audio_parts = []
    for i, (src, dur) in enumerate(((q_audio, q_dur), (tick_audio, t_dur), (a_audio, a_dur))):
        padded = work_dir / f"part_{i}.m4a"
        subprocess.run(
            [
                ffmpeg, "-y", "-i", str(src),
                "-af", f"apad=whole_dur={dur:.3f}",
                "-t", f"{dur:.3f}",
                "-c:a", "aac", "-b:a", "192k", "-ar", "44100",
                str(padded),
            ],
            check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
        )
        audio_parts.append(f"file '{padded.resolve().as_posix()}'")

    concat_txt = work_dir / "a_concat.txt"
    concat_txt.write_text("\n".join(audio_parts) + "\n", encoding="utf-8")
    merged_audio = work_dir / "merged_audio.m4a"
    subprocess.run(
        [ffmpeg, "-y", "-f", "concat", "-safe", "0", "-i", str(concat_txt), "-c", "copy", str(merged_audio)],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
    )

    # Build stylish ASS quiz overlay (Question, A/B/C/D, 3-2-1 Countdown, Correct Answer Highlight!)
    font_name = _pick_font_name(config)
    ass_path = work_dir / "quiz.ass"
    t_reveal = q_dur + t_dur

    header = f"""[Script Info]
Title: Bengali Viral Quiz Short
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 0

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Badge,{font_name},52,&H0000EAFF,&H0000FFFF,&H00000000,&HAA000000,-1,0,0,0,100,100,0,0,1,6,3,8,60,60,150,1
Style: Question,{font_name},62,&H00FFFFFF,&H0000FFFF,&H00000000,&HCC000000,-1,0,0,0,100,100,0,0,1,6,4,8,70,70,320,1
Style: Option,{font_name},54,&H00FFFFFF,&H0000FFFF,&H00000000,&HBB000000,-1,0,0,0,100,100,0,0,1,5,3,5,80,80,60,1
Style: OptionWin,{font_name},58,&H0000FF7F,&H0000FF7F,&H00000000,&HCC003300,-1,0,0,0,100,100,0,0,1,6,4,5,80,80,60,1
Style: Timer,{font_name},140,&H0000E5FF,&H0000FFFF,&H00000000,&HAA000000,-1,0,0,0,100,100,0,0,1,8,5,2,60,60,260,1
Style: Answer,{font_name},60,&H0000FF7F,&H0000FFFF,&H00000000,&HCC002200,-1,0,0,0,100,100,0,0,1,6,4,2,70,70,300,1
Style: CTA,{font_name},44,&H00FFFFFF,&H0000FFFF,&H000000CC,&HCC0000AA,-1,0,0,0,100,100,1,0,3,4,0,2,80,80,145,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines = [
        f"Dialogue: 2,{_ass_timestamp(0)},{_ass_timestamp(total_dur)},Badge,,0,0,0,,{{\\fad(120,100)}}🧠 বাংলা কুইজ চ্যালেঞ্জ!",
        f"Dialogue: 1,{_ass_timestamp(0)},{_ass_timestamp(total_dur)},Question,,0,0,0,,{{\\fad(120,100)}}{_escape_ass_text(question)}",
    ]
    # Position the 4 options cleanly down the middle
    y_positions = [760, 910, 1060, 1210]
    for i, opt in enumerate(options):
        y = y_positions[i]
        txt = _escape_ass_text(f"{letters[i]}.  {opt}")
        # Before reveal
        lines.append(
            f"Dialogue: 1,{_ass_timestamp(0)},{_ass_timestamp(t_reveal)},Option,,0,0,0,,{{\\pos(540,{y})}}{txt}"
        )
        # After reveal (highlight winner in bright green!)
        st = "OptionWin" if i == correct_idx else "Option"
        prefix = "✅ " if i == correct_idx else ""
        lines.append(
            f"Dialogue: 1,{_ass_timestamp(t_reveal)},{_ass_timestamp(total_dur)},{st},,0,0,0,,{{\\pos(540,{y})}}{prefix}{txt}"
        )

    # 3 - 2 - 1 animated countdown numbers
    for n, offset in (("3", 0.0), ("2", 1.0), ("1", 2.0)):
        c_start = q_dur + offset
        c_end = min(t_reveal, c_start + 0.98)
        lines.append(
            f"Dialogue: 3,{_ass_timestamp(c_start)},{_ass_timestamp(c_end)},Timer,,0,0,0,,"
            f"{{\\fscx140\\fscy140\\t(0,220,\\fscx100\\fscy100)}}{n}"
        )

    lines.append(
        f"Dialogue: 2,{_ass_timestamp(t_reveal)},{_ass_timestamp(total_dur)},Answer,,0,0,0,,"
        f"{{\\fad(150,150)}}উত্তর: {_escape_ass_text(correct_text)}"
    )
    lines.append(
        f"Dialogue: 2,{_ass_timestamp(max(0, total_dur - 3.8))},{_ass_timestamp(total_dur)},CTA,,0,0,0,,SUBSCRIBE 🔔"
    )
    ass_path.write_text(header + "\n".join(lines) + "\n", encoding="utf-8-sig")

    # Pick one of our free animated 1080x1920 background MP4 loops
    anim_clips = sorted(p for p in config.animations_dir.glob("*.mp4"))
    if not anim_clips:
        raise RuntimeError("No animated backgrounds found in assets/animations/!")
    bg_clip = random.choice(anim_clips)
    bgm = _pick_bgm(config.music_dir)
    ass_filter = f"ass='{_escape_filter_path(ass_path)}'"
    progress_bar = (
        f"drawbox=x=0:y=0:w=iw:h=14:color=white@0.22:t=fill,"
        f"drawbox=x=0:y=0:w='iw*min(t/{max(0.5, total_dur):.2f},1)':h=14:color=0x00E5FF@0.95:t=fill"
    )
    vf_chain = f"drawbox=x=0:y=0:w=iw:h=ih:color=black@0.28:t=fill,{progress_bar},{ass_filter}"

    output_video = config.output_dir / "quiz_short.mp4"
    if bgm and config.bgm_volume > 0:
        cmd = [
            ffmpeg, "-y",
            "-stream_loop", "-1", "-i", str(bg_clip),
            "-i", str(merged_audio),
            "-stream_loop", "-1", "-i", str(bgm),
            "-filter_complex",
            f"[0:v]{vf_chain}[v];"
            f"[2:a]volume={config.bgm_volume:.3f},afade=t=out:st={max(0, total_dur - 1.5):.2f}:d=1.5[bgm];"
            f"[1:a][bgm]amix=inputs=2:duration=first:dropout_transition=2[a]",
            "-map", "[v]", "-map", "[a]",
            "-t", f"{total_dur:.3f}",
            "-c:v", "libx264", "-preset", "medium", "-crf", "21",
            "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k",
            "-movflags", "+faststart", str(output_video),
        ]
    else:
        cmd = [
            ffmpeg, "-y",
            "-stream_loop", "-1", "-i", str(bg_clip),
            "-i", str(merged_audio),
            "-vf", vf_chain,
            "-map", "0:v:0", "-map", "1:a:0",
            "-t", f"{total_dur:.3f}",
            "-c:v", "libx264", "-preset", "medium", "-crf", "21",
            "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k",
            "-movflags", "+faststart", str(output_video),
        ]

    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)

    script = ShortScript(
        topic=question,
        title=_clean_title(str(quiz.get("title", question))),
        description=_clean_description(str(quiz.get("description", ""))),
        tags=_clean_tags(list(quiz.get("tags", []))),
        category_id="24",
        scenes=[Scene(narration=q_narration, visual_query="quiz"), Scene(narration=a_narration, visual_query="quiz")],
    )

    qa = inspect_short_before_upload(output_video, script)
    video_id: str | None = None
    eff_privacy = privacy or config.upload_privacy

    if skip_upload:
        logger.info("Quiz video saved locally (--skip-upload): %s", output_video)
    elif not qa.passed:
        logger.error("Quiz upload blocked by QA Agent: %s", "; ".join(qa.issues))
    else:
        video_id = upload_short_to_youtube(config, output_video, script, privacy_status=eff_privacy)
        history.record(topic=question, title=script.title, video_id=video_id, source="bangla_quiz", privacy=eff_privacy)
        output_video.unlink(missing_ok=True)
        logger.info("Deleted local quiz video after upload: %s", output_video.name)

    shutil.rmtree(work_dir, ignore_errors=True)
    if video_id:
        logger.info("Quiz Watch URL: https://youtube.com/shorts/%s", video_id)
    return video_id
