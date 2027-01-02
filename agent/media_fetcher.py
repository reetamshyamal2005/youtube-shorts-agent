"""Fetches free vertical stock videos/images from Pexels & Pixabay with a sleek Pillow fallback."""

from __future__ import annotations

import logging
import random
import re
import urllib.parse
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import requests
from PIL import Image, ImageDraw

from agent.config import AgentConfig
from agent.script_writer import ShortScript

logger = logging.getLogger(__name__)


@dataclass
class SceneMedia:
    index: int
    path: Path
    kind: Literal["video", "image"]
    query: str
    credit: str = ""


def _download_file(url: str, dest: Path) -> Path:
    with requests.get(url, stream=True, timeout=45) as resp:
        resp.raise_for_status()
        with dest.open("wb") as f:
            for chunk in resp.iter_content(chunk_size=65536):
                if chunk:
                    f.write(chunk)
    return dest


def _search_pexels(api_key: str, query: str, dest_dir: Path, idx: int) -> SceneMedia | None:
    if not api_key or api_key.startswith("your_"):
        return None
    headers = {"Authorization": api_key}

    # 1. Try portrait stock videos first
    try:
        resp = requests.get(
            "https://api.pexels.com/videos/search",
            headers=headers,
            params={"query": query, "orientation": "portrait", "per_page": 6, "size": "medium"},
            timeout=15,
        )
        if resp.status_code == 200:
            videos = resp.json().get("videos", [])
            random.shuffle(videos)
            for vid in videos:
                files = vid.get("video_files", [])
                # Prefer HD portrait MP4
                mp4s = [
                    f
                    for f in files
                    if f.get("file_type") == "video/mp4" and (f.get("height") or 0) >= 720
                ]
                mp4s.sort(key=lambda f: abs((f.get("height") or 0) - 1280))
                if mp4s:
                    url = mp4s[0]["link"]
                    dest = dest_dir / f"scene_{idx:02d}.mp4"
                    _download_file(url, dest)
                    return SceneMedia(index=idx, path=dest, kind="video", query=query)
    except Exception as exc:
        logger.warning("Pexels video search failed for '%s': %s", query, exc)

    # 2. Try portrait stock photos
    try:
        resp = requests.get(
            "https://api.pexels.com/v1/search",
            headers=headers,
            params={"query": query, "orientation": "portrait", "per_page": 6},
            timeout=15,
        )
        if resp.status_code == 200:
            photos = resp.json().get("photos", [])
            if photos:
                photo = random.choice(photos)
                url = photo.get("src", {}).get("large2x") or photo.get("src", {}).get("original")
                if url:
                    dest = dest_dir / f"scene_{idx:02d}.jpg"
                    _download_file(url, dest)
                    return SceneMedia(index=idx, path=dest, kind="image", query=query)
    except Exception as exc:
        logger.warning("Pexels photo search failed for '%s': %s", query, exc)

    return None


def _search_pixabay(api_key: str, query: str, dest_dir: Path, idx: int) -> SceneMedia | None:
    if not api_key:
        return None
    try:
        resp = requests.get(
            "https://pixabay.com/api/videos/",
            params={"key": api_key, "q": query, "per_page": 6},
            timeout=15,
        )
        if resp.status_code == 200:
            hits = resp.json().get("hits", [])
            if hits:
                hit = random.choice(hits)
                videos = hit.get("videos", {})
                choice = videos.get("medium") or videos.get("small") or videos.get("large")
                if choice and choice.get("url"):
                    dest = dest_dir / f"scene_{idx:02d}.mp4"
                    _download_file(choice["url"], dest)
                    return SceneMedia(index=idx, path=dest, kind="video", query=query)
    except Exception as exc:
        logger.warning("Pixabay video search failed for '%s': %s", query, exc)

    try:
        resp = requests.get(
            "https://pixabay.com/api/",
            params={"key": api_key, "q": query, "image_type": "photo", "orientation": "vertical", "per_page": 6},
            timeout=15,
        )
        if resp.status_code == 200:
            hits = resp.json().get("hits", [])
            if hits:
                url = random.choice(hits).get("largeImageURL")
                if url:
                    dest = dest_dir / f"scene_{idx:02d}.jpg"
                    _download_file(url, dest)
                    return SceneMedia(index=idx, path=dest, kind="image", query=query)
    except Exception as exc:
        logger.warning("Pixabay photo search failed for '%s': %s", query, exc)

    return None


ANIME_AND_CARTOON_STYLES = [
    "vibrant Makoto Shinkai cinematic anime art, glowing skies, ultra crisp detail",
    "bold viral YouTube Shorts 2D-3D comic cartoon animation hybrid, thick clean outlines, exaggerated expressions",
    "modern shonen action anime illustration, dynamic speed lines, dramatic rim lighting",
    "colorful cyberpunk neon anime aesthetic, high contrast, glossy reflections",
    "warm Studio Ghibli inspired painterly anime illustration, expressive storytelling",
]


def _generate_cartoon_pollinations(
    prompt: str,
    dest_dir: Path,
    idx: int,
    style_mode: str = "anime_mix",
) -> SceneMedia | None:
    """Generate 100% free 9:16 anime/cartoon illustration via Pollinations.ai (no API key!)."""
    if style_mode == "anime_mix":
        style_prefix = random.choice(ANIME_AND_CARTOON_STYLES)
    else:
        style_prefix = (
            "bold viral YouTube Shorts cartoon illustration, stylized 2D-3D comic animation hybrid, "
            "exaggerated expressive character reactions, thick clean outlines, vibrant saturated colors"
        )
    styled_prompt = (
        f"{style_prefix}, {prompt}, dramatic lighting, crisp high detail, "
        "vertical 9:16 composition, no text, no watermark, no letters"
    )
    encoded = urllib.parse.quote(styled_prompt)
    seed = random.randint(1000, 999999)
    url = f"https://image.pollinations.ai/prompt/{encoded}?width=768&height=1344&nologo=true&seed={seed}"

    for attempt in range(2):
        try:
            resp = requests.get(url, timeout=60)
            ctype = str(resp.headers.get("content-type", "")).lower()
            if resp.status_code == 200 and ctype.startswith("image/") and len(resp.content) > 8000:
                dest_dir.mkdir(parents=True, exist_ok=True)
                dest = dest_dir / f"scene_{idx:02d}_cartoon.jpg"
                dest.write_bytes(resp.content)
                return SceneMedia(index=idx, path=dest, kind="image", query=prompt[:60])
            logger.warning(
                "Pollinations returned status=%s ctype=%s size=%d (attempt %d/2)",
                resp.status_code,
                ctype,
                len(resp.content),
                attempt + 1,
            )
            # Don't hammer free rate-limit/payment responses
            if resp.status_code in {402, 403, 429}:
                break
        except Exception as exc:
            logger.warning("Pollinations cartoon gen failed for scene %d (attempt %d/2): %s", idx, attempt + 1, exc)
    return None


def _fetch_article_og_image(article_url: str, dest_dir: Path) -> Path | None:
    """Extract the real hero image (og:image / twitter:image) directly from the trending news article."""
    if not article_url or not article_url.startswith("http"):
        return None
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
        )
    }
    try:
        resp = requests.get(article_url, headers=headers, timeout=15, allow_redirects=True)
        if resp.status_code != 200:
            return None
        html = resp.text[:150000]
        patterns = [
            r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\'](https?://[^"\']+)["\']',
            r'<meta[^>]+content=["\'](https?://[^"\']+)["\'][^>]+property=["\']og:image["\']',
            r'<meta[^>]+name=["\']twitter:image["\'][^>]+content=["\'](https?://[^"\']+)["\']',
            r'<meta[^>]+content=["\'](https?://[^"\']+)["\'][^>]+name=["\']twitter:image["\']',
        ]
        img_url = ""
        for pat in patterns:
            m = re.search(pat, html, flags=re.IGNORECASE)
            if m:
                candidate = m.group(1).strip()
                # Skip tiny logos/icons/Google News default emblem
                if any(bad in candidate.lower() for bad in ("lh3.googleusercontent.com", "logo", "favicon", "sprite", "default-share")):
                    continue
                img_url = candidate
                break
        if not img_url:
            return None

        dest_dir.mkdir(parents=True, exist_ok=True)
        dest = dest_dir / "news_hero.jpg"
        img_resp = requests.get(img_url, headers=headers, timeout=20)
        ctype = str(img_resp.headers.get("content-type", "")).lower()
        if img_resp.status_code == 200 and ctype.startswith("image/") and len(img_resp.content) > 15000:
            dest.write_bytes(img_resp.content)
            # Validate it opens cleanly as an image with decent resolution
            with Image.open(dest) as im:
                if im.width < 400 or im.height < 250:
                    dest.unlink(missing_ok=True)
                    return None
            logger.info("Fetched exact news article hero image: %s", img_url[:90])
            return dest
        dest.unlink(missing_ok=True)
    except Exception as exc:
        logger.debug("Could not extract og:image from %s: %s", article_url[:60], exc)
    return None


def _fetch_wikipedia_lead_image(entity: str, dest_dir: Path, idx: int) -> SceneMedia | None:
    """100% free official Wikipedia API — returns the exact lead photo for any real topic/game/person/anime."""
    if not entity:
        return None
    headers = {
        "User-Agent": "BengaliYouTubeShortsAgent/1.0 (https://github.com/local-agent; educational-shorts)"
    }
    words = [w for w in entity.replace(":", " ").split() if len(w) > 1]
    candidates = [entity]
    if len(words) > 2:
        candidates.append(" ".join(words[:2]))
    if words:
        candidates.append(words[0])

    seen: set[str] = set()
    for term in candidates:
        t_norm = term.strip().lower()
        if not t_norm or t_norm in seen:
            continue
        seen.add(t_norm)
        try:
            s_resp = requests.get(
                "https://en.wikipedia.org/w/api.php",
                headers=headers,
                params={"action": "opensearch", "search": term, "limit": "3", "format": "json"},
                timeout=10,
            )
            if s_resp.status_code != 200:
                continue
            titles = s_resp.json()[1] if len(s_resp.json()) >= 2 else []
            term_words = [w.lower() for w in re.sub(r"[^a-zA-Z0-9\s]", " ", term).split() if len(w) >= 3]
            for title in titles:
                t_low = title.lower()
                # Strict entity check: prevent wrong-person matches (e.g. 'Tanmay Bhat' for 'Tanmay Singh')!
                if len(term_words) >= 2 and not all(w in t_low for w in term_words[:2]):
                    continue
                if len(term_words) == 1 and term_words[0] not in t_low:
                    continue
                enc_title = urllib.parse.quote(title.replace(" ", "_"))
                p_resp = requests.get(
                    f"https://en.wikipedia.org/api/rest_v1/page/summary/{enc_title}",
                    headers=headers,
                    timeout=10,
                )
                if p_resp.status_code != 200:
                    continue
                pdata = p_resp.json()
                img_url = (pdata.get("originalimage") or pdata.get("thumbnail") or {}).get("source", "")
                if not img_url or img_url.lower().endswith(".svg"):
                    continue
                dest_dir.mkdir(parents=True, exist_ok=True)
                ext = ".png" if img_url.lower().endswith(".png") else ".jpg"
                dest = dest_dir / f"scene_{idx:02d}_wikipedia{ext}"
                img_resp = requests.get(img_url, headers=headers, timeout=20)
                ctype = str(img_resp.headers.get("content-type", "")).lower()
                if img_resp.status_code == 200 and ctype.startswith("image/") and len(img_resp.content) > 10000:
                    dest.write_bytes(img_resp.content)
                    logger.info("Fetched exact Wikipedia photo for '%s' -> %s", title, dest.name)
                    return SceneMedia(index=idx, path=dest, kind="image", query=title)
        except Exception as exc:
            logger.debug("Wikipedia image lookup skipped for '%s': %s", term, exc)
    return None


def _search_wikimedia_commons(
    query: str,
    dest_dir: Path,
    idx: int,
    strict: bool = True,
    used_urls: set[str] | None = None,
    required_keywords: list[str] | None = None,
) -> SceneMedia | None:
    """Free real photos from Wikimedia Commons API (NO API key needed!)."""
    headers = {
        "User-Agent": "BengaliYouTubeShortsAgent/1.0 (https://github.com/local-agent; educational-shorts)"
    }
    words = [w for w in query.split() if len(w) > 2]
    # Keep searches tightly matched to the exact topic entity (avoid random 1-word mismatches!)
    attempts: list[str] = [query]
    if not strict and len(words) > 2:
        attempts.append(" ".join(words[:2]))
    elif strict and len(words) > 3:
        attempts.append(" ".join(words[:3]))

    seen_attempts: set[str] = set()
    for q in attempts:
        q_norm = q.strip().lower()
        if not q_norm or q_norm in seen_attempts:
            continue
        seen_attempts.add(q_norm)

        params = {
            "action": "query",
            "generator": "search",
            "gsrsearch": f"{q} filetype:bitmap",
            "gsrnamespace": "6",  # File namespace
            "gsrlimit": "20",
            "prop": "imageinfo",
            "iiprop": "url|size|mime|extmetadata",
            "iiurlwidth": "1280",
            "format": "json",
        }
        try:
            resp = requests.get(
                "https://commons.wikimedia.org/w/api.php",
                headers=headers,
                params=params,
                timeout=15,
            )
            if resp.status_code != 200:
                continue
            pages = list(resp.json().get("query", {}).get("pages", {}).values())
            for page in pages:
                page_title = str(page.get("title", "")).lower()
                # Relevance guard: block random/unrelated photos whose filename doesn't match the topic!
                if required_keywords and not any(kw in page_title for kw in required_keywords):
                    continue
                infos = page.get("imageinfo", [])
                if not infos:
                    continue
                info = infos[0]
                mime = str(info.get("mime", "")).lower()
                w = int(info.get("width") or 0)
                h = int(info.get("height") or 0)
                if mime not in {"image/jpeg", "image/png", "image/webp"}:
                    continue
                if w < 600 or h < 420:
                    continue
                img_url = info.get("thumburl") or info.get("url")
                if not img_url or (used_urls is not None and img_url in used_urls):
                    continue
                if used_urls is not None:
                    used_urls.add(img_url)
                # Extract clean CC attribution credit (artist + license) for YouTube description
                ext = info.get("extmetadata") or {}
                lic = str((ext.get("LicenseShortName") or {}).get("value", "")).strip()
                artist_raw = str((ext.get("Artist") or {}).get("value", "")).strip()
                artist = re.sub(r"<[^>]+>", "", artist_raw).strip()[:60]
                credit_line = ""
                if lic:
                    credit_line = f"{artist} ({lic}) - Wikimedia Commons" if artist else f"Wikimedia Commons ({lic})"

                ext_file = ".jpg" if mime == "image/jpeg" else ".png"
                dest_dir.mkdir(parents=True, exist_ok=True)
                dest = dest_dir / f"scene_{idx:02d}_wiki{ext_file}"
                with requests.get(img_url, headers=headers, stream=True, timeout=30) as img_resp:
                    img_resp.raise_for_status()
                    with dest.open("wb") as f:
                        for chunk in img_resp.iter_content(chunk_size=65536):
                            if chunk:
                                f.write(chunk)
                return SceneMedia(index=idx, path=dest, kind="image", query=q, credit=credit_line)
        except Exception as exc:
            logger.warning("Wikimedia Commons search failed for '%s': %s", q, exc)
    return None


def _pick_local_animation(animations_dir: Path, idx: int, query: str) -> SceneMedia | None:
    """Use a 100% free local looping 1080x1920 animated MP4 from assets/animations/."""
    if not animations_dir.exists():
        return None
    clips = sorted(
        p for p in animations_dir.iterdir() if p.suffix.lower() in {".mp4", ".mov", ".webm"}
    )
    if not clips:
        return None
    chosen = clips[idx % len(clips)]
    logger.info("Using free local animation clip for scene %d: %s", idx, chosen.name)
    return SceneMedia(index=idx, path=chosen, kind="video", query=query)


def _generate_gradient_fallback(dest_dir: Path, idx: int, width: int, height: int, query: str) -> SceneMedia:
    """Create a clean dark modern gradient background so the pipeline never crashes."""
    palettes = [
        ((15, 23, 42), (30, 64, 175)),
        ((24, 24, 27), (124, 58, 237)),
        ((17, 24, 39), (14, 116, 144)),
        ((30, 15, 35), (190, 24, 93)),
        ((12, 26, 20), (5, 150, 105)),
    ]
    c1, c2 = palettes[idx % len(palettes)]
    img = Image.new("RGB", (width, height), c1)
    draw = ImageDraw.Draw(img)
    for y in range(height):
        ratio = y / max(1, height - 1)
        r = int(c1[0] * (1 - ratio) + c2[0] * ratio)
        g = int(c1[1] * (1 - ratio) + c2[1] * ratio)
        b = int(c1[2] * (1 - ratio) + c2[2] * ratio)
        draw.line([(0, y), (width, y)], fill=(r, g, b))

    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / f"scene_{idx:02d}_fallback.jpg"
    img.save(dest, quality=92)
    logger.warning("Using gradient fallback image for scene %d (%s).", idx, query)
    return SceneMedia(index=idx, path=dest, kind="image", query=query)


def _verify_image_relevance(config: AgentConfig, img_path: Path, topic_desc: str, min_score: int = 6) -> bool:
    """Use Gemini Vision (free tier) to reject unrelated/wrong photos automatically.

    Safely returns True if API is unavailable or key is missing so daily runs never break.
    """
    if not config.gemini_api_key or not img_path.exists():
        return True
    try:
        from google import genai
        from google.genai import types
        import io
        import json

        with Image.open(img_path) as im:
            thumb = im.convert("RGB")
            thumb.thumbnail((512, 512))
            buf = io.BytesIO()
            thumb.save(buf, format="JPEG", quality=75)
            img_bytes = buf.getvalue()

        client = genai.Client(api_key=config.gemini_api_key)
        ch_lbl = "English" if getattr(config, "default_language", "bn") == "en" else "Bengali"
        prompt = (
            f'Topic for an {ch_lbl} YouTube video: "{topic_desc}".\n'
            "Does this image clearly match this topic (NOT a wrong person, unrelated object, weird random cartoon, blank page, or tiny text logo)?\n"
            'Return STRICT JSON ONLY: {"relevant": true, "score": 8, "reason": "short reason"}'
        )
        resp = client.models.generate_content(
            model=config.gemini_model,
            contents=[
                prompt,
                types.Part.from_bytes(data=img_bytes, mime_type="image/jpeg"),
            ],
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                temperature=0.0,
            ),
        )
        from agent.script_writer import _parse_gemini_json

        data = _parse_gemini_json(resp.text)
        relevant = bool(data.get("relevant", True))
        score = int(data.get("score", 7))
        reason = str(data.get("reason", "")).strip()
        if not relevant or score < min_score:
            logger.warning("Vision Judge REJECTED unrelated photo (%s, score=%d < %d): %s", img_path.name, score, min_score, reason)
            return False
        logger.info("Vision Judge APPROVED photo (%s, score=%d): %s", img_path.name, score, reason)
        return True
    except Exception as exc:
        logger.debug("Vision Judge skipped safely: %s", str(exc)[:80])
        return True


def fetch_scene_media(config: AgentConfig, script: ShortScript, work_dir: Path) -> list[SceneMedia]:
    """Fetch EXACT topic-matched visuals: Vision-verified Wikipedia/Wikimedia CC -> anime art -> animation loop."""
    work_dir.mkdir(parents=True, exist_ok=True)
    media_list: list[SceneMedia] = []
    vision_checks = 0
    max_vision_checks = 8
    topic_label = f"{script.topic_entity or script.topic}"

    def _accept(candidate: SceneMedia | None, allow_vision: bool = True, min_score: int = 6) -> SceneMedia | None:
        nonlocal vision_checks
        if candidate is None or candidate.kind != "image":
            return candidate
        if allow_vision and vision_checks < max_vision_checks:
            vision_checks += 1
            if not _verify_image_relevance(config, candidate.path, topic_label, min_score=min_score):
                candidate.path.unlink(missing_ok=True)
                return None
        return candidate

    # 1. Safer copyright default: skip news og:image unless explicitly enabled in .env
    hero_path = _fetch_article_og_image(script.article_url, work_dir) if config.allow_news_og_image else None
    entity = (script.topic_entity or "").strip()
    if hero_path is None and entity:
        wiki_hero = _accept(_fetch_wikipedia_lead_image(entity, work_dir, 0))
        if wiki_hero is not None:
            hero_path = wiki_hero.path
    used_wiki_urls: set[str] = set()
    pollinations_ok = True
    # Extract meaningful topic keywords (len >= 4) excluding generic filler words
    # so Wikimedia NEVER returns random off-topic photos for words like "movie", "price", or "market"!
    _generic_media_words = {
        "news", "latest", "india", "video", "short", "shorts", "today", "live",
        "movie", "movies", "trailer", "removal", "price", "prices", "market",
        "chart", "index", "stock", "stocks", "warning", "security", "digital",
        "update", "updates", "first", "early", "objects", "secret", "world",
        "global", "record", "records", "launch", "release", "details", "series",
        "match", "game", "games", "trophy", "awards", "award", "scam", "happy",
        "year", "years", "rare", "giant", "ancient", "complex", "life", "device",
        "hardware", "software", "system", "story", "report", "breaking", "viral",
    }
    entity_keywords = [
        w.lower()
        for w in re.sub(r"[^a-zA-Z0-9\s]", " ", entity).split()
        if len(w) >= 4 and w.lower() not in _generic_media_words
    ]

    # Track EVERY approved real photo from this Short so we ALWAYS show crisp real photos (never swirling gradients!)
    approved_real_photos: list[SceneMedia] = []
    if hero_path is not None:
        approved_real_photos.append(SceneMedia(index=0, path=hero_path, kind="image", query=entity or "hero"))

    for idx, scene in enumerate(script.scenes):
        query = scene.visual_query
        media: SceneMedia | None = None

        # Scene 0: ALWAYS prioritize the exact real news/Wikipedia hero photo when available!
        if idx == 0 and hero_path is not None:
            media = SceneMedia(index=idx, path=hero_path, kind="image", query=entity or query)

        # Try exact scene visual search tightly scoped to the REAL topic entity + title-relevance guard + Vision Judge!
        if media is None and entity:
            scoped_query = query if entity.lower().split()[0] in query.lower() else f"{entity} {query}"
            media = _accept(
                _search_wikimedia_commons(
                    scoped_query, work_dir, idx, strict=True, used_urls=used_wiki_urls, required_keywords=entity_keywords
                )
            )
        if media is None and entity:
            media = _accept(
                _search_wikimedia_commons(
                    entity, work_dir, idx, strict=True, used_urls=used_wiki_urls, required_keywords=entity_keywords
                )
            )
        # Try EVERY meaningful word of the exact entity separately (e.g. "Fortnite", then "Minecraft"!)
        # so multi-topic news pulls UNIQUE REAL PHOTOS for EVERY single scene!
        if media is None and entity_keywords:
            for kw in entity_keywords:
                if len(kw) < 4:
                    continue
                media = _accept(
                    _search_wikimedia_commons(
                        kw, work_dir, idx, strict=True, used_urls=used_wiki_urls, required_keywords=[kw]
                    )
                )
                if media is not None:
                    break

        # Try free Pexels / Pixabay if API keys are set (now also Vision-Judge verified!)
        if media is None:
            media = _accept(_search_pexels(config.pexels_api_key, entity or query, work_dir, idx))
        if media is None:
            media = _accept(_search_pixabay(config.pixabay_api_key, entity or query, work_dir, idx))

        # Try custom AI art ONLY as a last resort AND enforce strict Vision Judge (score >= 7/10)!
        # Any weird/off-topic AI image is rejected immediately and replaced by verified real photos.
        if media is None and pollinations_ok and config.visual_style in {"cartoon", "anime", "anime_mix"}:
            cartoon_desc = scene.cartoon_prompt or f"{entity} {query}".strip()
            ai_cand = _generate_cartoon_pollinations(cartoon_desc, work_dir, idx, config.visual_style)
            if ai_cand is None:
                # Circuit-breaker: stop hammering Pollinations for the rest of this run
                pollinations_ok = False
            else:
                media = _accept(ai_cand, min_score=7)

        # Save any newly fetched unique real photo into our pool
        if media is not None and media.kind == "image":
            approved_real_photos.append(media)

        # Multi-photo guarantee: if a scene runs short, cycle through ALREADY-VERIFIED real photos
        # from this exact Short (different zoom/pan angles!) instead of ugly swirling color loops!
        if media is None and approved_real_photos:
            reused = approved_real_photos[idx % len(approved_real_photos)]
            media = SceneMedia(index=idx, path=reused.path, kind="image", query=reused.query, credit=reused.credit)

        # Final clean dark fallback only if zero real photos existed at all
        if media is None:
            media = _generate_gradient_fallback(
                work_dir, idx, config.video_width, config.video_height, entity or query
            )
        media_list.append(media)
        logger.info("Scene %d media ready: %s (%s) [query=%s]", idx, media.path.name, media.kind, media.query[:40])

    return media_list
