"""100% FREE High-CTR Thumbnail Maker for Shorts (9:16) & Weekly Long Videos (16:9).

Uses only Pillow (zero new packages, ~0.15s CPU). Automatically uses clean ASCII/English
headlines on platforms where Pillow lacks HarfBuzz (`raqm`) so broken Bengali boxes never appear.
"""

from __future__ import annotations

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


def _wrap_words(text: str, max_chars_per_line: int = 18, max_lines: int = 2) -> list[str]:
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
    h = headline.split("#")[0].strip()
    is_ascii = all(ord(c) < 128 for c in h)
    if lang == "en" or is_ascii:
        return h or fallback_entity or "BREAKING NEWS", False
    if _has_raqm():
        return h, True
    # Safe clean English fallback (never broken dotted circles!)
    clean_fb = "".join(c for c in (fallback_entity or "") if ord(c) < 128).strip()
    return (clean_fb or "BREAKING NEWS").upper(), False


def make_short_thumbnail(
    out_path: Path,
    bg_image: Path | None,
    channel: str,
    headline: str,
    fallback_entity: str = "",
    lang: str = "bn",
) -> Path:
    """Create a punchy 1080x1920 high-CTR Shorts cover/thumbnail."""
    tw, th = 1080, 1920
    if bg_image and bg_image.exists():
        try:
            base = Image.open(bg_image).convert("RGB")
            base = ImageEnhance.Contrast(base).enhance(1.14)
            base = ImageEnhance.Color(base).enhance(1.18)
            img = ImageOps.fit(base, (tw, th), method=Image.Resampling.LANCZOS)
        except Exception:
            img = Image.new("RGB", (tw, th), (10, 18, 42))
    else:
        img = Image.new("RGB", (tw, th), (10, 18, 42))

    overlay = Image.new("RGBA", (tw, th), (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    # Dark top & bottom readability bands (keep center photo vibrant!)
    od.rectangle((0, 0, tw, 360), fill=(6, 12, 28, 165))
    od.rectangle((0, th - 640, tw, th), fill=(6, 12, 28, 220))
    img = Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")

    d = ImageDraw.Draw(img)
    # Vibrant framing bars
    d.rectangle((0, 0, tw, 18), fill=(0, 229, 255))
    d.rectangle((0, th - 18, tw, th), fill=(255, 64, 129))

    # Top pill badge
    f_badge = _load_font(46, bold=True)
    f_ch = _load_font(40, bold=True)
    d.rounded_rectangle((56, 120, 420, 208), radius=22, fill=(255, 213, 79))
    d.text((88, 136), "BREAKING", font=f_badge, fill=(10, 16, 30))
    d.text((448, 140), channel.upper()[:18], font=f_ch, fill=(0, 229, 255))

    # Big high-contrast headline in lower safe zone
    safe_text, use_bn = _pick_safe_headline(headline, fallback_entity, lang)
    lines = _wrap_words(safe_text, max_chars_per_line=15 if not use_bn else 18, max_lines=2)
    f_head = _load_font(96 if len(lines) <= 1 else 84, bold=True, unicode_bn=use_bn)
    y = th - 500
    for ln in lines:
        bb = d.textbbox((0, 0), ln, font=f_head)
        lw = bb[2] - bb[0]
        x = (tw - lw) // 2
        # Crisp black outline shadow for instant readability on phones
        for ox, oy in ((-4, 4), (4, 4), (-4, -4), (4, -4)):
            d.text((x + ox, y + oy), ln, font=f_head, fill=(0, 0, 0))
        d.text((x, y), ln, font=f_head, fill=(255, 255, 255))
        y += 116

    # Bottom accent CTA line
    f_cta = _load_font(40, bold=True)
    cta = "WATCH NOW  •  40 SEC UPDATE"
    bb = d.textbbox((0, 0), cta, font=f_cta)
    d.text(((tw - (bb[2] - bb[0])) // 2, th - 210), cta, font=f_cta, fill=(255, 213, 79))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path, quality=92, optimize=True)
    return out_path


def make_long_thumbnail(
    out_path: Path,
    bg_image: Path | None,
    channel: str,
    headline: str,
    fallback_entity: str = "",
    lang: str = "bn",
) -> Path:
    """Create a punchy 1280x720 high-CTR YouTube Long Video thumbnail."""
    tw, th = 1280, 720
    if bg_image and bg_image.exists():
        try:
            base = Image.open(bg_image).convert("RGB")
            base = ImageEnhance.Contrast(base).enhance(1.15)
            base = ImageEnhance.Color(base).enhance(1.20)
            img = ImageOps.fit(base, (tw, th), method=Image.Resampling.LANCZOS)
        except Exception:
            img = Image.new("RGB", (tw, th), (10, 22, 48))
    else:
        img = Image.new("RGB", (tw, th), (10, 22, 48))

    overlay = Image.new("RGBA", (tw, th), (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    od.rectangle((0, 0, tw, th), fill=(6, 12, 28, 120))
    od.rectangle((0, th - 270, tw, th), fill=(6, 12, 28, 215))
    img = Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")

    d = ImageDraw.Draw(img)
    d.rectangle((0, 0, tw, 12), fill=(0, 229, 255))
    d.rectangle((0, th - 12, tw, th), fill=(255, 64, 129))
    d.rounded_rectangle((46, 44, 374, 118), radius=16, fill=(255, 213, 79))

    f_badge = _load_font(44, True)
    f_ch = _load_font(36, True)
    d.text((70, 56), "TOP 5 NEWS", font=f_badge, fill=(10, 16, 30))
    d.text((402, 62), channel.upper(), font=f_ch, fill=(0, 229, 255))

    safe_text, use_bn = _pick_safe_headline(headline, fallback_entity or "WEEKLY TOP 5 NEWS", lang)
    f_title = _load_font(66, True, unicode_bn=use_bn)
    short_head = safe_text[:34]
    for ox, oy in ((-3, 3), (3, 3)):
        d.text((52 + ox, th - 208 + oy), short_head, font=f_title, fill=(0, 0, 0))
    d.text((52, th - 208), short_head, font=f_title, fill=(255, 255, 255))
    d.text((52, th - 104), "WEEKLY BREAKING ROUNDUP", font=f_ch, fill=(255, 213, 79))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path, quality=93, optimize=True)
    return out_path
