"""Generates Bengali YouTube Shorts scripts, scene visuals, and SEO metadata using Gemini (free tier)."""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field
from typing import Any

from google import genai
from google.genai import types

from agent.config import AgentConfig
from agent.trend_analyzer import TrendCandidate

logger = logging.getLogger(__name__)


@dataclass
class Scene:
    narration: str
    visual_query: str
    caption_highlight: str = ""
    cartoon_prompt: str = ""


@dataclass
class ShortScript:
    topic: str
    title: str
    description: str
    tags: list[str] = field(default_factory=list)
    category_id: str = "24"
    scenes: list[Scene] = field(default_factory=list)
    topic_entity: str = ""
    article_url: str = ""

    @property
    def full_narration(self) -> str:
        return " ".join(s.narration.strip() for s in self.scenes if s.narration.strip())


def _clean_title(title: str) -> str:
    title = title.strip()
    if "#Shorts" not in title and "#shorts" not in title:
        if len(title) <= 91:
            title = f"{title} #Shorts"
    return title[:100]


def _clean_description(description: str) -> str:
    desc = description.strip()
    for tag in ("#Shorts", "#BanglaShorts", "#Trending"):
        if tag.lower() not in desc.lower():
            desc = f"{desc} {tag}".strip()
    return desc[:4900]


def _clean_tags(tags: list[str]) -> list[str]:
    """Keep tags under YouTube's total 500-char limit so API never rejects uploads."""
    cleaned: list[str] = []
    total_chars = 0
    for raw in tags:
        t = str(raw).strip()
        if not t or t.lower() in {x.lower() for x in cleaned}:
            continue
        if total_chars + len(t) + 1 > 460:
            break
        cleaned.append(t)
        total_chars += len(t) + 1
        if len(cleaned) >= 18:
            break
    return cleaned


def generate_short_script(config: AgentConfig, trend: TrendCandidate) -> ShortScript:
    """Create a complete 35-55 second Bengali YouTube Short script & SEO package."""
    if not config.gemini_api_key:
        raise RuntimeError(
            "GEMINI_API_KEY missing! Get a 100% free key from https://aistudio.google.com/apikey "
            "and add it to your `.env` file."
        )

    client = genai.Client(api_key=config.gemini_api_key)

    prompt = f"""
You are an expert Bengali YouTube Shorts creator whose videos regularly go viral across West Bengal & Bangladesh.

Trending Topic: {trend.title}
Context: {trend.context}
Region: {trend.region}

Create a complete, high-retention 35 to 50 second YouTube Short in **natural conversational Bengali script (বাংলা লিপি)**.
IMPORTANT RULES:
- Use proper Bengali script (বাংলা) for `narration`, `caption_highlight`, and `description`.
- `title`: Catchy, curiosity-driven Bengali title (max 82 chars) — can mix 1-2 common English keywords if natural — ending with `#Shorts`.
- `description`: 3-4 engaging lines in Bengali with a call-to-action ("এরকম আরও ট্রেন্ডিং আপডেটের জন্য Subscribe করুন!") and 6-8 relevant hashtags including `#Shorts #BanglaFacts #Trending`.
- `tags`: 10-15 search tags mixing Bengali and English.
- `category_id`: Best YouTube category ID as a string ("24"=Entertainment, "28"=Science & Tech, "22"=People & Blogs, "17"=Sports, "25"=News & Politics).
- `topic_entity`: 2-4 exact English keywords naming the REAL main subject of this news (e.g. "Grand Theft Auto VI", "SEBI India", "Virat Kohli cricket", "Sensex stock market", "Cyclone rain India", "One Piece anime"). This is used to fetch exact matching photos!
- `scenes`: Exactly 5 to 6 punchy scenes:
  - Scene 1 MUST be a strong 3-second scroll-stopping hook.
  - Middle scenes explain the trending topic clearly with interesting facts (total spoken words ~85 to 115 Bengali words across all scenes).
  - Final scene ends with a quick question/CTA asking viewers to comment & subscribe.
  - `visual_query`: 2-4 exact English words that include the specific subject/entity of the news so photos ALWAYS match the real story (e.g. "GTA VI game poster", "Bombay Stock Exchange building", "Indian cricket stadium match"). NEVER use generic words like "table", "desk", "subscribe button", "person".
  - `cartoon_prompt`: Vivid 15-25 word English prompt describing a **bold viral YouTube Shorts cartoon explainer scene** (exaggerated funny expressive character reactions, vibrant saturated colors, clean comic-3D hybrid style, dramatic lighting, vertical 9:16 framing, **NO text/words/letters inside the image**).
  - `caption_highlight`: Very short punchy phrase in Bengali (2-4 words) for the scene highlight.
- Do NOT make up fake statistics or defamatory claims. Stick to safe, factual, engaging storytelling.

Return STRICT JSON matching this schema:
{{
  "title": "...",
  "description": "...",
  "tags": ["...", "..."],
  "category_id": "24",
  "topic_entity": "...",
  "scenes": [
    {{
      "narration": "...",
      "visual_query": "...",
      "cartoon_prompt": "...",
      "caption_highlight": "..."
    }}
  ]
}}
""".strip()

    # Multi-model free Gemini fallback chain (never miss a daily post on 503 spikes!)
    model_chain: list[str] = []
    for m in (config.gemini_model, "gemini-3.5-flash-lite", "gemini-3.8-flash"):
        if m and m not in model_chain:
            model_chain.append(m)

    response = None
    last_exc: Exception | None = None
    for model_name in model_chain:
        for attempt in range(3):
            try:
                response = client.models.generate_content(
                    model=model_name,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json",
                        temperature=0.7,
                    ),
                )
                logger.info("Script generated with model: %s", model_name)
                break
            except Exception as exc:
                last_exc = exc
                if attempt < 2:
                    wait_s = 3 * (attempt + 1)
                    logger.warning("Model %s busy (%s), retrying in %ds...", model_name, str(exc)[:70], wait_s)
                    time.sleep(wait_s)
        if response is not None:
            break
    if response is None:
        raise last_exc or RuntimeError("All Gemini models failed during script generation.")

    data: dict[str, Any] = json.loads(response.text)
    raw_scenes = data.get("scenes", [])
    scenes = [
        Scene(
            narration=str(s.get("narration", "")).strip(),
            visual_query=str(s.get("visual_query", "technology abstract")).strip() or "technology abstract",
            caption_highlight=str(s.get("caption_highlight", "")).strip(),
            cartoon_prompt=str(s.get("cartoon_prompt", "")).strip(),
        )
        for s in raw_scenes
        if str(s.get("narration", "")).strip()
    ]

    if not scenes:
        raise ValueError("Gemini returned empty scenes list.")

    script = ShortScript(
        topic=trend.title,
        title=_clean_title(str(data.get("title", trend.title))),
        description=_clean_description(str(data.get("description", ""))),
        tags=_clean_tags(list(data.get("tags", []))),
        category_id=str(data.get("category_id", "24")).strip() or "24",
        scenes=scenes,
        topic_entity=str(data.get("topic_entity", "")).strip() or trend.title[:60],
        article_url=trend.article_url,
    )
    logger.info("Generated script '%s' with %d scenes.", script.title, len(script.scenes))
    return script
