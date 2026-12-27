"""Nightly 12:00 AM IST Global + India Viral News Planner for Bangla Trendz (100% FREE).

Scans Google Trends (IN, BD, US, GB) + Google News (Top World, Top India, + all 10
universal 50/50 categories), selects the TOP 2 distinct, safe, high-engagement stories
with Gemini, and queues them into `data/daily_queue.json` (1 morning + 1 evening).
"""

from __future__ import annotations

import json
import logging
import random
import urllib.parse
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import feedparser
import requests
from google import genai
from google.genai import types

from agent.config import AgentConfig
from agent.history import TopicHistory
from agent.trend_analyzer import NEWS_CATEGORY_QUERIES, TrendCandidate, _fetch_google_trends

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-7s | %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("daily-planner")

IST = timezone(timedelta(hours=5, minutes=30))

EXTRA_GLOBAL_NEWS_FEEDS: list[tuple[str, str]] = [
    ("world_top", "https://news.google.com/rss/headlines/section/topic/WORLD?hl=en-IN&gl=IN&ceid=IN:en"),
    ("india_top", "https://news.google.com/rss/headlines/section/topic/NATION?hl=en-IN&gl=IN&ceid=IN:en"),
    ("science_top", "https://news.google.com/rss/headlines/section/topic/SCIENCE?hl=en-IN&gl=IN&ceid=IN:en"),
    ("tech_top", "https://news.google.com/rss/headlines/section/topic/TECHNOLOGY?hl=en-IN&gl=IN&ceid=IN:en"),
]


def _fetch_all_sources(config: AgentConfig) -> list[TrendCandidate]:
    raw: list[TrendCandidate] = []
    # 1. Live Google Trends across major countries worldwide (strictly excluding BD & PK!)
    raw.extend(_fetch_google_trends(["IN", "US", "GB", "JP", "KR", "DE", "FR", "AU", "CA", "BR"], max_per_region=4))

    headers = {"User-Agent": "Mozilla/5.0 (compatible; BanglaTrendzPlanner/1.0)"}

    # 2. Top World, India, Science & Tech RSS headlines
    for source, url in EXTRA_GLOBAL_NEWS_FEEDS:
        try:
            resp = requests.get(url, headers=headers, timeout=12)
            if resp.status_code != 200:
                continue
            feed = feedparser.parse(resp.text)
            for entry in feed.entries[:6]:
                title = (entry.get("title") or "").strip()
                if title:
                    raw.append(
                        TrendCandidate(
                            title=title[:140],
                            source=source,
                            region="GLOBAL" if source == "world_top" else "IN",
                            context=f"[{source}] Top breaking headline",
                            traffic="breaking",
                        )
                    )
        except Exception as exc:
            logger.debug("Skipped %s: %s", source, exc)

    # 3. All 10 universal 50/50 categories
    for category, query in NEWS_CATEGORY_QUERIES:
        url = f"https://news.google.com/rss/search?q={urllib.parse.quote(query)}&hl=en-IN&gl=IN&ceid=IN:en"
        try:
            resp = requests.get(url, headers=headers, timeout=12)
            if resp.status_code != 200:
                continue
            feed = feedparser.parse(resp.text)
            for entry in feed.entries[:3]:
                title = (entry.get("title") or "").strip()
                if title:
                    raw.append(
                        TrendCandidate(
                            title=title[:140],
                            source=f"news_{category}",
                            region="IN",
                            context=f"[{category}] Latest trend",
                            traffic="trending",
                        )
                    )
        except Exception as exc:
            logger.debug("Skipped %s: %s", category, exc)

    return raw


def _research_story(topic: str, client: genai.Client, gemini_model: str) -> dict[str, Any]:
    """Deep-research a selected TOP-2 story using 100% FREE Google News RSS + Wikipedia."""
    import re

    headers = {"User-Agent": "Mozilla/5.0 (compatible; BanglaTrendzPlanner/1.0)"}
    # Strip trailing publisher name (" - The Tribune")
    clean_title = re.sub(r"\s+[-–|]\s+[^-–|]{2,40}$", "", topic).strip()
    words = [w for w in re.findall(r"[A-Za-z0-9]+", clean_title) if len(w) > 2][:6]
    query = " ".join(words) or clean_title[:60]

    related_headlines: list[str] = []
    # 1. Free Google News RSS multi-source cross-check
    try:
        rss_url = f"https://news.google.com/rss/search?q={urllib.parse.quote(query)}&hl=en-IN&gl=IN&ceid=IN:en"
        resp = requests.get(rss_url, headers=headers, timeout=12)
        if resp.status_code == 200:
            feed = feedparser.parse(resp.text)
            for entry in feed.entries[:5]:
                ht = (entry.get("title") or "").strip()
                if ht and ht not in related_headlines:
                    related_headlines.append(ht[:160])
    except Exception as exc:
        logger.debug("Research RSS skipped for '%s': %s", query, exc)

    # 2. Free official Wikipedia summary + lead image check
    wiki_extract = ""
    wiki_image_url = ""
    try:
        search_url = "https://en.wikipedia.org/w/api.php"
        sr = requests.get(
            search_url,
            params={"action": "query", "list": "search", "srsearch": query, "srlimit": 1, "format": "json"},
            headers=headers,
            timeout=10,
        )
        if sr.status_code == 200:
            hits = sr.json().get("query", {}).get("search", [])
            if hits:
                wtitle = hits[0]["title"]
                sum_url = f"https://en.wikipedia.org/api/rest_v1/page/summary/{urllib.parse.quote(wtitle)}"
                wr = requests.get(sum_url, headers=headers, timeout=10)
                if wr.status_code == 200:
                    wdata = wr.json()
                    wiki_extract = str(wdata.get("extract", "")).strip()[:600]
                    wiki_image_url = str((wdata.get("thumbnail") or {}).get("source", "")).strip()
    except Exception as exc:
        logger.debug("Research Wikipedia skipped for '%s': %s", query, exc)

    # 3. Synthesize factual brief + 4 copyright-safe photo search queries via free Gemini
    research_brief = wiki_extract[:400]
    photo_queries = [query]
    prompt = (
        f"Topic: {topic}\n"
        f"Related headlines:\n- " + "\n- ".join(related_headlines[:5] or [topic]) + "\n"
        f"Wikipedia background: {wiki_extract[:500] or 'N/A'}\n\n"
        "Using ONLY the verified facts above (zero fabrication), return STRICT JSON:\n"
        '{"research_brief": "3-4 factual sentences in English summarizing key verified details, numbers, dates & why it matters", '
        '"photo_queries": ["4 short exact English visual search queries suitable for Wikipedia/Wikimedia Commons photos matching this exact story"]}'
    )
    for model_name in (gemini_model, "gemini-3.5-flash-lite", "gemini-3.6-flash", "gemini-3.8-flash"):
        try:
            r = client.models.generate_content(
                model=model_name,
                contents=prompt,
                config=types.GenerateContentConfig(response_mime_type="application/json", temperature=0.2),
            )
            parsed = json.loads(r.text)
            if parsed.get("research_brief"):
                research_brief = str(parsed["research_brief"]).strip()[:900]
            if isinstance(parsed.get("photo_queries"), list) and parsed["photo_queries"]:
                photo_queries = [str(q).strip()[:60] for q in parsed["photo_queries"][:4] if str(q).strip()]
            break
        except Exception as exc:
            logger.debug("Research synthesis busy on %s: %s", model_name, str(exc)[:60])

    return {
        "related_headlines": related_headlines[:5],
        "research_brief": research_brief,
        "photo_queries": photo_queries,
        "wiki_image_url": wiki_image_url,
    }


def run_nightly_plan() -> None:
    config = AgentConfig()
    config.ensure_dirs()
    history = TopicHistory(config.history_file)

    # Plan for the UPCOMING calendar day in IST
    now_ist = datetime.now(IST)
    target_date = (now_ist + timedelta(hours=2)).strftime("%Y-%m-%d")
    logger.info("Nightly planner scanning ALL World + India sources for %s...", target_date)

    raw = _fetch_all_sources(config)
    blocked_regions = ("bangladesh", "pakistan", "dhaka", "karachi", "lahore", "islamabad", "sheikh hasina", "মুহাম্মদ ইউনূস", "বাংলাদেশ", "পাকিস্তান")
    seen: set[str] = set()
    fresh: list[TrendCandidate] = []
    for c in raw:
        k = c.title.strip().lower()
        if any(b in k for b in blocked_regions):
            continue
        if k in seen or history.is_covered(c.title):
            continue
        seen.add(k)
        fresh.append(c)

    logger.info("Collected %d fresh unique candidates (from %d raw items).", len(fresh), len(raw))
    if len(fresh) < 2:
        logger.warning("Too few fresh candidates to build queue; keeping existing queue.")
        return

    random.shuffle(fresh)
    pool = fresh[:45]
    payload = [
        {"index": i, "title": c.title, "source": c.source, "region": c.region}
        for i, c in enumerate(pool)
    ]

    prompt = (
        "You are the Chief Viral Strategist for 'Bangla Trendz' (Bengali YouTube Shorts, India / West Bengal).\n"
        "From these live WORLD + INDIA headlines, pick the **TOP 2 BIGGEST, MOST VIRAL, DISTINCT** stories for tomorrow:\n"
        "- `morning_index`: The #1 biggest, highest-curiosity top viral news story.\n"
        "- `evening_index`: The #2 biggest viral news story (from a DIFFERENT category/topic than morning!).\n"
        "Rules:\n"
        "- NO gender filtering — just pick the strongest top news everyone will watch!\n"
        "- STRICTLY EXCLUDE any Bangladesh or Pakistan news.\n"
        "- Avoid graphic violence, hate speech, defamation, or partisan political fights.\n"
        "Return STRICT JSON ONLY:\n"
        '{"morning_index": 0, "morning_reason": "...", "evening_index": 1, "evening_reason": "..."}\n\n'
        f"Candidates:\n{json.dumps(payload, ensure_ascii=False, indent=2)}"
    )

    client = genai.Client(api_key=config.gemini_api_key)
    result: dict[str, Any] | None = None
    for model_name in (config.gemini_model, "gemini-3.5-flash-lite", "gemini-3.6-flash", "gemini-3.7-flash", "gemini-3.8-flash"):
        try:
            resp = client.models.generate_content(
                model=model_name,
                contents=prompt,
                config=types.GenerateContentConfig(response_mime_type="application/json", temperature=0.3),
            )
            result = json.loads(resp.text)
            logger.info("Planner selected TOP 2 via %s!", model_name)
            break
        except Exception as exc:
            logger.warning("Planner model %s busy: %s", model_name, str(exc)[:80])

    if not result:
        m_idx, e_idx = 0, 1
        m_reason, e_reason = "Fallback top candidate", "Fallback second candidate"
    else:
        m_idx = max(0, min(len(pool) - 1, int(result.get("morning_index", 0))))
        e_idx = max(0, min(len(pool) - 1, int(result.get("evening_index", 1))))
        if e_idx == m_idx:
            e_idx = (m_idx + 1) % len(pool)
        m_reason = str(result.get("morning_reason", "")).strip()
        e_reason = str(result.get("evening_reason", "")).strip()

    logger.info("Deep-researching selected TOP 2 stories (free RSS + Wikipedia + photo queries)...")
    m_research = _research_story(pool[m_idx].title, client, config.gemini_model)
    e_research = _research_story(pool[e_idx].title, client, config.gemini_model)

    queue = {
        "date": target_date,
        "generated_at_ist": now_ist.isoformat(),
        "candidates_scanned": len(raw),
        "morning": {
            "topic": pool[m_idx].title,
            "source": pool[m_idx].source,
            "region": pool[m_idx].region,
            "reason": m_reason,
            "research_brief": m_research["research_brief"],
            "related_headlines": m_research["related_headlines"],
            "photo_queries": m_research["photo_queries"],
            "wiki_image_url": m_research["wiki_image_url"],
            "posted": False,
        },
        "evening": {
            "topic": pool[e_idx].title,
            "source": pool[e_idx].source,
            "region": pool[e_idx].region,
            "reason": e_reason,
            "research_brief": e_research["research_brief"],
            "related_headlines": e_research["related_headlines"],
            "photo_queries": e_research["photo_queries"],
            "wiki_image_url": e_research["wiki_image_url"],
            "posted": False,
        },
    }

    q_path = config.data_dir / "daily_queue.json"
    q_path.write_text(json.dumps(queue, ensure_ascii=False, indent=2), encoding="utf-8")
    logger.info("Saved TOP 2 queue to %s:", q_path.name)
    logger.info("  MORNING: %s (%s)", queue["morning"]["topic"], queue["morning"]["source"])
    logger.info("  EVENING: %s (%s)", queue["evening"]["topic"], queue["evening"]["source"])


if __name__ == "__main__":
    run_nightly_plan()
