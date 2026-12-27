"""Self-Healing Super Brain guard for Bangla Trendz (100% FREE, hard-locked safe).

Provides:
- Safe exponential-backoff retry wrapper for transient network/API errors
- Persistent error memory (`data/error_memory.json`) so recurring issues are logged
- Zero risk: never spends money, never modifies source code blindly, never bypasses safety locks
"""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import TypeVar

logger = logging.getLogger(__name__)
T = TypeVar("T")


def record_error(data_dir: Path, stage: str, error_msg: str) -> None:
    """Persist structured error memory (last 50 incidents) for self-diagnosis."""
    err_file = data_dir / "error_memory.json"
    entries: list[dict[str, str]] = []
    if err_file.exists():
        try:
            loaded = json.loads(err_file.read_text(encoding="utf-8"))
            if isinstance(loaded, list):
                entries = loaded
        except Exception:
            entries = []
    entries.append(
        {
            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
            "stage": stage,
            "error": error_msg[:260],
        }
    )
    entries = entries[-50:]
    try:
        data_dir.mkdir(parents=True, exist_ok=True)
        err_file.write_text(json.dumps(entries, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass


def retry_step(
    stage: str,
    fn: Callable[[], T],
    data_dir: Path,
    attempts: int = 3,
    base_delay: float = 3.0,
) -> T:
    """Run a pipeline stage with safe self-healing retries and error memory logging."""
    last_exc: Exception | None = None
    for i in range(1, attempts + 1):
        try:
            return fn()
        except Exception as exc:
            last_exc = exc
            logger.warning("Self-healer caught error in '%s' (attempt %d/%d): %s", stage, i, attempts, str(exc)[:140])
            if i < attempts:
                delay = base_delay * i
                logger.info("Self-healer retrying '%s' in %.1fs...", stage, delay)
                time.sleep(delay)
    record_error(data_dir, stage, str(last_exc))
    assert last_exc is not None
    raise last_exc
