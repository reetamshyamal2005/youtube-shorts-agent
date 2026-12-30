"""100% FREE Sunday Weekly Growth Report Emailer for BOTH YouTube channels.

Fetches live YouTube Data API v3 statistics for Bangla Trendz + Global Trends,
calculates week-over-week growth (saved in data/weekly_snapshot.json), shows exact
progress remaining to 500 & 1,000 subscribers (YPP), lists Top 5 viral videos with
like %, and emails the full report via free Gmail SMTP.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from googleapiclient.discovery import build

from agent.config import AgentConfig
from agent.notifier import send_alert, send_email_alert
from agent.youtube_uploader import _load_credentials

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-7s | %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("weekly-report")

IST = timezone(timedelta(hours=5, minutes=30))


def _pct(val: int, goal: int) -> float:
    return min(100.0, (val / goal * 100.0)) if goal > 0 else 0.0


def _bar(val: int, goal: int, width: int = 10) -> str:
    filled = int(round(_pct(val, goal) / 100.0 * width))
    return "█" * filled + "░" * (width - filled)


def _fetch_channel_report(label: str, token_file: str, token_env: str, prev: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    cfg = AgentConfig()
    cfg.token_file = cfg.root_dir / token_file
    cfg.token_env_var = token_env

    try:
        creds = _load_credentials(cfg, allow_interactive=False)
        yt = build("youtube", "v3", credentials=creds)
        ch_items = yt.channels().list(part="snippet,statistics,contentDetails", mine=True).execute().get("items", [])
        if not ch_items:
            return f"=== {label} ===\nNo channel found.\n", prev

        ch = ch_items[0]
        stats = ch.get("statistics", {})
        subs = int(stats.get("subscriberCount", 0) or 0)
        views = int(stats.get("viewCount", 0) or 0)
        vcount = int(stats.get("videoCount", 0) or 0)
        handle = ch.get("snippet", {}).get("customUrl", "")

        # Delta vs previous snapshot
        d_subs = subs - int(prev.get("subs", subs))
        d_views = views - int(prev.get("views", views))
        d_vids = vcount - int(prev.get("videos", vcount))

        # Fetch last 25 uploads to rank TOP 5 viral videos accurately
        up_pl = ch.get("contentDetails", {}).get("relatedPlaylists", {}).get("uploads", "")
        top_lines: list[str] = []
        total_recent_likes = 0
        total_recent_comments = 0
        if up_pl:
            vids = [
                it["contentDetails"]["videoId"]
                for it in yt.playlistItems().list(part="contentDetails", playlistId=up_pl, maxResults=25).execute().get("items", [])
            ]
            if vids:
                items = yt.videos().list(part="snippet,statistics", id=",".join(vids)).execute().get("items", [])
                ranked = []
                for it in items:
                    vs = it.get("statistics", {})
                    v = int(vs.get("viewCount", 0) or 0)
                    l = int(vs.get("likeCount", 0) or 0)
                    cm = int(vs.get("commentCount", 0) or 0)
                    total_recent_likes += l
                    total_recent_comments += cm
                    lr = (l / v * 100.0) if v > 0 else 0.0
                    title = str(it.get("snippet", {}).get("title", "")).strip()[:58]
                    pub = str(it.get("snippet", {}).get("publishedAt", ""))[:10]
                    ranked.append((v, l, lr, cm, pub, it["id"], title))
                ranked.sort(key=lambda x: x[0], reverse=True)
                for rank_i, (v, l, lr, cm, pub, vid, title) in enumerate(ranked[:5], start=1):
                    top_lines.append(
                        f"  {rank_i}. {title}\n"
                        f"     Views: {v:,} | Likes: {l} ({lr:.1f}%) | Comments: {cm} | {pub}\n"
                        f"     Link: https://youtube.com/shorts/{vid}"
                    )

        rem_500 = max(0, 500 - subs)
        rem_1000 = max(0, 1000 - subs)
        lines = [
            f"━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━",
            f"📺 {label} ({handle})",
            f"━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━",
            f"• Subscribers: {subs:,} ({d_subs:+d} since last report)",
            f"• Total Views: {views:,} ({d_views:+d} since last report)",
            f"• Total Videos: {vcount} ({d_vids:+d} since last report)",
            f"• Recent Likes / Comments (last 25 vids): {total_recent_likes} likes | {total_recent_comments} comments",
            "",
            f"🎯 Monetization (YPP) Progress:",
            f"  • Early YPP (500 subs):  [{_bar(subs, 500)}] {_pct(subs, 500):.1f}% ({rem_500:,} subs left)",
            f"  • Full YPP (1,000 subs): [{_bar(subs, 1000)}] {_pct(subs, 1000):.1f}% ({rem_1000:,} subs left)",
            "",
            f"🔥 TOP 5 Viral Videos:",
            *(top_lines if top_lines else ["  (No videos yet)"]),
            "",
        ]
        new_snap = {"subs": subs, "views": views, "videos": vcount, "updated_ist": datetime.now(IST).isoformat()}
        return "\n".join(lines), new_snap
    except Exception as exc:
        logger.warning("Could not fetch report for %s: %s", label, str(exc)[:120])
        return f"=== {label} ===\nReport skipped: {type(exc).__name__}: {str(exc)[:120]}\n", prev


def run_weekly_report(send_email: bool = True) -> str:
    cfg = AgentConfig()
    cfg.ensure_dirs()
    snap_path = cfg.data_dir / "weekly_snapshot.json"
    prev_all: dict[str, Any] = {}
    if snap_path.exists():
        try:
            prev_all = json.loads(snap_path.read_text(encoding="utf-8"))
        except Exception:
            prev_all = {}

    now_ist = datetime.now(IST)
    bn_text, bn_snap = _fetch_channel_report("Bangla Trendz", "token.json", "YOUTUBE_TOKEN_JSON", prev_all.get("bn", {}))
    en_text, en_snap = _fetch_channel_report("Global Trends", "token_en.json", "YOUTUBE_TOKEN_JSON_EN", prev_all.get("en", {}))

    new_all = {"bn": bn_snap, "en": en_snap, "last_report_ist": now_ist.isoformat()}
    snap_path.write_text(json.dumps(new_all, ensure_ascii=False, indent=2), encoding="utf-8")

    # Quick summary comparison
    bn_s, en_s = int(bn_snap.get("subs", 0)), int(en_snap.get("subs", 0))
    bn_v, en_v = int(bn_snap.get("views", 0)), int(en_snap.get("views", 0))
    leader = "Global Trends" if en_s >= bn_s else "Bangla Trendz"

    report = (
        f"📊 SUNDAY WEEKLY GROWTH REPORT ({now_ist.strftime('%d %b %Y, %I:%M %p IST')})\n"
        f"Combined: {bn_s + en_s:,} Subscribers | {bn_v + en_v:,} Channel Views\n"
        f"Current Growth Leader: {leader}\n\n"
        f"{bn_text}\n"
        f"{en_text}\n"
        f"Reminder: Full YPP monetization needs 1,000 subscribers + (4,000 Watch Hours OR 10M Shorts views).\n"
        f"Keep posting consistently — avoid deleting videos so YouTube Shorts feed trust stays strong!\n"
        f"— Your 100% Free Dual-Channel YouTube Super Agent"
    )

    if send_email:
        subject = f"[Weekly Report] Bangla Trendz ({bn_s} subs) & Global Trends ({en_s} subs) — {now_ist.strftime('%d %b')}"
        ok = send_email_alert(subject, report)
        send_alert(report[:1900])
        logger.info("Weekly growth report emailed: %s", ok)

    return report


if __name__ == "__main__":
    import argparse

    p = argparse.ArgumentParser()
    p.add_argument("--dry-run", action="store_true", help="Print report locally without emailing")
    args = p.parse_args()
    out = run_weekly_report(send_email=not args.dry_run)
    print(out)
