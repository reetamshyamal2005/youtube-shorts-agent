"""100% FREE Sunday Weekly Growth Report Emailer + 2-Page Graph PDF for BOTH YouTube channels.

Fetches live YouTube Data API v3 statistics for Bangla Trendz + Global Trends,
calculates week-over-week growth (saved in data/weekly_snapshot.json), builds a clean
2-page PDF dashboard (Page 1 = Bangla Trendz, Page 2 = Global Trends) with bar graphs
& monetization progress bars using Pillow (zero extra packages!), and emails both
the text summary and attached PDF via free Gmail SMTP.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from googleapiclient.discovery import build
from PIL import Image, ImageDraw, ImageFont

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


def _load_font(size: int, bold: bool = False, unicode_bn: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = (
        [
            "C:/Windows/Fonts/NirmalaB.ttf" if bold else "C:/Windows/Fonts/Nirmala.ttf",
            "/usr/share/fonts/truetype/noto/NotoSansBengali-Bold.ttf" if bold else "/usr/share/fonts/truetype/noto/NotoSansBengali-Regular.ttf",
        ]
        if unicode_bn
        else []
    ) + [
        "C:/Windows/Fonts/segoeuib.ttf" if bold else "C:/Windows/Fonts/segoeui.ttf",
        "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ]
    for p in candidates:
        if Path(p).exists():
            try:
                return ImageFont.truetype(p, size)
            except Exception:
                continue
    return ImageFont.load_default()


def _render_channel_page(info: dict[str, Any], report_date: str, accent: tuple[int, int, int]) -> Image.Image:
    """Render one crisp A4-proportioned landscape dashboard page with bar graphs."""
    W, H = 1654, 1169  # A4 landscape ~140 DPI
    img = Image.new("RGB", (W, H), (10, 16, 32))
    d = ImageDraw.Draw(img)

    is_bn = info.get("label") == "Bangla Trendz"
    f_h1 = _load_font(54, True)
    f_h2 = _load_font(28, True)
    f_sub = _load_font(22, False)
    f_kpi_lbl = _load_font(20, False)
    f_kpi_val = _load_font(44, True)
    f_tbl = _load_font(21, False, unicode_bn=is_bn)
    f_small = _load_font(18, False)

    # Top accent bar & Header
    d.rectangle((0, 0, W, 12), fill=accent)
    d.text((64, 42), f"{info.get('label', 'Channel')} — Weekly Growth Report", font=f_h1, fill=(255, 255, 255))
    d.text((66, 112), f"{info.get('handle', '')}   |   {report_date}   |   100% Free Automated Agent", font=f_sub, fill=accent)

    # 4 KPI Cards
    kpis = [
        ("SUBSCRIBERS", f"{info.get('subs', 0):,}", f"{info.get('d_subs', 0):+d} this week"),
        ("CHANNEL VIEWS", f"{info.get('views', 0):,}", f"{info.get('d_views', 0):+d} this week"),
        ("TOTAL VIDEOS", f"{info.get('videos', 0)}", f"{info.get('d_vids', 0):+d} this week"),
        ("RECENT LIKES / CMTS", f"{info.get('likes', 0)} / {info.get('comments', 0)}", "last 25 uploads"),
    ]
    cw, gap, x0, y0 = 360, 28, 64, 174
    for i, (lbl, val, delta) in enumerate(kpis):
        x = x0 + i * (cw + gap)
        d.rounded_rectangle((x, y0, x + cw, y0 + 138), radius=18, fill=(18, 28, 54), outline=(42, 60, 102), width=2)
        d.text((x + 24, y0 + 18), lbl, font=f_kpi_lbl, fill=(160, 180, 215))
        d.text((x + 24, y0 + 48), val, font=f_kpi_val, fill=(255, 255, 255))
        d.text((x + 24, y0 + 102), delta, font=f_small, fill=(105, 240, 174) if "+" in delta or delta.startswith("0") else (255, 213, 79))

    # Monetization (YPP) Progress Section
    d.rounded_rectangle((64, 344, W - 64, 496), radius=18, fill=(18, 28, 54), outline=(42, 60, 102), width=2)
    d.text((92, 362), "MONETIZATION (YPP) PROGRESS", font=f_h2, fill=(255, 213, 79))
    subs = int(info.get("subs", 0))
    for row_i, (lbl, goal, bar_col) in enumerate([
        ("Early YPP (500 subs)", 500, (0, 229, 255)),
        ("Full YPP (1,000 subs)", 1000, (105, 240, 174)),
    ]):
        ry = 408 + row_i * 42
        pct = _pct(subs, goal)
        left = max(0, goal - subs)
        d.text((92, ry), f"{lbl}:", font=f_sub, fill=(230, 238, 250))
        bx0, bx1 = 350, W - 360
        d.rounded_rectangle((bx0, ry + 4, bx1, ry + 26), radius=10, fill=(32, 46, 80))
        fill_w = max(8 if subs > 0 else 0, int((bx1 - bx0) * pct / 100.0))
        if fill_w > 0:
            d.rounded_rectangle((bx0, ry + 4, bx0 + fill_w, ry + 26), radius=10, fill=bar_col)
        d.text((bx1 + 20, ry), f"{pct:.1f}%  ({left:,} subs left)", font=f_sub, fill=(255, 255, 255))

    # Graph Panel (LEFT): TOP 5 Viral Videos — Views Bar Chart
    ranked = list(info.get("top5") or [])
    gx0, gy0, gx1, gy1 = 64, 526, 980, 1068
    d.rounded_rectangle((gx0, gy0, gx1, gy1), radius=18, fill=(18, 28, 54), outline=(42, 60, 102), width=2)
    d.text((gx0 + 28, gy0 + 20), "TOP 5 VIRAL VIDEOS — VIEWS", font=f_h2, fill=accent)
    max_v = max([r[0] for r in ranked] + [1])
    for i in range(5):
        by = gy0 + 82 + i * 88
        if i >= len(ranked):
            d.text((gx0 + 28, by + 16), f"#{i + 1}  (waiting for more uploads)", font=f_small, fill=(120, 138, 175))
            continue
        v, l, lr, cm, pub, vid, title = ranked[i]
        short_t = title[:42] + ("..." if len(title) > 42 else "")
        d.text((gx0 + 28, by), f"#{i + 1}  {short_t}", font=f_tbl, fill=(240, 244, 252))
        bar_left, bar_right = gx0 + 28, gx1 - 190
        d.rounded_rectangle((bar_left, by + 34, bar_right, by + 62), radius=8, fill=(32, 46, 80))
        bw = max(10 if v > 0 else 0, int((bar_right - bar_left) * (v / max_v)))
        if bw > 0:
            d.rounded_rectangle((bar_left, by + 34, bar_left + bw, by + 62), radius=8, fill=accent)
        d.text((bar_right + 16, by + 36), f"{v:,} views", font=f_sub, fill=(255, 255, 255))

    # Graph Panel (RIGHT): LIKE RATE (%) Bar Chart
    rx0, ry0, rx1, ry1 = 1012, 526, W - 64, 1068
    d.rounded_rectangle((rx0, ry0, rx1, ry1), radius=18, fill=(18, 28, 54), outline=(42, 60, 102), width=2)
    d.text((rx0 + 28, ry0 + 20), "ENGAGEMENT — LIKE RATE (%)", font=f_h2, fill=(255, 110, 160))
    max_lr = max([r[2] for r in ranked] + [1.0])
    for i in range(5):
        by = ry0 + 82 + i * 88
        if i >= len(ranked):
            continue
        v, l, lr, cm, pub, vid, title = ranked[i]
        d.text((rx0 + 28, by), f"#{i + 1}  |  {l} likes  •  {cm} comments  •  {pub}", font=f_small, fill=(195, 210, 238))
        bar_left, bar_right = rx0 + 28, rx1 - 135
        d.rounded_rectangle((bar_left, by + 34, bar_right, by + 62), radius=8, fill=(32, 46, 80))
        bw = max(8 if lr > 0 else 0, int((bar_right - bar_left) * (lr / max_lr)))
        bar_c = (105, 240, 174) if lr >= 3.0 else (255, 213, 79) if lr >= 1.0 else (255, 110, 160)
        if bw > 0:
            d.rounded_rectangle((bar_left, by + 34, bar_left + bw, by + 62), radius=8, fill=bar_c)
        d.text((bar_right + 14, by + 36), f"{lr:.1f}%", font=f_sub, fill=bar_c)

    # Footer
    d.text(
        (64, H - 56),
        "Tip: Keep posting consistently & avoid deleting videos so YouTube Shorts feed trust keeps growing.   |   Full YPP: 1,000 subs + 4,000 watch hrs or 10M Shorts views.",
        font=f_small,
        fill=(140, 160, 196),
    )
    return img


def _build_weekly_pdf(pdf_path: Path, bn_info: dict[str, Any], en_info: dict[str, Any], report_date: str) -> Path:
    p1 = _render_channel_page(bn_info, report_date, accent=(0, 229, 255))
    p2 = _render_channel_page(en_info, report_date, accent=(255, 213, 79))
    pdf_path.parent.mkdir(parents=True, exist_ok=True)
    p1.save(pdf_path, "PDF", resolution=140.0, save_all=True, append_images=[p2])
    return pdf_path


def _fetch_channel_report(label: str, token_file: str, token_env: str, prev: dict[str, Any]) -> tuple[str, dict[str, Any], dict[str, Any]]:
    cfg = AgentConfig()
    cfg.token_file = cfg.root_dir / token_file
    cfg.token_env_var = token_env

    try:
        creds = _load_credentials(cfg, allow_interactive=False)
        yt = build("youtube", "v3", credentials=creds)
        ch_items = yt.channels().list(part="snippet,statistics,contentDetails", mine=True).execute().get("items", [])
        if not ch_items:
            return f"=== {label} ===\nNo channel found.\n", prev, {"label": label}

        ch = ch_items[0]
        stats = ch.get("statistics", {})
        subs = int(stats.get("subscriberCount", 0) or 0)
        views = int(stats.get("viewCount", 0) or 0)
        vcount = int(stats.get("videoCount", 0) or 0)
        handle = ch.get("snippet", {}).get("customUrl", "")

        d_subs = subs - int(prev.get("subs", subs))
        d_views = views - int(prev.get("views", views))
        d_vids = vcount - int(prev.get("videos", vcount))

        # Map video_id -> clean ASCII/English topic label from history so PDF graphs never show broken Bengali boxes
        eng_labels: dict[str, str] = {}
        hist_file = cfg.root_dir / "data" / ("history_en.json" if token_env == "YOUTUBE_TOKEN_JSON_EN" else "history.json")
        if hist_file.exists():
            try:
                for h_item in json.loads(hist_file.read_text(encoding="utf-8")):
                    h_vid = str(h_item.get("video_id", "")).strip()
                    h_lbl = str(h_item.get("topic_entity") or h_item.get("topic") or "").strip()
                    if h_vid and h_lbl:
                        eng_labels[h_vid] = h_lbl
            except Exception:
                pass

        up_pl = ch.get("contentDetails", {}).get("relatedPlaylists", {}).get("uploads", "")
        ranked: list[tuple[int, int, float, int, str, str, str]] = []
        ranked_pdf: list[tuple[int, int, float, int, str, str, str]] = []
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
                for it in items:
                    vs = it.get("statistics", {})
                    v = int(vs.get("viewCount", 0) or 0)
                    l = int(vs.get("likeCount", 0) or 0)
                    cm = int(vs.get("commentCount", 0) or 0)
                    total_recent_likes += l
                    total_recent_comments += cm
                    lr = (l / v * 100.0) if v > 0 else 0.0
                    vid_id = it["id"]
                    title = str(it.get("snippet", {}).get("title", "")).strip()[:58]
                    pub = str(it.get("snippet", {}).get("publishedAt", ""))[:10]
                    ranked.append((v, l, lr, cm, pub, vid_id, title))
                    pdf_title = eng_labels.get(vid_id) or (title if title.isascii() else f"Video {vid_id}")
                    pdf_title = "".join(c for c in pdf_title if ord(c) < 128).strip() or f"Video {vid_id}"
                    ranked_pdf.append((v, l, lr, cm, pub, vid_id, pdf_title[:46]))
                ranked.sort(key=lambda x: x[0], reverse=True)
                ranked_pdf.sort(key=lambda x: x[0], reverse=True)
                for rank_i, (v, l, lr, cm, pub, vid, title) in enumerate(ranked[:5], start=1):
                    top_lines.append(
                        f"  {rank_i}. {title}\n"
                        f"     Views: {v:,} | Likes: {l} ({lr:.1f}%) | Comments: {cm} | {pub}\n"
                        f"     Link: https://youtube.com/shorts/{vid}"
                    )

        rem_500 = max(0, 500 - subs)
        rem_1000 = max(0, 1000 - subs)
        lines = [
            "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━",
            f"📺 {label} ({handle})",
            "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━",
            f"• Subscribers: {subs:,} ({d_subs:+d} since last report)",
            f"• Total Views: {views:,} ({d_views:+d} since last report)",
            f"• Total Videos: {vcount} ({d_vids:+d} since last report)",
            f"• Recent Likes / Comments (last 25 vids): {total_recent_likes} likes | {total_recent_comments} comments",
            "",
            "🎯 Monetization (YPP) Progress:",
            f"  • Early YPP (500 subs):  [{_bar(subs, 500)}] {_pct(subs, 500):.1f}% ({rem_500:,} subs left)",
            f"  • Full YPP (1,000 subs): [{_bar(subs, 1000)}] {_pct(subs, 1000):.1f}% ({rem_1000:,} subs left)",
            "",
            "🔥 TOP 5 Viral Videos:",
            *(top_lines if top_lines else ["  (No videos yet)"]),
            "",
        ]
        new_snap = {"subs": subs, "views": views, "videos": vcount, "updated_ist": datetime.now(IST).isoformat()}
        info = {
            "label": label,
            "handle": handle,
            "subs": subs,
            "views": views,
            "videos": vcount,
            "d_subs": d_subs,
            "d_views": d_views,
            "d_vids": d_vids,
            "likes": total_recent_likes,
            "comments": total_recent_comments,
            "top5": ranked_pdf[:5],
        }
        return "\n".join(lines), new_snap, info
    except Exception as exc:
        logger.warning("Could not fetch report for %s: %s", label, str(exc)[:120])
        return f"=== {label} ===\nReport skipped: {type(exc).__name__}: {str(exc)[:120]}\n", prev, {"label": label}


def run_weekly_report(send_email: bool = True, keep_pdf: bool = False) -> tuple[str, Path | None]:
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
    date_label = now_ist.strftime("%d %b %Y, %I:%M %p IST")
    bn_text, bn_snap, bn_info = _fetch_channel_report("Bangla Trendz", "token.json", "YOUTUBE_TOKEN_JSON", prev_all.get("bn", {}))
    en_text, en_snap, en_info = _fetch_channel_report("Global Trends", "token_en.json", "YOUTUBE_TOKEN_JSON_EN", prev_all.get("en", {}))

    from agent.history import atomic_write_json

    new_all = {"bn": bn_snap, "en": en_snap, "last_report_ist": now_ist.isoformat()}
    atomic_write_json(snap_path, new_all)

    pdf_path: Path | None = cfg.output_dir / f"weekly_growth_report_{now_ist.strftime('%Y%m%d')}.pdf"
    try:
        _build_weekly_pdf(pdf_path, bn_info, en_info, date_label)
        logger.info("2-page PDF report generated: %s (%d KB)", pdf_path.name, pdf_path.stat().st_size // 1024)
    except Exception as exc:
        logger.warning("PDF generation skipped: %s", str(exc)[:100])
        pdf_path = None

    bn_s, en_s = int(bn_snap.get("subs", 0)), int(en_snap.get("subs", 0))
    bn_v, en_v = int(bn_snap.get("views", 0)), int(en_snap.get("views", 0))
    leader = "Global Trends" if en_s >= bn_s else "Bangla Trendz"

    report = (
        f"📊 SUNDAY WEEKLY GROWTH REPORT ({date_label})\n"
        f"Combined: {bn_s + en_s:,} Subscribers | {bn_v + en_v:,} Channel Views\n"
        f"Current Growth Leader: {leader}\n"
        f"📎 Attached: 2-Page PDF Dashboard with Graphs (Page 1 = Bangla Trendz, Page 2 = Global Trends)\n\n"
        f"{bn_text}\n"
        f"{en_text}\n"
        "Reminder (from Feb 1, 2027): Early YPP needs 500 subs + (3,000 Watch Hours OR 3M Shorts views). Full YPP needs 1,000 subs + (8,000 Watch Hours OR 20M Shorts views).\n"
        "Keep posting consistently — avoid deleting videos so YouTube Shorts feed trust stays strong!\n"
        "— Your 100% Free Dual-Channel YouTube Super Agent"
    )

    if send_email:
        subject = f"[Weekly Report + PDF] Bangla Trendz ({bn_s} subs) & Global Trends ({en_s} subs) — {now_ist.strftime('%d %b')}"
        ok = send_email_alert(subject, report, attachment_path=pdf_path)
        send_alert(report[:1900])
        logger.info("Weekly growth report + PDF emailed: %s", ok)
        if pdf_path and not keep_pdf:
            pdf_path.unlink(missing_ok=True)
            pdf_path = None

    return report, pdf_path


if __name__ == "__main__":
    import argparse

    p = argparse.ArgumentParser()
    p.add_argument("--dry-run", action="store_true", help="Generate report + PDF locally without emailing")
    args = p.parse_args()
    out, out_pdf = run_weekly_report(send_email=not args.dry_run, keep_pdf=args.dry_run)
    print(out)
    if out_pdf:
        print(f"\nPDF_SAVED: {out_pdf.resolve()}")
