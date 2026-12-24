"""One-command self-audit dashboard for the YouTube Shorts Super Agent."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path


def main() -> None:
    data_dir = Path("data")
    history_file = data_dir / "history.json"
    log_file = data_dir / "run_log.jsonl"

    history = json.loads(history_file.read_text(encoding="utf-8")) if history_file.exists() else []
    logs = []
    if log_file.exists():
        for line in log_file.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line:
                try:
                    logs.append(json.loads(line))
                except Exception:
                    pass

    print("=== YouTube Shorts Super Agent Audit ===")
    print(f"Total uploaded Shorts tracked: {len(history)}")

    if history:
        sources = Counter(item.get("source", "unknown") for item in history)
        print("\nCategory / Source Breakdown:")
        for src, count in sources.most_common():
            print(f"  - {src}: {count}")

        print("\nLatest 5 Uploads:")
        for item in history[-5:]:
            vid = item.get("video_id") or "local"
            url = f"https://youtube.com/shorts/{vid}" if vid != "local" else "local"
            print(f"  - [{item.get('source', '')}] {item.get('title', '')} -> {url}")

    if logs:
        total_scenes = sum(int(e.get("scenes_total", 0)) for e in logs)
        exact_scenes = sum(int(e.get("scenes_exact_media", 0)) for e in logs)
        pct = (exact_scenes / total_scenes * 100) if total_scenes else 0.0
        print(f"\nPhoto Match Rate (from run_log.jsonl): {exact_scenes}/{total_scenes} ({pct:.1f}%)")
    else:
        print("\nPhoto Match Rate: waiting for next scheduled run (run_log.jsonl will populate automatically).")


if __name__ == "__main__":
    main()
