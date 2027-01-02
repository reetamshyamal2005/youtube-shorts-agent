"""Main entry point for the 100% Free Automated Bengali YouTube Shorts Super Agent."""

from __future__ import annotations

import argparse
import json
import logging
import shutil
from datetime import datetime
from pathlib import Path

from agent.config import AgentConfig
from agent.history import TopicHistory
from agent.media_fetcher import fetch_scene_media
from agent.notifier import send_alert, send_email_alert
from agent.qa_agent import inspect_short_before_upload
from agent.script_writer import fact_check_script, generate_short_script
from agent.self_healer import retry_step
from agent.trend_analyzer import TrendCandidate, select_trending_topic
from agent.video_composer import compose_short_video
from agent.voice_generator import export_srt_from_audios, generate_scene_voiceovers
from agent.thumbnail_maker import make_short_thumbnail
from agent.youtube_uploader import post_first_comment, upload_short_to_youtube, upload_srt_caption, upload_thumbnail

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-7s | %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("youtube-agent")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Automated 100% Free Bengali YouTube Shorts Super Agent"
    )
    parser.add_argument(
        "--topic",
        type=str,
        default="",
        help="Optional manual topic override (skips live trend search).",
    )
    parser.add_argument(
        "--skip-upload",
        action="store_true",
        help="Generate the full Short MP4 + metadata locally without uploading to YouTube.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Only analyze trends and generate script/metadata JSON (no video or upload).",
    )
    parser.add_argument(
        "--privacy",
        choices=["public", "unlisted", "private"],
        default=None,
        help="Override upload privacy status (defaults to UPLOAD_PRIVACY in .env).",
    )
    parser.add_argument(
        "--quiz",
        action="store_true",
        help="Generate & upload a viral Bengali Quiz / Mini-Game countdown Short instead of news.",
    )
    parser.add_argument(
        "--short-mode",
        action="store_true",
        help="Target 22-28s punchy fast Short (3-4 scenes) instead of default ~50s (6 scenes).",
    )
    parser.add_argument(
        "--lang",
        choices=["bn", "en"],
        default="bn",
        help="Channel language/profile: 'bn' (Bangla Trendz) or 'en' (Global Trends).",
    )
    parser.add_argument(
        "--publish-at",
        type=str,
        default="",
        help="Optional RFC3339 UTC timestamp (e.g. 2027-01-01T03:00:00Z) for native YouTube scheduled publish.",
    )
    parser.add_argument(
        "--breaking",
        action="store_true",
        help="Tag upload as extra Breaking News (separate from daily 2 fixed posts + Breaking email alert).",
    )
    parser.add_argument(
        "--keep-tmp",
        action="store_true",
        help="Keep intermediate scene clips and audio files inside tmp/.",
    )
    return parser.parse_args()


def run_agent(args: argparse.Namespace) -> None:
    config = AgentConfig()
    if getattr(args, "lang", "bn") == "en":
        config.default_language = "en"
        config.channel_name = "Global Trends"
        config.history_file = config.data_dir / "history_en.json"
        config.token_file = config.root_dir / "token_en.json"
        config.token_env_var = "YOUTUBE_TOKEN_JSON_EN"
        config.voice_name = "en-US-AndrewNeural"
        config.voice_names = ["en-US-AndrewNeural", "en-US-AvaNeural"]
    config.ensure_dirs()
    # Note: runtime pip auto-update is disabled for stability (requirements.txt is pinned).
    # Safe 10x self-tuning: evolve bounded editing & pacing params from real YouTube metrics!
    from agent.auto_tuner import load_and_tune_strategy

    tuned = load_and_tune_strategy(config.data_dir, lang=config.default_language)
    if tuned.get("preferred_voice_rate"):
        config.voice_rate = str(tuned["preferred_voice_rate"])
    if isinstance(tuned.get("preferred_bgm_volume"), (int, float)):
        config.bgm_volume = float(tuned["preferred_bgm_volume"])
    if isinstance(tuned.get("preferred_sfx_volume"), (int, float)):
        config.sfx_volume = float(tuned["preferred_sfx_volume"])

    history = TopicHistory(config.history_file)

    if args.quiz:
        from agent.quiz_generator import run_quiz_short

        run_quiz_short(config, history, skip_upload=args.skip_upload, privacy=args.privacy)
        return

    run_id = datetime.now().strftime("%Y%m%d_%H%M%S")
    work_dir = config.tmp_dir / run_id
    work_dir.mkdir(parents=True, exist_ok=True)

    # 1. Trend Analysis (Priority: --topic -> next_topic.json -> nightly daily_queue.json -> live search!)
    next_topic_file = config.data_dir / "next_topic.json"
    daily_queue_file = config.data_dir / ("daily_queue_en.json" if config.default_language == "en" else "daily_queue.json")
    scheduled_topic = ""
    scheduled_source = "scheduled_special"
    scheduled_context = "User-scheduled top viral topic for today"

    if not args.topic.strip() and next_topic_file.exists():
        try:
            nt = json.loads(next_topic_file.read_text(encoding="utf-8"))
            if nt.get("date") == datetime.now().strftime("%Y-%m-%d") and nt.get("topic"):
                scheduled_topic = str(nt["topic"]).strip()
                scheduled_source = str(nt.get("source") or "scheduled_special").strip()
                # Clear it immediately so it only posts ONCE (never repeats!)
                next_topic_file.unlink(missing_ok=True)
        except Exception:
            pass

    # Self-healing queue check: if tonight's 12AM IST planner was skipped by GitHub cron,
    # run it automatically right now so today still gets TOP-2 pre-researched stories + email!
    if not args.topic.strip() and not scheduled_topic and not args.skip_upload:
        from datetime import timedelta, timezone

        _today_ist = datetime.now(timezone(timedelta(hours=5, minutes=30))).strftime("%Y-%m-%d")
        _needs_plan = True
        if daily_queue_file.exists():
            try:
                _dq_check = json.loads(daily_queue_file.read_text(encoding="utf-8"))
                if _dq_check.get("date") == _today_ist and (_dq_check.get("morning") or _dq_check.get("evening")):
                    _needs_plan = False
            except Exception:
                _needs_plan = True
        if _needs_plan:
            try:
                logger.info("daily_queue.json missing/stale for %s — auto-running nightly planner (self-heal)...", _today_ist)
                from agent.daily_planner import run_nightly_plan

                run_nightly_plan(lang=config.default_language)
            except Exception as exc:
                logger.warning("Auto-planner self-heal skipped: %s", str(exc)[:120])

    used_queue_slot: str | None = None
    if not args.topic.strip() and not scheduled_topic and daily_queue_file.exists():
        try:
            from datetime import timedelta, timezone

            dq = json.loads(daily_queue_file.read_text(encoding="utf-8"))
            now_ist = datetime.now(timezone(timedelta(hours=5, minutes=30)))
            slot = "morning" if now_ist.hour < 15 else "evening"
            slot_data = dq.get(slot) or {}
            # Fall back to the other unposted slot if the current one was already posted
            if slot_data.get("posted"):
                other = "evening" if slot == "morning" else "morning"
                if dq.get(other) and not dq[other].get("posted"):
                    slot = other
                    slot_data = dq[other]
            if dq.get("date") == now_ist.strftime("%Y-%m-%d") and slot_data.get("topic") and not slot_data.get("posted"):
                # Freshness guard: if the nightly queue pick is >12h old (e.g. evening post),
                # skip it and pull LIVE freshest <=24h news right now instead!
                queue_age_h = 0.0
                rs_ts = str(slot_data.get("researched_at_ist") or "").strip()
                if rs_ts:
                    try:
                        rs_dt = datetime.fromisoformat(rs_ts.replace("Z", "+00:00"))
                        if rs_dt.tzinfo is None:
                            rs_dt = rs_dt.replace(tzinfo=timezone(timedelta(hours=5, minutes=30)))
                        queue_age_h = (now_ist - rs_dt).total_seconds() / 3600.0
                    except Exception:
                        queue_age_h = 0.0
                if queue_age_h > 12.0:
                    logger.info(
                        "Queued %s pick is %.1fh old (>12h) — scanning LIVE freshest <24h news right now!",
                        slot,
                        queue_age_h,
                    )
                else:
                    scheduled_topic = str(slot_data["topic"]).strip()
                    scheduled_source = str(slot_data.get("source") or "daily_queue").strip()
                    research_facts = str(slot_data.get("research_facts") or "").strip()
                    extra_kws = slot_data.get("visual_keywords") or []
                    ctx_parts = [f"Nightly TOP-2 {slot} pick: {slot_data.get('reason', '')}"]
                    if research_facts:
                        ctx_parts.append(f"Pre-researched verified facts:\n{research_facts}")
                    if extra_kws:
                        ctx_parts.append(f"Suggested photo keywords: {', '.join(str(k) for k in extra_kws[:4])}")
                    scheduled_context = "\n".join(ctx_parts)
                    used_queue_slot = slot
        except Exception:
            pass

    if args.topic.strip():
        trend = TrendCandidate(
            title=args.topic.strip(),
            source="manual_override",
            region=config.trend_regions[0] if config.trend_regions else "IN",
            context="Manually requested topic",
        )
        logger.info("Using manual topic: %s", trend.title)
    elif scheduled_topic:
        trend = TrendCandidate(
            title=scheduled_topic,
            source=scheduled_source,
            region="IN",
            context=scheduled_context,
        )
        logger.info("Using planned TOP-2 topic (%s): %s", scheduled_source, trend.title)
    else:
        logger.info("Step 1/5: Analyzing live YouTube & Google trends...")
        trend = select_trending_topic(config, history)

    # 2. Bengali Script & SEO Metadata Generation
    logger.info("Step 2/5: Writing Bengali Shorts script & SEO metadata with Gemini...")
    script = generate_short_script(config, trend, short_mode=args.short_mode)

    # 2.5 Fact-check script against source context (auto-regenerate once if flagged!)
    fc_ok, fc_reason = fact_check_script(config, script, f"{trend.title}\n{trend.context}")
    if not fc_ok and not args.dry_run and not args.skip_upload:
        logger.warning("Fact-Checker flagged attempt 1 (%s) — regenerating stricter factual script...", fc_reason)
        strict_trend = TrendCandidate(
            title=trend.title,
            source=trend.source,
            region=trend.region,
            context=f"{trend.context}\n\nSTRICT FACT-CHECK FEEDBACK: Fix this issue and stick 100% strictly to facts in the source above: {fc_reason}",
            traffic=trend.traffic,
            article_url=trend.article_url,
        )
        script = generate_short_script(config, strict_trend, short_mode=args.short_mode)
        fc_ok, fc_reason = fact_check_script(config, script, f"{trend.title}\n{trend.context}")
    if not fc_ok and not args.dry_run and not args.skip_upload:
        msg = f"⚠️ {config.channel_name} upload stopped by Fact-Checker: {fc_reason}\nTopic: {trend.title}"
        logger.error("%s", msg)
        send_alert(msg)
        send_email_alert(f"[{config.channel_name}] Fact-Check Stopped Upload", msg)
        if getattr(args, "breaking", False):
            raise SystemExit(2)
        return

    metadata_path = config.output_dir / f"short_{run_id}_meta.json"
    metadata_path.write_text(
        json.dumps(
            {
                "topic": script.topic,
                "source": trend.source,
                "region": trend.region,
                "title": script.title,
                "description": script.description,
                "tags": script.tags,
                "category_id": script.category_id,
                "hook_headline": script.hook_headline,
                "pinned_comment_text": script.pinned_comment_text,
                "hook_variants": script.hook_variants,
                "scenes": [s.__dict__ for s in script.scenes],
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    logger.info("Saved script metadata: %s", metadata_path)

    if args.dry_run:
        logger.info("Dry-run complete! Title: %s", script.title)
        return

    # 3. Free Bengali Neural Voiceover (Multi-person Male + Female, self-healing retry)
    voice_label = ", ".join(config.voice_names) if config.voice_names else config.voice_name
    logger.info("Step 3/5: Generating free multi-person Bengali voiceover (%s)...", voice_label)
    audios = retry_step(
        "voiceover",
        lambda: generate_scene_voiceovers(config, script, work_dir / "audio"),
        config.data_dir,
        attempts=3,
        base_delay=2.5,
    )

    # 4. Free Vertical Stock Visuals (self-healing retry)
    logger.info("Step 4/5: Fetching copyright-safe matching visuals...")
    medias = retry_step(
        "media_fetch",
        lambda: fetch_scene_media(config, script, work_dir / "media"),
        config.data_dir,
        attempts=2,
        base_delay=2.0,
    )

    # Image credits auto-append disabled per user preference (note: verify CC-BY attribution if needed).

    # 5. Compose 9:16 YouTube Short + export clean .srt from WordBoundary timings
    output_video = config.output_dir / f"short_{run_id}.mp4"
    output_srt = config.output_dir / f"short_{run_id}.srt"
    logger.info("Step 5/5: Rendering 1080x1920 YouTube Short with Bengali subtitles...")
    compose_short_video(
        config,
        medias,
        audios,
        work_dir / "render",
        output_video,
        hook_headline=script.hook_headline,
    )
    export_srt_from_audios(audios, output_srt, xfade_overlap=0.28 if config.enable_xfade else 0.0)

    # 5.2 Export zero-cost Cross-Platform Repurpose Pack (.crosspost.txt for Instagram & Facebook Reels)
    crosspost_path = config.output_dir / f"short_{run_id}.crosspost.txt"
    try:
        from agent.repurpose import export_crosspost_pack

        export_crosspost_pack(script, crosspost_path, lang=config.default_language)
    except Exception as exc:
        logger.debug("Crosspost pack skipped: %s", str(exc)[:80])

    # 5.5 QA Quality-Check Sub-Agent (blocks broken/silent videos from going public)
    qa_report = inspect_short_before_upload(output_video, script)

    # 6. Upload to YouTube (optional) — with final duplicate entity & 24h cooldown check!
    video_id: str | None = None
    effective_privacy = args.privacy or config.upload_privacy
    from agent.brain import can_upload_today

    allowed_24h, count_24h = can_upload_today(config.history_file)
    dup_blocked = (
        not args.topic.strip()
        and (
            history.is_covered(trend.title, topic_entity=script.topic_entity, title=script.title, days=14)
            or history.is_entity_on_cooldown(script.topic_entity, cooldown_hours=72)
        )
    )
    if args.skip_upload:
        logger.info("Upload skipped (--skip-upload). Video saved at: %s", output_video)
    elif not qa_report.passed:
        logger.error("Upload aborted by QA Agent: %s", "; ".join(qa_report.issues))
        if getattr(args, "breaking", False):
            raise SystemExit(2)
    elif not allowed_24h:
        logger.warning("Safety Lock: 24h upload cap reached (%d uploads). Skipping upload to protect channel!", count_24h)
        if getattr(args, "breaking", False):
            raise SystemExit(2)
    elif dup_blocked:
        logger.warning("Duplicate Gate: '%s' (%s) already covered or on 72h cooldown. Skipping upload!", trend.title[:60], script.topic_entity)
        if getattr(args, "breaking", False):
            raise SystemExit(2)
    else:
        video_id = retry_step(
            "youtube_upload",
            lambda: upload_short_to_youtube(
                config=config,
                video_path=output_video,
                script=script,
                privacy_status=effective_privacy,
                publish_at=(getattr(args, "publish_at", "") or None),
            ),
            config.data_dir,
            attempts=2,
            base_delay=4.0,
        )
        # Auto-generate & upload a crisp 1080x1920 high-CTR Shorts cover/thumbnail (100% free Pillow)
        # ALWAYS prefer a REAL verified photo (NEVER a generic AI cartoon!) over cartoon art.
        # If 2+ distinct real photos exist, pick the 2nd real photo so thumbnail feels fresh vs Scene 0.
        thumb_path = config.output_dir / f"short_{run_id}_thumb.jpg"
        try:
            img_paths = [m.path for m in medias if m.kind == "image" and m.path.exists()]
            real_imgs = [p for p in img_paths if "cartoon" not in p.name.lower()]
            # Deduplicate preserving order
            uniq_real: list[Path] = []
            for rp in real_imgs:
                if rp not in uniq_real:
                    uniq_real.append(rp)
            if len(uniq_real) >= 2:
                thumb_media = uniq_real[1]
            elif uniq_real:
                thumb_media = uniq_real[0]
            else:
                thumb_media = img_paths[0] if img_paths else None
            make_short_thumbnail(
                thumb_path,
                thumb_media,
                config.channel_name,
                script.hook_headline or script.title,
                fallback_entity=script.topic_entity,
                lang=config.default_language,
                is_breaking=bool(getattr(args, "breaking", False)),
            )
            upload_thumbnail(config, video_id, thumb_path)
            thumb_path.unlink(missing_ok=True)
        except Exception as exc:
            logger.debug("Shorts thumbnail skipped safely: %s", str(exc)[:80])
            thumb_path.unlink(missing_ok=True)

        # Optional auto first comment & .srt captions (auto-activates when youtube.force-ssl scope exists!)
        post_first_comment(config, video_id, script.pinned_comment_text)
        upload_srt_caption(config, video_id, output_srt, language=config.default_language)
        is_breaking = bool(getattr(args, "breaking", False))
        history.record(
            topic=trend.title,
            title=script.title,
            video_id=video_id,
            source="breaking_extra" if is_breaking else trend.source,
            privacy=effective_privacy,
            topic_entity=script.topic_entity,
        )
        # Mark daily_queue slot as posted ONLY after real upload succeeds;
        # once BOTH daily slots are posted, wipe daily_queue.json so tonight's 12AM IST planner starts fresh!
        if used_queue_slot and daily_queue_file.exists():
            try:
                dq = json.loads(daily_queue_file.read_text(encoding="utf-8"))
                if used_queue_slot in dq and isinstance(dq[used_queue_slot], dict):
                    dq[used_queue_slot]["posted"] = True
                morning_done = bool((dq.get("morning") or {}).get("posted"))
                evening_done = bool((dq.get("evening") or {}).get("posted"))
                if morning_done and evening_done:
                    daily_queue_file.unlink(missing_ok=True)
                    logger.info("Both daily posts completed! Cleared daily_queue.json for tonight's fresh 12AM IST research cycle.")
                else:
                    from agent.history import atomic_write_json

                    atomic_write_json(daily_queue_file, dq)
                    logger.info("Marked daily_queue slot '%s' as posted.", used_queue_slot)
            except Exception as exc:
                logger.warning("Could not update daily_queue.json: %s", exc)
        # Auto-cleanup uploaded video, .srt & metadata to save disk space
        for fpath in (output_video, output_srt, metadata_path):
            if fpath.exists():
                try:
                    fpath.unlink()
                    logger.info("Deleted local file after upload: %s", fpath.name)
                except Exception as exc:
                    logger.warning("Could not delete %s: %s", fpath.name, exc)

    # Cleanup temporary files
    if not args.keep_tmp and work_dir.exists():
        shutil.rmtree(work_dir, ignore_errors=True)

    # Self-audit log: record exact photo match stats & upload outcome for continuous improvement
    try:
        real_media_count = sum(
            1 for m in medias if ("hero" in m.path.name or "wiki" in m.path.name or "cartoon" in m.path.name)
        )
        audit_entry = {
            "timestamp": datetime.now().isoformat(),
            "topic": trend.title,
            "source": "breaking_extra" if getattr(args, "breaking", False) else trend.source,
            "topic_entity": script.topic_entity,
            "title": script.title,
            "video_id": video_id,
            "scenes_total": len(medias),
            "scenes_exact_media": real_media_count,
            "qa_passed": qa_report.passed,
            "duration_sec": round(qa_report.duration, 1),
            "privacy": effective_privacy,
        }
        audit_file = config.data_dir / "run_log.jsonl"
        with audit_file.open("a", encoding="utf-8") as af:
            af.write(json.dumps(audit_entry, ensure_ascii=False) + "\n")
    except Exception as exc:
        logger.debug("Could not write audit log: %s", exc)

    logger.info("Done! Title: %s", script.title)
    if video_id:
        watch_url = f"https://youtube.com/shorts/{video_id}"
        logger.info("Watch URL: %s", watch_url)
        is_breaking = bool(getattr(args, "breaking", False))
        if is_breaking:
            summary_msg = (
                f"🚨 BREAKING NEWS POSTED — {config.channel_name}!\n"
                f"Type: Extra Breaking News (separate from daily 2 fixed posts)\n"
                f"Title: {script.title}\n"
                f"URL: {watch_url}\n"
                f"Duration: {qa_report.duration:.1f}s | Exact media: {real_media_count}/{len(medias)}\n"
                f"Pin comment idea: {script.pinned_comment_text or 'N/A'}"
            )
            email_subject = f"🚨 BREAKING NEWS [{config.channel_name}]: {script.title[:60]}"
        else:
            summary_msg = (
                f"✅ {config.channel_name} Uploaded!\n"
                f"Title: {script.title}\n"
                f"URL: {watch_url}\n"
                f"Duration: {qa_report.duration:.1f}s | Exact media: {real_media_count}/{len(medias)}\n"
                f"Pin comment idea: {script.pinned_comment_text or 'N/A'}"
            )
            email_subject = f"[{config.channel_name}] Posted: {script.title[:65]}"
        send_alert(summary_msg)
        send_email_alert(email_subject, summary_msg)


if __name__ == "__main__":
    _args = parse_args()
    _ch = "Global Trends" if getattr(_args, "lang", "bn") == "en" else "Bangla Trendz"
    try:
        run_agent(_args)
    except Exception as exc:
        err_msg = f"❌ {_ch} Error: {type(exc).__name__}: {str(exc)[:400]}"
        send_alert(err_msg)
        send_email_alert(f"[{_ch}] Agent Error Alert", err_msg)
        raise
