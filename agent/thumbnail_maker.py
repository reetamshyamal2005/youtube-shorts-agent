"""100% FREE Broadcast-Grade High-CTR Thumbnail Maker for Shorts (9:16) & Weekly Long Videos (16:9).

Uses only Pillow (zero new packages, ~0.2s CPU). Features:
- Smooth vertical gradient vignette (no harsh flat boxes!)
- Live-TV red BREAKING dot badge + glowing cyan/gold newsroom accent bars
- Image sharpness, contrast & vibrancy boost so hero photos POP on mobile
- Multi-layer drop-shadow headlines + safe English fallback when Pillow lacks HarfBuzz (`raqm`)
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


def _wrap_words(text: str, max_chars_per_line: int = 15, max_lines: int = 2) -> list[str]:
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
        return (h or fallback_entity or "BREAKING NEWS").upper(), False
    if _has_raqm():
        return h, True
    clean_fb = "".join(c for c in (fallback_entity or "") if ord(c) < 128).strip()
    return (clean_fb or "BREAKING NEWS").upper(), False


def _enhance_hero_photo(bg_image: Path | None, tw: int, th: int) -> Image.Image:
    if bg_image and bg_image.exists():
        try:
            base = Image.open(bg_image).convert("RGB")
            # Top-third centering (0.5, 0.25) keeps faces & heads cleanly framed!
            base = ImageOps.fit(base, (tw, th), method=Image.Resampling.LANCZOS, centering=(0.5, 0.25))
            base = ImageEnhance.Contrast(base).enhance(1.22)
            base = ImageEnhance.Color(base).enhance(1.28)
            base = ImageEnhance.Sharpness(base).enhance(1.38)
            return base
        except Exception:
            pass
    return Image.new("RGB", (tw, th), (8, 16, 38))


_EXCITEMENT_HOOKS = (
    "WAIT FOR IT!",
    "HUGE TWIST!",
    "MUST SEE NOW!",
    "REAL TRUTH!",
    "BIG UPDATE!",
    "JUST HAPPENED!",
)


def _apply_smooth_gradient(img: Image.Image, top_alpha: int = 165, top_h: float = 0.24, bot_alpha: int = 235, bot_h: float = 0.42) -> Image.Image:
    """Apply smooth top + bottom cinema gradients so center photo stays bright & vibrant."""
    tw, th = img.size
    overlay = Image.new("RGBA", (tw, th), (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    top_px = int(th * top_h)
    bot_px = int(th * bot_h)
    step = 4
    for y in range(0, top_px, step):
        t = 1.0 - (y / max(1, top_px))
        a = int(top_alpha * (t ** 1.45))
        od.rectangle((0, y, tw, min(th, y + step)), fill=(6, 12, 28, a))
    for i in range(0, bot_px, step):
        y = th - bot_px + i
        t = i / max(1, bot_px)
        a = int(bot_alpha * (t ** 1.25))
        od.rectangle((0, y, tw, min(th, y + step)), fill=(6, 11, 24, a))
    return Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")


def _draw_outlined_text(
    draw: ImageDraw.ImageDraw,
    pos: tuple[int, int],
    text: str,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    fill: tuple[int, int, int],
    outline_px: int = 4,
) -> None:
    x, y = pos
    # Deep shadow + crisp outline for instant mobile legibility
    draw.text((x + outline_px + 2, y + outline_px + 4), text, font=font, fill=(0, 0, 0))
    for ox in (-outline_px, 0, outline_px):
        for oy in (-outline_px, 0, outline_px):
            if ox != 0 or oy != 0:
                draw.text((x + ox, y + oy), text, font=font, fill=(4, 8, 18))
    draw.text((x, y), text, font=font, fill=fill)


def _draw_live_breaking_pill(
    draw: ImageDraw.ImageDraw,
    x: int,
    y: int,
    label: str = "BREAKING",
    height: int = 76,
) -> int:
    """Draw a sharp TV-newsroom red pill with white live dot; returns right edge x."""
    font = _load_font(int(height * 0.56), bold=True)
    bb = draw.textbbox((0, 0), label, font=font)
    tw = bb[2] - bb[0]
    pill_w = tw + int(height * 1.15)
    draw.rounded_rectangle((x, y, x + pill_w, y + height), radius=16, fill=(220, 38, 38))
    dot_r = int(height * 0.16)
    cx = x + int(height * 0.42)
    cy = y + height // 2
    draw.ellipse((cx - dot_r, cy - dot_r, cx + dot_r, cy + dot_r), fill=(255, 255, 255))
    draw.text((x + int(height * 0.76), y + int(height * 0.16)), label, font=font, fill=(255, 255, 255))
    return x + pill_w


def make_short_thumbnail(
    out_path: Path,
    bg_image: Path | None,
    channel: str,
    headline: str,
    fallback_entity: str = "",
    lang: str = "bn",
) -> Path:
    """Create a broadcast-grade 1080x1920 high-CTR Shorts cover/thumbnail."""
    tw, th = 1080, 1920
    img = _enhance_hero_photo(bg_image, tw, th)
    img = _apply_smooth_gradient(img, top_alpha=175, top_h=0.22, bot_alpha=242, bot_h=0.44)
    d = ImageDraw.Draw(img)

    # Crisp neon top/bottom broadcast framing lines
    d.rectangle((0, 0, tw, 16), fill=(0, 229, 255))
    d.rectangle((0, th - 16, tw, th), fill=(255, 213, 79))

    # Top LIVE red BREAKING pill + channel tag
    right_x = _draw_live_breaking_pill(d, 56, 118, label="BREAKING", height=82)
    f_ch = _load_font(42, bold=True)
    d.text((right_x + 28, 134), channel.upper()[:18], font=f_ch, fill=(0, 229, 255))

    # Bold excitement kicker badge right above the main headline (high-CTR!)
    import hashlib as _hl

    hook_idx = int(_hl.md5((headline or fallback_entity or "x").encode("utf-8", errors="ignore")).hexdigest(), 16) % len(_EXCITEMENT_HOOKS)
    kicker = _EXCITEMENT_HOOKS[hook_idx]
    f_kick = _load_font(44, bold=True)
    kbb = d.textbbox((0, 0), kicker, font=f_kick)
    kw = kbb[2] - kbb[0]
    kp_w = kw + 60
    kx = (tw - kp_w) // 2
    ky = th - 620
    d.rounded_rectangle((kx, ky, kx + kp_w, ky + 70), radius=14, fill=(220, 38, 38))
    d.text((kx + 30, ky + 10), kicker, font=f_kick, fill=(255, 255, 255))

    # Bold centered headline in lower safe zone with alternating white/gold highlight line!
    safe_text, use_bn = _pick_safe_headline(headline, fallback_entity, lang)
    lines = _wrap_words(safe_text, max_chars_per_line=14 if not use_bn else 18, max_lines=2)
    f_head = _load_font(104 if len(lines) <= 1 else 92, bold=True, unicode_bn=use_bn)
    y = th - 515 if len(lines) == 2 else th - 450
    for idx, ln in enumerate(lines):
        bb = d.textbbox((0, 0), ln, font=f_head)
        lw = bb[2] - bb[0]
        x = (tw - lw) // 2
        color = (255, 213, 79) if idx == 1 else (255, 255, 255)
        _draw_outlined_text(d, (x, y), ln, f_head, fill=color, outline_px=6)
        y += 120

    # Bottom yellow TV-news ticker accent strip
    d.rounded_rectangle((170, th - 220, tw - 170, th - 144), radius=18, fill=(255, 213, 79))
    f_cta = _load_font(38, bold=True)
    cta = "WATCH FULL REPORT  •  30 SEC"
    bb = d.textbbox((0, 0), cta, font=f_cta)
    d.text(((tw - (bb[2] - bb[0])) // 2, th - 204), cta, font=f_cta, fill=(10, 16, 30))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path, quality=93, optimize=True)
    return out_path


def make_long_thumbnail(
    out_path: Path,
    bg_image: Path | None,
    channel: str,
    headline: str,
    fallback_entity: str = "",
    lang: str = "bn",
) -> Path:
    """Create a broadcast-grade 1280x720 high-CTR YouTube Long Video thumbnail."""
    tw, th = 1280, 720
    img = _enhance_hero_photo(bg_image, tw, th)
    img = _apply_smooth_gradient(img, top_alpha=145, top_h=0.28, bot_alpha=242, bot_h=0.52)
    d = ImageDraw.Draw(img)

    # Top/bottom broadcast bars
    d.rectangle((0, 0, tw, 12), fill=(0, 229, 255))
    d.rectangle((0, th - 12, tw, th), fill=(255, 213, 79))

    # Top LIVE red TOP 5 pill + channel tag
    right_x = _draw_live_breaking_pill(d, 48, 42, label="TOP 5 NEWS", height=72)
    f_ch = _load_font(36, True)
    d.text((right_x + 26, 56), channel.upper(), font=f_ch, fill=(0, 229, 255))

    # Sharp vertical accent slash + bold headline
    d.rectangle((48, th - 224, 64, th - 72), fill=(255, 213, 79))
    safe_text, use_bn = _pick_safe_headline(headline, fallback_entity or "WEEKLY TOP 5 NEWS", lang)
    f_title = _load_font(72, True, unicode_bn=use_bn)
    short_head = safe_text[:30]
    _draw_outlined_text(d, (84, th - 224), short_head, f_title, fill=(255, 255, 255), outline_px=4)
    d.text((86, th - 124), "WEEKLY BREAKING REPORT  •  FULL ROUNDUP", font=f_ch, fill=(255, 213, 79))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path, quality=94, optimize=True)
    return out_path
