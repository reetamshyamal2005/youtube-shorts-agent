"""Tracks previously covered topics and uploaded videos to avoid duplicates."""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip().lower())


class TopicHistory:
    def __init__(self, history_file: Path) -> None:
        self.history_file = history_file
        self.history_file.parent.mkdir(parents=True, exist_ok=True)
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

    def save(self) -> None:
        self.history_file.write_text(
            json.dumps(self.entries, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def covered_topics(self, limit: int = 100) -> set[str]:
        recent = self.entries[-limit:]
        items: set[str] = set()
        for item in recent:
            if item.get("topic"):
                items.add(_normalize(item["topic"]))
            if item.get("topic_entity"):
                items.add(_normalize(item["topic_entity"]))
        return items

    def is_covered(self, topic: str) -> bool:
        norm = _normalize(topic)
        if not norm:
            return True
        covered = self.covered_topics()
        if norm in covered:
            return True
        # Simple overlap check for nearly identical topics
        words = set(norm.split())
        if len(words) >= 3:
            for existing in covered:
                ex_words = set(existing.split())
                if len(ex_words) >= 3:
                    overlap = len(words & ex_words) / min(len(words), len(ex_words))
                    if overlap >= 0.75:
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
        # Keep the file compact (last 500 uploads)
        if len(self.entries) > 500:
            self.entries = self.entries[-500:]
        self.save()
