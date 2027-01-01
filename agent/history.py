"""Atomic JSON persistence & deterministic deduplication gate (last 14 days + 24h entity cooldown)."""

from __future__ import annotations

import difflib
import json
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

_STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "from", "into", "over", "after",
    "says", "will", "what", "how", "why", "news", "latest", "update", "breaking",
    "shorts", "short", "video", "report", "india", "world", "new", "live", "today",
    "check", "here", "year", "years", "prices", "price", "rates", "rate", "record",
    "down", "hits", "tops", "january", "february", "march", "april", "may", "june",
    "july", "august", "september", "october", "november", "december", "times",
    "business", "moneycontrol", "ndtv", "reuters", "bbc", "com", "rs", "lakh",
    "crore", "million", "billion", "could", "when", "first", "biggest", "major",
}

# Core recurring subjects that MUST NOT repeat within 4 days on the same channel
_SINGLE_WORD_SUBJECTS = {
    "gold", "silver", "bitcoin", "crypto", "ethereum", "petrol", "diesel", "lpg",
    "iphone", "samsung", "pixel", "oneplus", "iqoo", "tesla", "spacex", "isro", "nasa",
    "ronaldo", "messi", "kohli", "rohit", "dhoni", "bumrah", "mbappe", "lebron",
    "gta", "minecraft", "fortnite", "bgmi", "valorant", "avengers", "spiderman",
    "arijit", "srk", "salman", "trump", "putin", "modi", "musk", "taiwan",
    "সোনা", "রুপো", "রোনাল্ডো", "মেসি", "কোহলি", "অরিজিৎ",
}


def _shares_recent_subject(a: str, b: str) -> bool:
    """Return True if two headlines share a core subject keyword or >=2 meaningful tokens."""
    ta, tb = _tokens(a), _tokens(b)
    common = ta & tb
    if not common:
        return False
    if common & _SINGLE_WORD_SUBJECTS:
        return True
    # Two+ shared distinctive words (>=4 chars) across headlines within 4 days = same story angle
    long_common = {w for w in common if len(w) >= 4}
    return len(long_common) >= 2


def atomic_write_json(path: Path, data: Any, indent: int = 2) -> None:
    """Safely write JSON via temp file + atomic os.replace so state files can never corrupt."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    payload = json.dumps(data, ensure_ascii=False, indent=indent)
    tmp_path.write_text(payload, encoding="utf-8")
    os.replace(tmp_path, path)


def _normalize(text: str) -> str:
    txt = re.sub(r"(?i)#shorts\b", "", text or "")
    txt = re.sub(r"[^\w\s\u0980-\u09ff]", " ", txt.lower())
    return re.sub(r"\s+", " ", txt).strip()


def _tokens(text: str) -> set[str]:
    norm = _normalize(text)
    return {t for t in norm.split() if len(t) >= 2 and t not in _STOPWORDS}


def is_fuzzy_duplicate(
    a: str,
    b: str,
    seq_threshold: float = 0.65,
    jaccard_threshold: float = 0.55,
) -> bool:
    """Return True if two topics/titles/entities are duplicates via SequenceMatcher or token Jaccard."""
    na, nb = _normalize(a), _normalize(b)
    if not na or not nb:
        return False
    if na == nb:
        return True
    if difflib.SequenceMatcher(None, na, nb).ratio() >= seq_threshold:
        return True
    ta, tb = _tokens(a), _tokens(b)
    if len(ta) >= 2 and len(tb) >= 2:
        union = ta | tb
        if union and (len(ta & tb) / len(union)) >= jaccard_threshold:
            return True
    return False


def _parse_iso_utc(ts_str: str) -> datetime | None:
    s = str(ts_str or "").strip()
    if not s:
        return None
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)
    except Exception:
        return None


class TopicHistory:
    def __init__(self, history_file: Path, include_run_log: bool = True) -> None:
        self.history_file = history_file
        self.history_file.parent.mkdir(parents=True, exist_ok=True)
        self.include_run_log = include_run_log
        self.entries: list[dict[str, Any]] = self._load()

    def _load(self) -> list[dict[str, Any]]:
        if not self.history_file.exists():
            return []
        try:
            data = json.loads(self.history_file.read_text(encoding="utf-8"))
            if isinstance(data, list):
                return data
        except Exception:
            pass
        return []

    def _recent_entries(self, days: int = 14) -> list[dict[str, Any]]:
        cutoff = datetime.now(timezone.utc) - timedelta(days=days)
        recent: list[dict[str, Any]] = []
        for item in self.entries:
            dt = _parse_iso_utc(str(item.get("timestamp", "")))
            if dt is None or dt >= cutoff:
                recent.append(item)

        if self.include_run_log and self.history_file.name == "history.json":
            log_file = self.history_file.parent / "run_log.jsonl"
            if log_file.exists():
                try:
                    for line in log_file.read_text(encoding="utf-8").splitlines()[-120:]:
                        line = line.strip()
                        if not line:
                            continue
                        row = json.loads(line)
                        if not row.get("video_id"):
                            continue
                        dt = _parse_iso_utc(str(row.get("timestamp", "")))
                        if dt is None or dt >= cutoff:
                            recent.append(row)
                except Exception:
                    pass
        return recent

    def save(self) -> None:
        atomic_write_json(self.history_file, self.entries)

    def covered_topics(self, limit: int = 100) -> set[str]:
        recent = self.entries[-limit:]
        items: set[str] = set()
        for item in recent:
            if item.get("topic"):
                items.add(_normalize(item["topic"]))
            if item.get("topic_entity"):
                items.add(_normalize(item["topic_entity"]))
        return items

    def is_entity_on_cooldown(self, topic_entity: str, cooldown_hours: int = 72) -> bool:
        """Enforce a hard 72h (3-day) cooldown lock per canonical entity."""
        ent_norm = _normalize(topic_entity)
        if not ent_norm:
            return False
        cutoff = datetime.now(timezone.utc) - timedelta(hours=cooldown_hours)
        for item in self._recent_entries(days=max(2, (cooldown_hours // 24) + 1)):
            dt = _parse_iso_utc(str(item.get("timestamp", "")))
            if dt is None or dt < cutoff:
                continue
            if item.get("topic_entity") and is_fuzzy_duplicate(ent_norm, str(item["topic_entity"]), 0.72, 0.65):
                return True
        return False

    def is_covered(
        self,
        topic: str,
        topic_entity: str = "",
        title: str = "",
        days: int = 14,
    ) -> bool:
        """Deterministic deduplication gate checking exact entity + fuzzy topic/title similarity."""
        norm_topic = _normalize(topic)
        if not norm_topic and not _normalize(topic_entity) and not _normalize(title):
            return True

        cutoff_4d = datetime.now(timezone.utc) - timedelta(days=4)
        for item in self._recent_entries(days=days):
            ex_topic = str(item.get("topic", ""))
            ex_entity = str(item.get("topic_entity", ""))
            ex_title = str(item.get("title", ""))
            dt = _parse_iso_utc(str(item.get("timestamp", "")))
            is_within_4d = (dt is None) or (dt >= cutoff_4d)

            # 1. Exact canonical entity match (prevents GTA VI 3x / Ronaldo 2x!)
            if topic_entity and ex_entity:
                if is_fuzzy_duplicate(topic_entity, ex_entity, seq_threshold=0.72, jaccard_threshold=0.65):
                    return True

            # 2. Fuzzy topic similarity against previous topic or entity
            if topic:
                if ex_topic and is_fuzzy_duplicate(topic, ex_topic, seq_threshold=0.65, jaccard_threshold=0.55):
                    return True
                if ex_entity and is_fuzzy_duplicate(topic, ex_entity, seq_threshold=0.75, jaccard_threshold=0.65):
                    return True
                # 2b. 4-day core subject cooldown (stops Gold price repeating 2 days in a row!)
                if is_within_4d and _shares_recent_subject(topic, f"{ex_topic} {ex_entity}"):
                    return True

            # 3. Fuzzy title similarity against previous titles
            if title and ex_title:
                if is_fuzzy_duplicate(title, ex_title, seq_threshold=0.65, jaccard_threshold=0.55):
                    return True

        return False

    def record(
        self,
        topic: str,
        title: str,
        video_id: str | None = None,
        source: str = "",
        privacy: str = "",
        topic_entity: str = "",
    ) -> None:
        self.entries.append(
            {
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "topic": topic,
                "topic_entity": topic_entity,
                "title": title,
                "video_id": video_id,
                "source": source,
                "privacy": privacy,
            }
        )
        if len(self.entries) > 500:
            self.entries = self.entries[-500:]
        self.save()
