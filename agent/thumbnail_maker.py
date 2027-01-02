"""100% FREE Primetime TV-News Broadcast Thumbnail Maker for Shorts (9:16) & Long Videos (16:9).

Uses only Pillow (zero new packages, ~0.2s CPU). Inspired by dramatic primetime news posters:
- Giant red/white split `BREAKING | NEWS` top banner with glowing border & drop shadow
- Floating red `● LIVE` badge
- Face-friendly top-third crop + contrast/color/sharpness boost on REAL verified photos
- HUGE bold gold/orange outlined 3D headline with heavy shadow
- Dark sub-banner flanked by yellow/black hazard chevron stripes
- Automatic safe English fallback when Pillow lacks HarfBuzz (`raqm`)
"""

from __future__ import annotations

import hashlib
import logging
from pathlib import Path

from PIL import Image, ImageDraw, ImageEnhance, ImageFont, ImageOps, features

logger = logging.getLogger(__name__)


def _has_raqm() -> bool:
    try:
        return bool(features.check("raqm"))
    except Exception:
        return False


def _load_font(size: int, bold: bool = True, unicode_bn: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates: list[str] = []
    if unicode_bn:
        candidates.extend([
            "C:/Windows/Fonts/NirmalaB.ttf" if bold else "C:/Windows/Fonts/Nirmala.ttf",
            "C:/Windows/Fonts/Nirmala.ttc",
            "/usr/share/fonts/truetype/noto/NotoSansBengali-Bold.ttf" if bold else "/usr/share/fonts/truetype/noto/NotoSansBengali-Regular.ttf",
        ])
    candidates.extend([
        "C:/Windows/Fonts/segoeuib.ttf" if bold else "C:/Windows/Fonts/segoeui.ttf",
        "C:/Windows/Fonts/arialbd.ttf" if bold else "C:/Windows/Fonts/arial.ttf",
        "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ])
    for p in candidates:
        if Path(p).exists():
            try:
                return ImageFont.truetype(p, size)
            except Exception:
                continue
    return ImageFont.load_default()


def _wrap_words(text: str, max_chars_per_line: int = 13, max_lines: int = 2) -> list[str]:
    words = text.strip().split()
    lines: list[str] = []
    cur = ""
    for w in words:
        trial = f"{cur} {w}".strip()
        if len(trial) <= max_chars_per_line:
            cur = trial
        else:
            if cur:
                lines.append(cur)
            cur = w
            if len(lines) >= max_lines:
                break
    if cur and len(lines) < max_lines:
        lines.append(cur)
    return lines[:max_lines]


def _pick_safe_headline(headline: str, fallback_entity: str, lang: str) -> tuple[str, bool]:
    """Return (text, is_bengali_shaped) avoiding broken boxes when Pillow lacks raqm."""
    h = (headline or "").split("#")[0].strip()
    is_ascii = all(ord(c) < 128 for c in h)
    if lang == "en" or is_ascii:
        return (h or fallback_entity or "BREAKING NEWS").upper(), False
    if _has_raqm():
        return h, True
    clean_fb = "".join(c for c in (fallback_entity or "") if ord(c) < 128).strip()
    return (clean_fb or "BREAKING NEWS").upper(), False


def _enhance_hero_photo(bg_image: Path | None, tw: int, th: int) -> Image.Image:
    if bg_image and bg_image.exists():
        try:
            base = Image.open(bg_image).convert("RGB")
            base = ImageOps.fit(base, (tw, th), method=Image.Resampling.LANCZOS, centering=(0.5, 0.24))
            base = ImageEnhance.Contrast(base).enhance(1.24)
            base = ImageEnhance.Color(base).enhance(1.30)
            base = ImageEnhance.Sharpness(base).enhance(1.38)
            return base
        except Exception:
            pass
    return Image.new("RGB", (tw, th), (10, 16, 36))


_SUBHEAD_HOOKS_EN = (
    "THE FULL TRUTH REVEALED!",
    "WHAT REALLY HAPPENED?",
    "WATCH BEFORE IT'S GONE!",
    "EVERYONE IS SHOCKED!",
    "BIGGEST TWIST TODAY!",
    "HERE'S THE REAL STORY!",
)

_SUBHEAD_HOOKS_BN = (
    "আসল সত্যিটা কী?",
    "পুরো ঘটনা জানুন!",
    "বড় চমক সামনে!",
    "সবাই চমকে গেছে!",
)


def _apply_smooth_gradient(
    img: Image.Image,
    top_alpha: int = 185,
    top_h: float = 0.22,
    bot_alpha: int = 246,
    bot_h: float = 0.48,
) -> Image.Image:
    tw, th = img.size
    overlay = Image.new("RGBA", (tw, th), (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    top_px = int(th * top_h)
    bot_px = int(th * bot_h)
    step = 4
    for y in range(0, top_px, step):
        t = 1.0 - (y / max(1, top_px))
        a = int(top_alpha * (t ** 1.4))
        od.rectangle((0, y, tw, min(th, y + step)), fill=(6, 10, 26, a))
    for i in range(0, bot_px, step):
        y = th - bot_px + i
        t = i / max(1, bot_px)
        a = int(bot_alpha * (t ** 1.15))
        od.rectangle((0, y, tw, min(th, y + step)), fill=(8, 12, 28, a))
    return Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")


def _draw_outlined_text(
    draw: ImageDraw.ImageDraw,
    pos: tuple[int, int],
    text: str,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    fill: tuple[int, int, int],
    outline_color: tuple[int, int, int] = (20, 6, 4),
    outline_px: int = 7,
) -> None:
    x, y = pos
    # Deep 3D shadow
    draw.text((x + outline_px + 4, y + outline_px + 6), text, font=font, fill=(0, 0, 0))
    # Thick outer border
    for ox in range(-outline_px, outline_px + 1, 2):
        for oy in range(-outline_px, outline_px + 1, 2):
            if ox != 0 or oy != 0:
                draw.text((x + ox, y + oy), text, font=font, fill=outline_color)
    draw.text((x, y), text, font=font, fill=fill)


def _draw_breaking_news_banner(
    draw: ImageDraw.ImageDraw,
    x: int,
    y: int,
    width: int,
    height: int,
    left_label: str = "BREAKING",
    right_label: str = "NEWS",
) -> None:
    """Draw dramatic split TV banner: red `BREAKING`/`TRENDING` + white `NEWS`."""
    # Drop shadow
    draw.rounded_rectangle((x + 6, y + 8, x + width + 6, y + height + 8), radius=20, fill=(0, 0, 0))
    split_x = x + int(width * 0.62)
    # Full outer bright frame
    draw.rounded_rectangle((x - 4, y - 4, x + width + 4, y + height + 4), radius=22, fill=(255, 213, 79))
    # Left red half
    draw.rounded_rectangle((x, y, x + width, y + height), radius=18, fill=(205, 18, 24))
    # Right white half
    draw.rounded_rectangle((split_x, y, x + width, y + height), radius=18, fill=(246, 248, 252))
    draw.rectangle((split_x, y, split_x + 22, y + height), fill=(246, 248, 252))
    # Crisp divider stripe
    draw.rectangle((split_x - 3, y, split_x + 3, y + height), fill=(255, 213, 79))

    f_ban = _load_font(int(height * 0.62), bold=True)
    b_txt = left_label
    n_txt = right_label
    bbb = draw.textbbox((0, 0), b_txt, font=f_ban)
    nbb = draw.textbbox((0, 0), n_txt, font=f_ban)
    bx = x + ((split_x - x) - (bbb[2] - bbb[0])) // 2
    by = y + (height - (bbb[3] - bbb[1])) // 2 - 14
    nx = split_x + ((x + width - split_x) - (nbb[2] - nbb[0])) // 2
    ny = y + (height - (nbb[3] - nbb[1])) // 2 - 14
    draw.text((bx + 3, by + 4), b_txt, font=f_ban, fill=(60, 0, 0))
    draw.text((bx, by), b_txt, font=f_ban, fill=(255, 213, 79))
    draw.text((nx, ny), n_txt, font=f_ban, fill=(205, 18, 24))


def _draw_live_pill(draw: ImageDraw.ImageDraw, x: int, y: int, label: str = "LIVE", height: int = 58) -> None:
    font = _load_font(int(height * 0.54), bold=True)
    bb = draw.textbbox((0, 0), label, font=font)
    pill_w = (bb[2] - bb[0]) + int(height * 1.15)
    draw.rounded_rectangle((x, y, x + pill_w, y + height), radius=14, fill=(220, 28, 28), outline=(255, 255, 255), width=2)
    dot_r = int(height * 0.16)
    cx = x + int(height * 0.42)
    cy = y + height // 2
    draw.ellipse((cx - dot_r, cy - dot_r, cx + dot_r, cy + dot_r), fill=(255, 255, 255))
    draw.text((x + int(height * 0.72), y + int(height * 0.18)), label, font=font, fill=(255, 255, 255))


def _draw_hazard_strip(draw: ImageDraw.ImageDraw, x0: int, y: int, x1: int, h: int) -> None:
    """Draw bold yellow/black caution chevron stripes flanking the dark sub-banner."""
    draw.rectangle((x0, y, x1, y + h), fill=(18, 18, 22))
    stripe_w = 24
    for sx in range(x0 - h, x1 + stripe_w, stripe_w * 2):
        poly = [(sx, y + h), (sx + stripe_w, y + h), (sx + stripe_w + h // 2, y), (sx + h // 2, y)]
        clipped = [(max(x0, min(x1, px)), py) for px, py in poly]
        draw.polygon(clipped, fill=(255, 196, 0))


def make_short_thumbnail(
    out_path: Path,
    bg_image: Path | None,
    channel: str,
    headline: str,
    fallback_entity: str = "",
    lang: str = "bn",
    is_breaking: bool = False,
) -> Path:
    """Create a primetime TV-news broadcast 1080x1920 high-CTR Shorts cover/thumbnail."""
    tw, th = 1080, 1920
    img = _enhance_hero_photo(bg_image, tw, th)
    img = _apply_smooth_gradient(img, top_alpha=190, top_h=0.22, bot_alpha=248, bot_h=0.46)
    d = ImageDraw.Draw(img)

    # 1. Top primetime banner: BREAKING | NEWS (only for real breaking) else TRENDING | NEWS
    top_left = "BREAKING" if is_breaking else "TRENDING"
    pill_lbl = "LIVE" if is_breaking else "HOT"
    _draw_breaking_news_banner(d, 58, 118, tw - 116, 128, left_label=top_left, right_label="NEWS")
    # 2. Floating red badge on right + channel label on left
    _draw_live_pill(d, tw - 245, 268, label=pill_lbl, height=58)
    f_ch = _load_font(36, bold=True)
    d.text((68, 276), channel.upper()[:18], font=f_ch, fill=(0, 229, 255))

    # 3. HUGE bold 3D gold/orange main headline
    safe_text, use_bn = _pick_safe_headline(headline, fallback_entity, lang)
    lines = _wrap_words(safe_text, max_chars_per_line=12 if not use_bn else 16, max_lines=2)
    f_head = _load_font(126 if len(lines) <= 1 else 112, bold=True, unicode_bn=use_bn)
    y = th - 640 if len(lines) == 2 else th - 545
    for idx, ln in enumerate(lines):
        bb = d.textbbox((0, 0), ln, font=f_head)
        lw = bb[2] - bb[0]
        x = (tw - lw) // 2
        fill_col = (255, 218, 56) if idx == 0 else (255, 128, 20)
        _draw_outlined_text(d, (x, y), ln, f_head, fill=fill_col, outline_color=(28, 6, 4), outline_px=8)
        y += 146

    # 4. Hazard caution stripes + dark sub-banner with curiosity question
    sub_y, sub_h = th - 300, 96
    _draw_hazard_strip(d, 0, sub_y + 10, tw, sub_h - 20)
    d.rounded_rectangle((78, sub_y, tw - 78, sub_y + sub_h), radius=18, fill=(12, 16, 28), outline=(255, 196, 0), width=4)

    use_bn_sub = use_bn and lang != "en"
    pool = _SUBHEAD_HOOKS_BN if use_bn_sub else _SUBHEAD_HOOKS_EN
    h_idx = int(hashlib.sha256((headline or fallback_entity or "x").encode("utf-8", errors="ignore")).hexdigest()[:8], 16) % len(pool)
    sub_txt = pool[h_idx]
    f_sub = _load_font(46, bold=True, unicode_bn=use_bn_sub)
    sbb = d.textbbox((0, 0), sub_txt, font=f_sub)
    sx = (tw - (sbb[2] - sbb[0])) // 2
    sy = sub_y + (sub_h - (sbb[3] - sbb[1])) // 2 - 10
    d.text((sx, sy), sub_txt, font=f_sub, fill=(255, 255, 255))

    # 5. Crisp bottom accent bar + channel tag
    d.rectangle((0, th - 14, tw, th), fill=(220, 28, 28))
    f_foot = _load_font(32, bold=True)
    foot = f"{channel.upper()}  •  30 SEC FULL REPORT"
    fbb = d.textbbox((0, 0), foot, font=f_foot)
    d.text(((tw - (fbb[2] - fbb[0])) // 2, th - 160), foot, font=f_foot, fill=(255, 213, 79))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path, quality=94, optimize=True)
    return out_path


def make_long_thumbnail(
    out_path: Path,
    bg_image: Path | None,
    channel: str,
    headline: str,
    fallback_entity: str = "",
    lang: str = "bn",
) -> Path:
    """Create a primetime TV-news broadcast 1280x720 Long Video thumbnail."""
    tw, th = 1280, 720
    img = _enhance_hero_photo(bg_image, tw, th)
    img = _apply_smooth_gradient(img, top_alpha=155, top_h=0.28, bot_alpha=246, bot_h=0.52)
    d = ImageDraw.Draw(img)

    _draw_breaking_news_banner(d, 48, 36, 560, 88)
    _draw_live_pill(d, tw - 210, 48, label="TOP 5", height=62)

    safe_text, use_bn = _pick_safe_headline(headline, fallback_entity or "WEEKLY TOP 5 NEWS", lang)
    f_title = _load_font(78, True, unicode_bn=use_bn)
    _draw_outlined_text(d, (54, th - 240), safe_text[:28], f_title, fill=(255, 218, 56), outline_color=(24, 6, 4), outline_px=6)

    sub_y, sub_h = th - 122, 72
    _draw_hazard_strip(d, 0, sub_y + 8, tw, sub_h - 16)
    d.rounded_rectangle((48, sub_y, tw - 48, sub_y + sub_h), radius=14, fill=(12, 16, 28), outline=(255, 196, 0), width=3)
    f_sub = _load_font(34, True)
    sub = f"{channel.upper()}  •  WEEKLY BREAKING TOP 5 REPORT"
    sbb = d.textbbox((0, 0), sub, font=f_sub)
    d.text(((tw - (sbb[2] - sbb[0])) // 2, sub_y + 16), sub, font=f_sub, fill=(255, 255, 255))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path, quality=94, optimize=True)
    return out_path
