"""Discovers live trending topics from Google Trends RSS and YouTube Trending API."""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass
from datetime import date
from typing import Any

import feedparser
import requests
from google import genai
from google.genai import types

from agent.config import AgentConfig
from agent.history import TopicHistory

logger = logging.getLogger(__name__)


@dataclass
class TrendCandidate:
    title: str
    source: str
    region: str
    context: str = ""
    traffic: str = ""
    article_url: str = ""


def _fetch_google_trends(regions: list[str], max_per_region: int = 12) -> list[TrendCandidate]:
    """Fetch free real-time trending searches via Google Trends RSS (no API key required)."""
    candidates: list[TrendCandidate] = []
    headers = {"User-Agent": "Mozilla/5.0 (compatible; YouTubeShortsAgent/1.0)"}

    for region in regions:
        url = f"https://trends.google.com/trending/rss?geo={region}"
        try:
            resp = requests.get(url, headers=headers, timeout=15)
            if resp.status_code != 200:
                logger.warning("Google Trends RSS (%s) returned HTTP %s", region, resp.status_code)
                continue
            feed = feedparser.parse(resp.text)
            for entry in feed.entries[:max_per_region]:
                title = (entry.get("title") or "").strip()
                if not title:
                    continue
                traffic = str(entry.get("ht_approx_traffic") or "")
                news_title = ""
                if entry.get("ht_news_item_title"):
                    news_title = str(entry.get("ht_news_item_title"))
                elif entry.get("summary"):
                    news_title = str(entry.get("summary"))[:180]
                article_url = str(entry.get("ht_news_item_url") or "").strip()
                candidates.append(
                    TrendCandidate(
                        title=title,
                        source="google_trends",
                        region=region,
                        context=news_title,
                        traffic=traffic,
                        article_url=article_url,
                    )
                )
        except Exception as exc:
            logger.warning("Failed to fetch Google Trends for %s: %s", region, exc)

    return candidates


def _fetch_youtube_trending(api_key: str, regions: list[str], max_per_region: int = 10) -> list[TrendCandidate]:
    """Fetch free YouTube Data API v3 mostPopular videos (costs only 1 quota unit per region)."""
    if not api_key:
        return []

    candidates: list[TrendCandidate] = []
    endpoint = "https://www.googleapis.com/youtube/v3/videos"

    for region in regions:
        params = {
            "part": "snippet,statistics",
            "chart": "mostPopular",
            "regionCode": region,
            "maxResults": max_per_region,
            "key": api_key,
        }
        try:
            resp = requests.get(endpoint, params=params, timeout=15)
            if resp.status_code != 200:
                logger.warning("YouTube Trending (%s) returned HTTP %s", region, resp.status_code)
                continue
            data = resp.json()
            for item in data.get("items", []):
                snippet = item.get("snippet", {})
                stats = item.get("statistics", {})
                title = (snippet.get("title") or "").strip()
                if not title:
                    continue
                views = stats.get("viewCount", "")
                channel = snippet.get("channelTitle", "")
                context = f"Trending YouTube video by {channel} ({views} views)"
                candidates.append(
                    TrendCandidate(
                        title=title,
                        source="youtube_trending",
                        region=region,
                        context=context,
                        traffic=f"{views} views" if views else "",
                    )
                )
        except Exception as exc:
            logger.warning("Failed to fetch YouTube Trending for %s: %s", region, exc)

    return candidates


# 100% FREE live social media & news topic feeds (no API keys required)
SOCIAL_CATEGORY_SUBREDDITS: list[tuple[str, str]] = [
    ("gaming", "gaming"),
    ("sports", "cricket"),
    ("sports", "sports"),
    ("sharemarket", "IndianStockMarket"),
    ("weather", "weather"),
    ("nature", "nature"),
    ("tech", "technology"),
    ("plants", "plants"),
    ("anime", "anime"),
]

NEWS_CATEGORY_QUERIES: list[tuple[str, str]] = [
    ("space_science", "ISRO NASA SpaceX space science discovery"),
    ("psychology_facts", "amazing human psychology brain facts discovery"),
    ("nature_wildlife", "amazing nature wildlife rare animal discovery"),
    ("tech_ai", "AI technology smartphone gadget launch news"),
    ("weather_earth", "rare weather cyclone earthquake earth science"),
    ("plants_health", "amazing plants nature facts gardening"),
    ("anime", "anime trending movie release news"),
    ("sports", "cricket football chess F1 sports milestone news"),
    ("gaming", "popular gaming esports GTA Minecraft Valorant news"),
    ("money_facts", "stock market gold silver economy finance news"),
    ("movies_ott", "movie trailer box office OTT web series trending"),
    ("music_celebs", "music concert celebrity viral pop culture news"),
    ("health_medicine", "health medical breakthrough sleep nutrition study"),
    ("history_mystery", "ancient history archaeology unsolved mystery discovery"),
    ("cars_ev_aviation", "electric car EV superbike aviation flight innovation"),
    ("engineering_infra", "mega engineering bullet train bridge architecture world"),
    ("travel_places", "travel hidden destination tourism record wonder"),
    ("education_jobs", "education exam scholarship career tech jobs news"),
    ("food_lifestyle", "food science nutrition lifestyle viral trend"),
    ("world_records", "Guinness World Record extraordinary human story"),
]

# Gaming-only focus ended per user request -> MAX broad Male+Female viral growth mode!
GAMING_FOCUS_UNTIL = date(2020, 1, 1)
GAMING_FOCUS_QUERIES: list[tuple[str, str]] = []


def _is_gaming_focus_active() -> bool:
    return date.today() <= GAMING_FOCUS_UNTIL


def _fetch_reddit_trends(max_per_sub: int = 3) -> list[TrendCandidate]:
    """Fetch free live hot posts from Reddit across gaming, sports, finance, weather, nature, tech, plants & anime."""
    candidates: list[TrendCandidate] = []
    headers = {"User-Agent": "BengaliYouTubeShortsAgent/1.0 (free-trend-reader)"}

    for category, subreddit in SOCIAL_CATEGORY_SUBREDDITS:
        url = f"https://www.reddit.com/r/{subreddit}/hot.json?limit={max_per_sub + 2}"
        try:
            resp = requests.get(url, headers=headers, timeout=10)
            if resp.status_code != 200:
                continue
            children = resp.json().get("data", {}).get("children", [])
            added = 0
            for child in children:
                data = child.get("data", {})
                if data.get("stickied") or data.get("over_18"):
                    continue
                title = (data.get("title") or "").strip()
                if not title or len(title) < 12:
                    continue
                score = int(data.get("score") or 0)
                candidates.append(
                    TrendCandidate(
                        title=title[:120],
                        source=f"reddit_{category}",
                        region="GLOBAL",
                        context=f"[{category}] r/{subreddit} hot post ({score} upvotes)",
                        traffic=f"{score} upvotes",
                    )
                )
                added += 1
                if added >= max_per_sub:
                    break
        except Exception as exc:
            logger.debug("Reddit fetch skipped for r/%s: %s", subreddit, exc)

    return candidates


def _fetch_google_news_categories(
    max_per_cat: int = 2,
    queries: list[tuple[str, str]] | None = None,
) -> list[TrendCandidate]:
    """Fetch free live Google News RSS headlines across active categories."""
    import urllib.parse

    candidates: list[TrendCandidate] = []
    headers = {"User-Agent": "Mozilla/5.0 (compatible; YouTubeShortsAgent/1.0)"}

    for category, query in (queries or NEWS_CATEGORY_QUERIES):
        encoded = urllib.parse.quote(f"{query} when:1d")
        url = f"https://news.google.com/rss/search?q={encoded}&hl=en-IN&gl=IN&ceid=IN:en"
        try:
            resp = requests.get(url, headers=headers, timeout=10)
            if resp.status_code != 200:
                continue
            feed = feedparser.parse(resp.text)
            added = 0
            for entry in feed.entries[: max(max_per_cat * 4, 10)]:
                if added >= max_per_cat:
                    break
                pub = entry.get("published_parsed") or entry.get("updated_parsed")
                if not pub:
                    continue
                try:
                    from datetime import datetime, timezone

                    pub_dt = datetime(*pub[:6], tzinfo=timezone.utc)
                    age_h = (datetime.now(timezone.utc) - pub_dt).total_seconds() / 3600.0
                    if age_h < -2.0 or age_h > 24.0:
                        continue
                except Exception:
                    continue
                title = (entry.get("title") or "").strip()
                if not title:
                    continue
                article_url = str(entry.get("link") or "").strip()
                candidates.append(
                    TrendCandidate(
                        title=title[:140],
                        source=f"news_{category}",
                        region="IN",
                        context=f"[{category}] Published {max(0.1, age_h):.1f}h ago",
                        traffic=f"{max(0.1, age_h):.1f}h",
                        article_url=article_url,
                    )
                )
                added += 1
        except Exception as exc:
            logger.debug("Google News fetch skipped for %s: %s", category, exc)

    def _news_age(cand: TrendCandidate) -> float:
        t = str(cand.traffic or "").strip().lower()
        if t.endswith("h"):
            try:
                return float(t[:-1])
            except Exception:
                pass
        return 24.0

    candidates.sort(key=_news_age)
    return candidates


def _recent_sources(history: TopicHistory, limit: int = 4) -> list[str]:
    return [str(e.get("source", "")) for e in history.entries[-limit:] if e.get("source")]


def _pick_best_with_gemini(
    config: AgentConfig,
    candidates: list[TrendCandidate],
    recent_sources: list[str] | None = None,
) -> TrendCandidate:
    """Use Gemini (free tier) to select the most viral & safe Bengali Shorts topic."""
    if not config.gemini_api_key:
        logger.info("No GEMINI_API_KEY set; picking the first uncovered trend.")
        return candidates[0]

    client = genai.Client(api_key=config.gemini_api_key)
    # Keep newest-first ordering (NO random shuffle!) so freshest headlines always reach Gemini first
    pool = list(candidates)[:30]

    items_payload = [
        {
            "index": idx,
            "title": c.title,
            "source": c.source,
            "region": c.region,
            "traffic": c.traffic,
            "context": c.context[:180],
        }
        for idx, c in enumerate(pool)
    ]

    avoid_note = ""
    if recent_sources:
        avoid_note = (
            f"Recent uploads came from these categories/sources (try to pick a DIFFERENT category for variety!): "
            f"{', '.join(recent_sources)}\n"
        )

    if _is_gaming_focus_active():
        focus_line = (
            "SPECIAL 7-DAY FOCUS: Pick ONLY the SINGLE most viral, exciting **WORLD GAMING** topic "
            "(PlayStation, Xbox, Nintendo, Steam, PC indie hits, Valorant, CS2, Minecraft, Fortnite, BGMI, Free Fire, "
            "Call of Duty, esports tournaments, gaming hardware, world records). "
            "IMPORTANT: Do NOT pick GTA VI / GTA 6 because we already covered it recently!\n"
        )
    else:
        focus_line = (
            "3. Pick the SINGLE BIGGEST, most viral top news story across World & India "
            "(no gender filtering — just pure top viral interest!). STRICTLY EXCLUDE Bangladesh & Pakistan news.\n"
        )

    prompt = (
        "You are a viral YouTube Shorts strategist for a Bengali-speaking audience (India / West Bengal).\n"
        "Review these live social media & news trending topics.\n"
        f"{avoid_note}"
        "Pick the SINGLE best topic for a ~50 second Bengali YouTube Short.\n"
        "Selection rules:\n"
        "1. High curiosity, broad appeal, easy to visualize with real topic images & dynamic motion.\n"
        "2. Safe and advertiser-friendly (avoid graphic violence, hate speech, defamation, or explicit content).\n"
        f"{focus_line}"
        "4. Return JSON ONLY with keys: selected_index (int), angle (short English summary of the hook angle).\n\n"
        f"Candidates:\n{json.dumps(items_payload, ensure_ascii=False, indent=2)}"
    )

    for attempt in range(3):
        try:
            response = client.models.generate_content(
                model=config.gemini_model,
                contents=prompt,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    temperature=0.5,
                ),
            )
            from agent.script_writer import _parse_gemini_json

            result: dict[str, Any] = _parse_gemini_json(response.text)
            idx = int(result.get("selected_index", 0))
            angle = str(result.get("angle", "")).strip()
            if 0 <= idx < len(pool):
                chosen = pool[idx]
                if angle:
                    chosen.context = f"{chosen.context} | Hook angle: {angle}".strip(" |")
                return chosen
            break
        except Exception as exc:
            if attempt < 2:
                logger.warning("Gemini trend pick busy (attempt %d/3), retrying in %ds...", attempt + 1, 2 * (attempt + 1))
                time.sleep(2 * (attempt + 1))
            else:
                logger.warning("Gemini trend selection failed (%s); falling back to first candidate.", exc)

    return pool[0]


def select_trending_topic(config: AgentConfig, history: TopicHistory) -> TrendCandidate:
    """Gather trends from all free social & news sources, deduplicate against both channels, and pick the winner."""
    raw: list[TrendCandidate] = []
    # Pull a rich balanced pool (Google Trends + YouTube Trending + <=24h Google News)
    raw.extend(_fetch_google_trends(config.trend_regions))
    raw.extend(_fetch_youtube_trending(config.youtube_api_key, config.trend_regions))
    raw.extend(_fetch_google_news_categories(max_per_cat=2))

    # Cross-channel deduplication: never repeat what the sibling channel already covered!
    is_en = getattr(config, "default_language", "bn") == "en"
    other_hist_path = config.data_dir / ("history.json" if is_en else "history_en.json")
    other_history = TopicHistory(other_hist_path, include_run_log=False)

    blocked_regions = ("bangladesh", "pakistan", "dhaka", "karachi", "lahore", "islamabad", "sheikh hasina", "বাংলাদেশ", "পাকিস্তান")
    # Deduplicate in-batch, against past uploads (4-day subject cooldown), and against sibling channel
    seen: set[str] = set()
    fresh: list[TrendCandidate] = []
    for cand in raw:
        key = cand.title.strip().lower()
        if any(b in key for b in blocked_regions):
            continue
        if " - " in cand.title:
            pub = cand.title.rsplit(" - ", 1)[-1].strip()
            if any(ord(ch) >= 0x0370 for ch in pub):
                continue
        if key in seen or history.is_covered(cand.title) or other_history.is_covered(cand.title):
            continue
        seen.add(key)
        fresh.append(cand)

    if not fresh:
        logger.warning("No fresh live trends found; using evergreen viral Bengali Shorts fallback topic.")
        return TrendCandidate(
            title="Artificial Intelligence ar amader future life",
            source="evergreen_fallback",
            region=config.trend_regions[0] if config.trend_regions else "IN",
            context="How AI is changing everyday life rapidly in 2026",
        )

    logger.info("Found %d fresh trend candidates (out of %d total).", len(fresh), len(raw))
    chosen = _pick_best_with_gemini(config, fresh, recent_sources=_recent_sources(history))
    logger.info("Selected trend: '%s' (source=%s, region=%s)", chosen.title, chosen.source, chosen.region)
    return chosen
