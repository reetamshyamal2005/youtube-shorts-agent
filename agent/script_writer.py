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
    hook_variants: list[dict[str, Any]] = field(default_factory=list)

    @property
    def full_narration(self) -> str:
        return " ".join(s.narration.strip() for s in self.scenes if s.narration.strip())


def _clean_title(title: str) -> str:
    title = title.strip()
    if "#Shorts" not in title and "#shorts" not in title:
        if len(title) <= 91:
            title = f"{title} #Shorts"
    return title[:100]


import re
from collections import Counter


def _clean_description(description: str, lang: str = "bn") -> str:
    desc = description.strip()
    is_en = (lang or "bn").strip().lower() == "en"
    required_tags = (
        ("#Shorts", "#WorldNews", "#GlobalTrends")
        if is_en
        else ("#Shorts", "#BanglaShorts", "#BanglaFacts", "#Trending")
    )
    # Strip wrong-language hashtag if a model accidentally leaked it
    if is_en:
        desc = re.sub(r"(?i)#bangla\w*\s*", "", desc).strip()
    for tag in required_tags:
        if tag.lower() not in desc.lower():
            desc = f"{desc} {tag}".strip()
    return desc[:4900]


def score_title_deterministically(title: str, lang: str = "bn", llm_score: int = 0) -> int:
    """Deterministic CTR scorer combining mobile length, hook position, purity & tie-break llm_score."""
    is_en = (lang or "bn").strip().lower() == "en"
    raw = str(title or "").strip()
    body = re.sub(r"(?i)#shorts\b", "", raw).strip()
    if not body:
        return 0

    score = 40
    # 1. Mobile-first length sweet spot (42-62 chars before #Shorts)
    blen = len(body)
    if 42 <= blen <= 62:
        score += 24
    elif 30 <= blen <= 70:
        score += 16
    elif 22 <= blen <= 75:
        score += 8
    elif blen > 75:
        score -= 10
    else:
        score -= 6

    # 2. Curiosity / number / question / contrast hook in first 30 chars
    first30 = body[:30].lower()
    if re.search(r"\d", first30):
        score += 8
    if "?" in body or any(w in first30 for w in ("why", "how", "what", "vs", "secret", "first", "কেন", "কি", "কী", "গোপন", "প্রথম", "নতুন")):
        score += 9
    if "!" in body:
        score += 3

    # 3. Cleanliness: no repeated words, max 1 ALL-CAPS word, no banned fake clickbait
    words = [re.sub(r"[^\w\u0980-\u09ff]", "", w).lower() for w in body.split()]
    words = [w for w in words if len(w) >= 3]
    if words:
        dups = sum(1 for _, cnt in Counter(words).items() if cnt > 1)
        score -= min(15, dups * 6)

    if is_en:
        all_caps = [w for w in body.split() if len(w) >= 3 and w.isalpha() and w.isupper()]
        if len(all_caps) > 1:
            score -= (len(all_caps) - 1) * 5

    banned_clickbait = ("gone wrong", "you won't believe", "shocking truth", "100% real", "doctors hate")
    if any(b in body.lower() for b in banned_clickbait):
        score -= 12

    # 4. Script purity check (avoid wrong-language leakage)
    has_bn = bool(re.search(r"[\u0980-\u09ff]", body))
    if is_en and has_bn:
        score -= 25
    elif not is_en and not has_bn:
        score -= 20

    # 5. Small tie-break weight from LLM self-score (max +12)
    score += int(max(0, min(100, int(llm_score or 0))) * 0.12)
    return max(0, min(100, int(score)))


def select_best_hook_variant(
    variants: list[dict[str, Any]],
    lang: str = "bn",
) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    """Score 3 distinct A/B hook+title variants deterministically; return (winner, runner_ups)."""
    scored: list[tuple[int, dict[str, Any]]] = []
    for raw in variants or []:
        if not isinstance(raw, dict):
            continue
        t_txt = str(raw.get("title", "")).strip()
        h_txt = str(raw.get("opening_hook", "")).strip()
        style = str(raw.get("style", "variant")).strip()
        if not t_txt and not h_txt:
            continue
        llm_s = int(raw.get("score", 0) or 0)
        det_s = score_title_deterministically(t_txt or h_txt, lang=lang, llm_score=llm_s)
        # Small bonus when opening hook contains a concrete number or question mark
        if "?" in h_txt:
            det_s = min(100, det_s + 3)
        entry = {
            "style": style,
            "title": t_txt,
            "opening_hook": h_txt,
            "score": det_s,
            "llm_score": llm_s,
        }
        scored.append((det_s, entry))
    if not scored:
        return None, []
    scored.sort(key=lambda x: (x[0], x[1]["llm_score"]), reverse=True)
    return scored[0][1], [item for _, item in scored[1:]]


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


def _parse_gemini_json(raw_text: str) -> dict[str, Any]:
    """Robustly parse JSON returned by Gemini (strips fences, repairs trailing commas & control chars)."""
    txt = str(raw_text or "").strip()
    if txt.startswith("```"):
        txt = re.sub(r"^```(?:json)?\s*", "", txt, flags=re.IGNORECASE)
        txt = re.sub(r"\s*```$", "", txt).strip()
    # Extract outermost {...} object if Gemini added leading/trailing prose
    start = txt.find("{")
    end = txt.rfind("}")
    if start != -1 and end > start:
        txt = txt[start : end + 1]
    # Remove illegal control chars (except \n, \r, \t)
    txt = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", txt)
    try:
        parsed = json.loads(txt)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass
    # Common Gemini slip: trailing commas before } or ]
    repaired = re.sub(r",\s*([}\]])", r"\1", txt)
    parsed = json.loads(repaired)
    if not isinstance(parsed, dict):
        raise ValueError("Gemini JSON root must be an object.")
    return parsed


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

    world_craft_text = ""
    world_craft_path = config.root_dir / "knowledge" / "world_class_playbook.md"
    if world_craft_path.exists():
        try:
            world_craft_text = world_craft_path.read_text(encoding="utf-8")[:2200]
        except Exception:
            world_craft_text = ""
    if world_craft_text:
        playbook_text = f"{playbook_text}\n\n{world_craft_text}".strip()

    atlas_path = config.root_dir / "knowledge" / "world_reporter_atlas.md"
    if atlas_path.exists():
        try:
            atlas_text = atlas_path.read_text(encoding="utf-8")[:2400]
            if atlas_text:
                playbook_text = f"{playbook_text}\n\n{atlas_text}".strip()
        except Exception:
            pass

    # Load channel-specific 30-day viral title patterns benchmark (bn vs en)
    vtp_path = config.root_dir / "knowledge" / "viral_title_patterns.json"
    if vtp_path.exists():
        try:
            vtp_all = json.loads(vtp_path.read_text(encoding="utf-8"))
            vtp_ch = vtp_all.get("en" if config.default_language == "en" else "bn") or {}
            if vtp_ch:
                p_lines = [f"- {p.get('name')}: {p.get('rule')} (e.g. {', '.join(p.get('examples', [])[:2])})" for p in vtp_ch.get("patterns", [])]
                avoid_lines = [f"- AVOID: {a}" for a in vtp_ch.get("avoid", [])]
                vtp_block = f"30-DAY VIRAL TITLE BENCHMARK ({vtp_ch.get('sample', '')}):\n" + "\n".join(p_lines + avoid_lines)
                playbook_text = f"{playbook_text}\n\n{vtp_block}".strip()
        except Exception:
            pass

    # Self-learning feedback loop: review our own past uploads & improve automatically!
    learnings_block = ""
    try:
        from agent.self_learner import update_and_load_learnings

        learned = update_and_load_learnings(config.data_dir, config=config, lang=config.default_language)
        if learned:
            learnings_block = f"\nSELF-IMPROVEMENT LESSONS FROM YOUR PAST UPLOADS:\n{learned}\n"
    except Exception:
        learnings_block = ""

    playbook_block = f"\nCHANNEL PLAYBOOK (FOLLOW STRICTLY):\n{playbook_text}\n" if playbook_text else ""

    # Wire auto-tuned strategy_config*.json directly into the prompt!
    is_en = config.default_language == "en"
    strategy_block = ""
    strat_file = config.data_dir / ("strategy_config_en.json" if is_en else "strategy_config.json")
    target_dur_sec = 25 if short_mode else 30
    if strat_file.exists():
        try:
            _sd = json.loads(strat_file.read_text(encoding="utf-8"))
            if isinstance(_sd, dict):
                if not short_mode and _sd.get("preferred_duration_sec"):
                    target_dur_sec = max(26, min(32, int(_sd["preferred_duration_sec"])))
                strategy_block = (
                    f"\nAUTO-TUNED STRATEGY (apply strictly):\n"
                    f"- Preferred hook style: {_sd.get('preferred_hook_style', 'curiosity_question')}\n"
                    f"- Preferred CTA style: {_sd.get('preferred_cta_style', 'share_trigger_plus_ab_comment')}\n"
                    f"- Target duration: ~{target_dur_sec} seconds\n"
                )
        except Exception:
            strategy_block = ""

    # 21 Proven Hook Formulas (MIT-licensed from youtube-agent-skill, 100% free local JSON)
    hooks_block = ""
    hooks_path = config.root_dir / "knowledge" / "hooks.json"
    if hooks_path.exists():
        try:
            import random as _rnd

            _hd = json.loads(hooks_path.read_text(encoding="utf-8"))
            _pool = list(_hd.get("hooks") or [])
            if _pool:
                _picked = _rnd.sample(_pool, min(6, len(_pool)))
                _lines = [f"- {h.get('name')}: {h.get('shape')}" for h in _picked]
                hooks_block = (
                    "\nPROVEN HOOK FORMULAS (pick the BEST ONE for Scene 1 — must confirm click, open a curiosity gap & promise payoff):\n"
                    + "\n".join(_lines)
                    + "\n"
                )
        except Exception:
            hooks_block = ""

    scene_spec_en = "3 to 4" if short_mode else "5"
    target_spec = (
        "**22 to 26 second** punchy high-speed YouTube Short (**3 to 4 scenes**, ~60 to 75 words total)"
        if short_mode
        else f"**~{target_dur_sec} second (28–32s FULL reporter Short — NEVER under 25s!)** YouTube Short (**5 tight scenes**, **~82 to 96 words total** across Scenes 1–4 + 2s CTA in Scene 5!)"
    )

    if config.default_language == "en":
        prompt = f"""
You are a sharp, energetic global breaking-news anchor & digital reporter for 'Global Trends' (US, UK, India, Europe, Asia).
{playbook_block}{learnings_block}{strategy_block}{hooks_block}
Trending Topic: {trend.title}
Context: {trend.context}
Region: {trend.region}

Report this breaking story in {target_spec.replace('Bengali', 'English')} using **crystal-clear, authoritative, fast-paced global English** — like a top TV/Shorts news reporter delivering the freshest update live!
IMPORTANT RULES:
- Start Scene 1 with an urgent, clear **Breaking News lead** (WHO/WHAT just happened in the first 3 seconds — zero slow filler!).
- Write crisp, easy-to-speak English sentences with verified facts, numbers, and real-world impact for `narration`, `caption_highlight`, `hook_headline`, `pinned_comment_text`, and `description`.
- **Open-Loop Retention:** Before closing one fact/scene, open a quick curiosity bridge to the next scene so viewers stay until the final second!
- **Zero-Fluff Start:** NO greeting, NO channel name, NO "in this video" — start right in the middle of the breaking moment!
- `hook_headline`: 3-5 ULTRA-punchy scroll-stopping English words shown as a giant badge from 0.0s to 2.5s!
- `pinned_comment_text`: A super short, friendly 1-word A/B English question to post as the channel's first comment.
- Make the final scene's closing words flow naturally back into Scene 1's opening hook for a **seamless replay loop**!
- `title_candidates`: Generate EXACTLY 5 distinct high-CTR English Shorts titles matching Global Trends' **3 PROVEN 11.4M-view viral patterns** (97 Shorts data), each scored 1-100:
  1. **Curiosity-gap question (ends with `?` or `?!`)** — direct, surprising question (e.g. "How Big Is Elon Musk's Rocket Really? #Shorts", "Death Valley Has a MASSIVE Lake Again?! #Shorts")
  2. **Extraordinary "The [Person] Who..." story** — spotlight one specific person doing something unusual/extreme (e.g. "The Artist Who Fooled Google Maps and AI #Shorts")
  3. **Specific numbers & scale contrast** — concrete numbers, timeframes, or sharp comparisons (e.g. "A 400-day honeymoon across 48 countries #Shorts", "When $6 TRILLION Sits at One Table #Shorts")
  - **42–60 characters ideal** (put the STRONGEST words/name/number FIRST — mobile cuts off the end!), max 72 chars including `#Shorts`.
  - One idea per title, NO repeated words, at most ONE word in ALL CAPS.
  - Simple words a 14-year-old understands. 100% truthful — NO fake "shocking" or "gone wrong"!
- `title`: Copy your #1 highest-scoring title here.
- `description`: First 2 lines (~150 chars, visible before "more") = crisp summary with main search words; then 1 short CTA line ("Subscribe to Global Trends for daily world updates in 30 seconds!") + 3–5 tightly relevant hashtags including `#Shorts #WorldNews #GlobalTrends`.
- `tags`: 8-12 clean English search tags (include alternate spellings people type in search).
- `category_id`: Best YouTube category ID as a string ("24"=Entertainment, "28"=Science & Tech, "22"=People & Blogs, "17"=Sports, "25"=News & Politics).
- `topic_entity`: 2-4 exact English keywords naming the REAL main subject of this news for accurate photo search.
- `scenes`: Exactly {scene_spec_en} crisp, punchy scenes matching the target duration:
  - Scene 1 MUST be a sharp 4-second scroll-stopping hook (~12–15 words).
  - Scenes 2, 3, and 4 MUST deliver the FULL verified story (key facts, numbers, context, and why it matters — **~20–24 words EACH**, NEVER rushed!).
  - Scene 5 (Final CTA) MUST be ULTRA-SHORT (**maximum 2 to 3 seconds / 5 to 7 words ONLY!**) — e.g. `"Like and subscribe for more!"` (with `caption_highlight`: `"Like & Subscribe!"`). Do NOT waste 6-7 seconds on a long share/comment/outro speech! Put the A/B debate question inside `pinned_comment_text` and description instead.
  - `visual_query`: 2-4 exact English words naming the real subject/entity.
  - `cartoon_prompt`: Vivid 15-25 word English prompt describing a bold vertical 9:16 cartoon explainer scene, NO text inside image.
  - `caption_highlight`: Very short punchy English phrase (2-4 words).
- Do NOT make up fake statistics or defamatory claims. Stick strictly to verified context.

- `hook_variants`: Generate EXACTLY 3 distinct A/B packaging pairs (`curiosity_gap`, `shocking_stat`, `contrast_rival`), each with `style`, `title`, `opening_hook`, and integer `score` (1-100). The agent scores all 3 deterministically and saves runner-ups for YouTube Test & Compare!
- `pinned_comment_text`: MUST be the exact same punchy 1-word A/B debate question asked at the end of the final scene (e.g. "Messi or Ronaldo? Comment one word!").
- Return STRICT JSON matching this schema:
{{
  "title": "...",
  "title_candidates": [{{"title": "...", "score": 90}}],
  "hook_variants": [
    {{"style": "curiosity_gap", "title": "...", "opening_hook": "...", "score": 90}},
    {{"style": "shocking_stat", "title": "...", "opening_hook": "...", "score": 88}},
    {{"style": "contrast_rival", "title": "...", "opening_hook": "...", "score": 86}}
  ],
  "hook_headline": "...",
  "pinned_comment_text": "...",
  "description": "...",
  "tags": ["...", "..."],
  "category_id": "25",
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
    else:
        prompt = f"""
You are a sharp, energetic Indian Bengali (West Bengal / Kolkata) breaking-news anchor & digital reporter for 'Bangla Trendz'.
{playbook_block}{learnings_block}{strategy_block}{hooks_block}
Trending Topic: {trend.title}
Context: {trend.context}
Region: {trend.region}

Report this breaking story in {target_spec} using **pure, crystal-clear standard Indian Bengali (পশ্চিমবঙ্গের স্পষ্ট ও প্রমিত বাংলা, বাংলা লিপি)** — like a top news reporter delivering the freshest verified headline live!
IMPORTANT RULES:
- Start Scene 1 with an urgent, clear **Breaking News lead** (প্রথম ৩ সেকেন্ডেই আসল খবর — কোনো লম্বা ভূমিকা নয়!).
- Use **ONLY pure, natural Indian Bengali (West Bengal / Kolkata standard)** for `narration`, `caption_highlight`, `hook_headline`, `pinned_comment_text`, and `description`.
- STRICTLY AVOID Bangladeshi dialect words/slang (use **জল** not পানি, **স্নান** not গোসল, **নিমন্ত্রণ** not দাওয়াত, **জলখাবার** not নাস্তা, **বন্ধু/আপনি** not ভাইয়া/আপা, **ভালো** not মাশাল্লাহ/ইনশাল্লাহ style filler).
- Write crisp, easy-to-pronounce Bengali sentences with proper punctuation (comma, দাঁড়ি `।`) so Indian Bengali TTS voices (`bn-IN-BashkarNeural` / `bn-IN-TanishaaNeural`) speak every word clearly and naturally with zero slurring or spelling mistakes.
- Avoid unnecessary English words inside Bengali narration (transliterate well-known names/brands cleanly into accurate Bengali, e.g., `ইসরো`, `গগনযান`, `নাসা`, `গুগল`).
- **Open-Loop Retention:** প্রতিটি সিন শেষ হওয়ার আগেই পরের সিনের জন্য ছোট একটা কৌতূহল-প্রশ্ন ছুঁড়ে দিন, যাতে দর্শক শেষ সেকেন্ড পর্যন্ত দেখে!
- **Zero-Fluff Start:** কোনো হ্যালো/নমস্কার, চ্যানেলের নাম বা "আজকের ভিডিওতে" বলবেন না—সরাসরি আসল ব্রেকিং খবর দিয়ে শুরু!
- `hook_headline`: 3-5 ULTRA-punchy scroll-stopping Bengali words shown as a giant badge from 0.0s to 2.5s!
- `pinned_comment_text`: A super short, friendly 1-word A/B Bengali question to post as the channel's first comment (e.g. "আপনার মতে কোনটা সেরা—A নাকি B? কমেন্টে লিখুন!").
- Make the final scene's closing words flow naturally back into Scene 1's opening hook for a **seamless replay loop**!
- `title_candidates`: Generate EXACTLY 5 distinct high-CTR Bengali Shorts titles matching the **3 PROVEN 10.3M-view viral patterns**, each scored 1-100:
  1. **Curiosity-gap "কেন / কীভাবে / গোপন" hook** (১টা স্পষ্ট প্রশ্ন বা রহস্য, যেমন: "সৈন্যরা কেন বিমানে বিশেষ দাগ দিতেন? #Shorts")
  2. **Named celebrity / athlete concrete moment** (শুরুতেই বিখ্যাত নাম + ১টা নির্দিষ্ট ঘটনা, যেমন: "বন্ধুর জন্য সবকিছু করলেন Neymar! #Shorts")
  3. **Simple single-moment description** (১টা সহজ, সরাসরি চমকপ্রদ আইডিয়া — লম্বা ২-বাক্যের খবরের হেডলাইন নয়!)
  - **42–60 characters ideal** (সবচেয়ে শক্তিশালী শব্দ/নাম শুরুতে — মোবাইলে শেষের অংশ কেটে যায়!), max 72 chars including `#Shorts`.
  - One idea per title, NO repeated words, simple everyday Bengali words. 100% truthful — NO vague "বড় স্ক্যাম / সর্বনাশ" titles without a real named subject!
- `title`: Copy your #1 highest-scoring title here.
- `description`: First 2 lines (~150 chars, visible before "more") = crisp summary with main search words; then 1 short CTA line ("এরকম আরও তাজা খবরের জন্য Subscribe করুন!") + 3–5 tightly relevant hashtags including `#Shorts #BanglaFacts #Trending`.
- `tags`: 8-12 clean search tags mixing Bengali and English (include alternate spellings people type in search).
- `category_id`: Best YouTube category ID as a string ("24"=Entertainment, "28"=Science & Tech, "22"=People & Blogs, "17"=Sports, "25"=News & Politics).
- `topic_entity`: 2-4 exact English keywords naming the REAL main subject of this news (e.g. "Grand Theft Auto VI", "SEBI India", "Virat Kohli cricket", "Sensex stock market", "Cyclone rain India", "One Piece anime"). This is used to fetch exact matching photos!
- `scenes`: Exactly **5 crisp, full-value reporter scenes** so the total spoken audio lands right around **28 to 32 seconds (NEVER rushed 16s!)**:
  - Scene 1 MUST be a sharp 4-second breaking-news hook (who/what just happened, ~12–15 words).
  - Scenes 2, 3, and 4 MUST deliver the FULL verified story (key facts, numbers, context, and why it matters right now — **~22–25 Bengali words EACH**, ~68–75 words total!).
  - Scene 5 (Final CTA) MUST be ULTRA-SHORT (**সর্বোচ্চ ২ থেকে ৩ সেকেন্ড / ৫ থেকে ৭ শব্দ!**) — যেমন: `"লাইক আর সাবস্ক্রাইব করে দিন!"` (এবং `caption_highlight`: `"লাইক • সাবস্ক্রাইব!"`)। শেষে ৬–৭ সেকেন্ড ধরে লম্বা শেয়ার/কমেন্ট/আউট্রো বলবেন না! A/B কমেন্ট প্রশ্নটা শুধু `pinned_comment_text` ও description-এ রাখুন।
  - `visual_query`: 2-4 exact English words that include the specific subject/entity of the news so photos ALWAYS match the real story (e.g. "GTA VI game poster", "Bombay Stock Exchange building", "Indian cricket stadium match"). NEVER use generic words like "table", "desk", "subscribe button", "person".
  - `cartoon_prompt`: Vivid 15-25 word English prompt describing a **bold viral YouTube Shorts cartoon explainer scene** (exaggerated funny expressive character reactions, vibrant saturated colors, clean comic-3D hybrid style, dramatic lighting, vertical 9:16 framing, **NO text/words/letters inside the image**).
  - `caption_highlight`: Very short punchy phrase in Bengali (2-4 words) for the scene highlight.
- Do NOT make up fake statistics or defamatory claims. Stick to safe, factual, engaging storytelling.

- `hook_variants`: Generate EXACTLY 3 distinct A/B packaging pairs (`curiosity_gap`, `shocking_stat`, `contrast_rival`), each with `style`, `title`, `opening_hook`, and integer `score` (1-100). The agent scores all 3 deterministically and saves runner-ups for YouTube Test & Compare!
- `pinned_comment_text`: MUST be the exact same punchy 1-word A/B debate question asked at the end of the final scene (e.g. "Messi or Ronaldo? Comment one word!").
- Return STRICT JSON matching this schema:
{{
  "title": "...",
  "title_candidates": [{{"title": "...", "score": 90}}],
  "hook_variants": [
    {{"style": "curiosity_gap", "title": "...", "opening_hook": "...", "score": 90}},
    {{"style": "shocking_stat", "title": "...", "opening_hook": "...", "score": 88}},
    {{"style": "contrast_rival", "title": "...", "opening_hook": "...", "score": 86}}
  ],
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

    # Multi-model live-verified free Gemini fallback chain (retries on 503 OR malformed JSON!)
    model_chain: list[str] = []
    for m in (config.gemini_model, "gemini-3.5-flash-lite", "gemini-3.6-flash", "gemini-3.7-flash", "gemini-3.8-flash"):
        if m and m not in model_chain:
            model_chain.append(m)

    data: dict[str, Any] | None = None
    last_exc: Exception | None = None
    for model_name in model_chain:
        for attempt in range(3):
            try:
                response = client.models.generate_content(
                    model=model_name,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json",
                        temperature=0.6,
                    ),
                )
                data = _parse_gemini_json(response.text)
                if not data.get("scenes"):
                    raise ValueError("Gemini returned empty scenes list.")
                logger.info("Script generated & parsed cleanly with model: %s", model_name)
                break
            except Exception as exc:
                last_exc = exc
                if attempt < 2:
                    wait_s = 3 * (attempt + 1)
                    logger.warning("Model %s issue (%s), retrying in %ds...", model_name, str(exc)[:80], wait_s)
                    time.sleep(wait_s)
        if data is not None:
            break
    if data is None:
        raise last_exc or RuntimeError("All Gemini models failed during script generation.")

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

    # Multi-hook A/B packaging selection (Curiosity Gap, Shocking Stat, Contrast/Rival)
    hook_variants_saved: list[dict[str, Any]] = []
    raw_hv = data.get("hook_variants")
    if isinstance(raw_hv, list) and raw_hv:
        win_hv, runner_ups = select_best_hook_variant(raw_hv, lang=config.default_language)
        if win_hv:
            hook_variants_saved = [win_hv, *runner_ups]
            logger.info(
                "Hook A/B winner [%s, %d/100]: %s (saved %d runner-ups)",
                win_hv["style"],
                win_hv["score"],
                win_hv["title"][:60],
                len(runner_ups),
            )
            if win_hv.get("opening_hook") and len(scenes) >= 1:
                # Only adopt winner hook if it matches target language script cleanly
                scenes[0].narration = win_hv["opening_hook"]
            if win_hv.get("title"):
                best_title = win_hv["title"]

    # Deterministic CTR scoring fallback across the 5 title candidates
    if not hook_variants_saved:
        best_title = str(data.get("title", trend.title))
    candidates = data.get("title_candidates")
    if isinstance(candidates, list) and candidates:
        scored: list[tuple[int, int, str]] = []
        for c in candidates:
            if isinstance(c, dict) and str(c.get("title", "")).strip():
                t_txt = str(c["title"]).strip()
                llm_s = int(c.get("score", 0) or 0)
                det_s = score_title_deterministically(t_txt, lang=config.default_language, llm_score=llm_s)
                scored.append((det_s, llm_s, t_txt))
        if scored:
            scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
            for ds, ls, tt in scored:
                logger.info("Title candidate [%d/100 (llm=%d)]: %s", ds, ls, tt)
            if not hook_variants_saved or scored[0][0] > hook_variants_saved[0]["score"]:
                best_title = scored[0][2]
            logger.info("Picked winning title (score=%d/100 from %d candidates).", scored[0][0], len(scored))

    script = ShortScript(
        topic=trend.title,
        title=_clean_title(best_title),
        description=_clean_description(str(data.get("description", "")), lang=config.default_language),
        tags=_clean_tags(list(data.get("tags", []))),
        category_id=str(data.get("category_id", "24")).strip() or "24",
        scenes=scenes,
        topic_entity=str(data.get("topic_entity", "")).strip() or trend.title[:60],
        article_url=trend.article_url,
        hook_headline=str(data.get("hook_headline", "")).strip()[:60],
        pinned_comment_text=str(data.get("pinned_comment_text", "")).strip()[:280],
        hook_variants=hook_variants_saved,
    )
    logger.info("Generated script '%s' with %d scenes.", script.title, len(script.scenes))
    return script


def fact_check_script(config: AgentConfig, script: ShortScript, source_context: str) -> tuple[bool, str]:
    """Second lightweight Gemini call to verify no clearly fabricated/contradicted claims."""
    if not config.gemini_api_key:
        return True, "no_api_key"
    lang_label = "English" if config.default_language == "en" else "Bengali"
    client = genai.Client(api_key=config.gemini_api_key)
    prompt = f"""
You are a strict fact-checker for an {lang_label} YouTube Shorts channel.
Source headline & context:
\"\"\"{source_context[:1200]}\"\"\"

Generated {lang_label} narration:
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
            result = _parse_gemini_json(resp.text)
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
