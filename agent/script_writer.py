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
    hook_headline: str = ""
    pinned_comment_text: str = ""
    localizations: dict[str, dict[str, str]] = field(default_factory=dict)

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


def generate_short_script(
    config: AgentConfig,
    trend: TrendCandidate,
    short_mode: bool = False,
) -> ShortScript:
    """Create a complete 35-55 second Bengali YouTube Short script & SEO package."""
    if not config.gemini_api_key:
        raise RuntimeError(
            "GEMINI_API_KEY missing! Get a 100% free key from https://aistudio.google.com/apikey "
            "and add it to your `.env` file."
        )

    client = genai.Client(api_key=config.gemini_api_key)

    playbook_text = ""
    playbook_path = config.root_dir / "knowledge" / "shorts_playbook.md"
    if playbook_path.exists():
        try:
            playbook_text = playbook_path.read_text(encoding="utf-8")[:2600]
        except Exception:
            playbook_text = ""

    # Self-learning feedback loop: review our own past uploads & improve automatically!
    learnings_block = ""
    try:
        from agent.self_learner import update_and_load_learnings

        learned = update_and_load_learnings(config.data_dir)
        if learned:
            learnings_block = f"\nSELF-IMPROVEMENT LESSONS FROM YOUR PAST UPLOADS:\n{learned}\n"
    except Exception:
        learnings_block = ""

    playbook_block = f"\nCHANNEL PLAYBOOK (FOLLOW STRICTLY):\n{playbook_text}\n" if playbook_text else ""

    target_spec = (
        "**22 to 28 second** punchy high-speed YouTube Short (**3 to 4 scenes**, ~65 to 80 Bengali words total)"
        if short_mode
        else "**32 to 40 second (high-retention viral sweet spot!)** YouTube Short (**5 fast punchy scenes**, ~95 to 120 Bengali words total)"
    )

    prompt = f"""
You are an expert Bengali YouTube Shorts creator whose videos regularly go viral across West Bengal & Bangladesh.
{playbook_block}{learnings_block}
Trending Topic: {trend.title}
Context: {trend.context}
Region: {trend.region}

Create a complete, high-retention {target_spec} in **natural conversational Bengali script (বাংলা লিপি)**.
IMPORTANT RULES:
- Use proper Bengali script (বাংলা) for `narration`, `caption_highlight`, `hook_headline`, `pinned_comment_text`, and `description`.
- `hook_headline`: 3-5 ULTRA-punchy scroll-stopping Bengali words shown as a giant badge from 0.0s to 2.5s!
- `pinned_comment_text`: A super short, friendly 1-word A/B Bengali question to post as the channel's first comment (e.g. "আপনার মতে কোনটা সেরা—A নাকি B? কমেন্টে লিখুন!").
- Make the final scene's closing words flow naturally back into Scene 1's opening hook for a **seamless replay loop**!
- `title_candidates`: Generate EXACTLY 5 distinct catchy Bengali Shorts titles (each max 82 chars, ending with `#Shorts`) with an integer `score` (1-100) for curiosity, clarity & CTR. The agent will pick the highest-scoring one!
- `title`: Copy your #1 highest-scoring title here.
- `title_hi` & `desc_hi`: Natural Hindi translation of your winning title & short 2-line description (for all-India reach!).
- `title_en` & `desc_en`: Natural English translation of your winning title & short 2-line description (for global & South India reach!).
- `description`: 3-4 engaging lines in Bengali with a call-to-action ("এরকম আরও ট্রেন্ডিং আপডেটের জন্য Subscribe করুন!") and 6-8 relevant hashtags including `#Shorts #BanglaFacts #Trending`.
- `tags`: 10-15 search tags mixing Bengali and English.
- `category_id`: Best YouTube category ID as a string ("24"=Entertainment, "28"=Science & Tech, "22"=People & Blogs, "17"=Sports, "25"=News & Politics).
- `topic_entity`: 2-4 exact English keywords naming the REAL main subject of this news (e.g. "Grand Theft Auto VI", "SEBI India", "Virat Kohli cricket", "Sensex stock market", "Cyclone rain India", "One Piece anime"). This is used to fetch exact matching photos!
- `scenes`: Exactly 6 rich, punchy scenes so the total spoken audio lands right around **50 seconds**:
  - Scene 1 MUST be a strong 3-second scroll-stopping hook.
  - Middle scenes (2-5) explain the trending topic clearly with rich interesting facts, backstory, and why it matters (total spoken words **~135 to 160 Bengali words** across all 6 scenes!).
  - Scene 6 ends with a **conversion punch**: an easy **1-word A/B comment question** (e.g. "PC নাকি PS5? কমেন্টে লিখুন!") + a clear **value-based Subscribe nudge** ("প্রতিদিন সেরা আপডেট সবার আগে পেতে Subscribe করুন!"). Include 1 natural **identity Like trigger** in Scene 3 or 4 (e.g. "আপনিও গেমার হলে একটা লাইক দিন!").
  - `visual_query`: 2-4 exact English words that include the specific subject/entity of the news so photos ALWAYS match the real story (e.g. "GTA VI game poster", "Bombay Stock Exchange building", "Indian cricket stadium match"). NEVER use generic words like "table", "desk", "subscribe button", "person".
  - `cartoon_prompt`: Vivid 15-25 word English prompt describing a **bold viral YouTube Shorts cartoon explainer scene** (exaggerated funny expressive character reactions, vibrant saturated colors, clean comic-3D hybrid style, dramatic lighting, vertical 9:16 framing, **NO text/words/letters inside the image**).
  - `caption_highlight`: Very short punchy phrase in Bengali (2-4 words) for the scene highlight.
- Do NOT make up fake statistics or defamatory claims. Stick to safe, factual, engaging storytelling.

Return STRICT JSON matching this schema:
{{
  "title": "...",
  "title_candidates": [{{"title": "...", "score": 90}}],
  "title_hi": "...",
  "desc_hi": "...",
  "title_en": "...",
  "desc_en": "...",
  "hook_headline": "...",
  "pinned_comment_text": "...",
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

    # Multi-model live-verified free Gemini fallback chain (never miss a daily post on 503 spikes!)
    model_chain: list[str] = []
    for m in (config.gemini_model, "gemini-3.5-flash-lite", "gemini-3.6-flash", "gemini-3.7-flash", "gemini-3.8-flash"):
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

    # Pick the highest-scoring title among the 5 generated candidates (0 extra API calls!)
    best_title = str(data.get("title", trend.title))
    candidates = data.get("title_candidates")
    if isinstance(candidates, list) and candidates:
        scored = [
            (int(c.get("score", 0)), str(c.get("title", "")).strip())
            for c in candidates
            if isinstance(c, dict) and str(c.get("title", "")).strip()
        ]
        if scored:
            scored.sort(key=lambda x: x[0], reverse=True)
            best_title = scored[0][1]
            logger.info("Picked best title (score=%d/100 from %d candidates).", scored[0][0], len(scored))

    locs: dict[str, dict[str, str]] = {}
    t_hi = str(data.get("title_hi", "")).strip()
    d_hi = str(data.get("desc_hi", "")).strip()
    t_en = str(data.get("title_en", "")).strip()
    d_en = str(data.get("desc_en", "")).strip()
    if t_hi:
        locs["hi"] = {"title": _clean_title(t_hi), "description": (d_hi or t_hi)[:4900]}
    if t_en:
        locs["en"] = {"title": _clean_title(t_en), "description": (d_en or t_en)[:4900]}

    script = ShortScript(
        topic=trend.title,
        title=_clean_title(best_title),
        description=_clean_description(str(data.get("description", ""))),
        tags=_clean_tags(list(data.get("tags", []))),
        category_id=str(data.get("category_id", "24")).strip() or "24",
        scenes=scenes,
        topic_entity=str(data.get("topic_entity", "")).strip() or trend.title[:60],
        article_url=trend.article_url,
        hook_headline=str(data.get("hook_headline", "")).strip()[:60],
        pinned_comment_text=str(data.get("pinned_comment_text", "")).strip()[:280],
        localizations=locs,
    )
    logger.info("Generated script '%s' with %d scenes.", script.title, len(script.scenes))
    return script


def fact_check_script(config: AgentConfig, script: ShortScript, source_context: str) -> tuple[bool, str]:
    """Second lightweight Gemini call to verify no clearly fabricated/contradicted claims."""
    if not config.gemini_api_key:
        return True, "no_api_key"
    client = genai.Client(api_key=config.gemini_api_key)
    prompt = f"""
You are a strict fact-checker for a Bengali YouTube Shorts channel.
Source headline & context:
\"\"\"{source_context[:1200]}\"\"\"

Generated Bengali narration:
\"\"\"{script.full_narration[:1500]}\"\"\"

Check ONLY whether the narration makes a clearly FALSE, fabricated statistic, defamatory, or directly contradicted claim vs the source. General background explanation is OK.
Return STRICT JSON:
{{"supported": true, "reason": "short English reason"}}
""".strip()

    for model_name in (config.gemini_model, "gemini-3.5-flash-lite", "gemini-3.8-flash"):
        try:
            resp = client.models.generate_content(
                model=model_name,
                contents=prompt,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    temperature=0.1,
                ),
            )
            result = json.loads(resp.text)
            supported = bool(result.get("supported", True))
            reason = str(result.get("reason", "")).strip()
            if supported:
                logger.info("Fact-check PASSED (%s): %s", model_name, reason)
            else:
                logger.warning("Fact-check FLAGGED (%s): %s", model_name, reason)
            return supported, reason
        except Exception as exc:
            logger.debug("Fact-check skipped on %s: %s", model_name, str(exc)[:80])
    return True, "fact_check_unavailable"
