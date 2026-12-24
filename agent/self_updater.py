"""Safe weekly auto-updater that keeps free Shorts libraries fresh without breaking daily runs."""

from __future__ import annotations

import json
import logging
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

logger = logging.getLogger(__name__)

UPDATE_INTERVAL_DAYS = 7
PACKAGES_TO_REFRESH = [
    "edge-tts",
    "google-genai",
    "feedparser",
    "google-api-python-client",
]


def _should_update(state_file: Path) -> bool:
    if not state_file.exists():
        return True
    try:
        data = json.loads(state_file.read_text(encoding="utf-8"))
        last_str = data.get("last_update_utc", "")
        if not last_str:
            return True
        last_dt = datetime.fromisoformat(last_str)
        return datetime.now(timezone.utc) - last_dt >= timedelta(days=UPDATE_INTERVAL_DAYS)
    except Exception:
        return True


def _record_update(state_file: Path, status: str) -> None:
    state_file.parent.mkdir(parents=True, exist_ok=True)
    state_file.write_text(
        json.dumps(
            {
                "last_update_utc": datetime.now(timezone.utc).isoformat(),
                "status": status,
                "packages": PACKAGES_TO_REFRESH,
            },
            indent=2,
        ),
        encoding="utf-8",
    )


def maybe_auto_update(data_dir: Path, force: bool = False) -> None:
    """Safely upgrade core free libraries once per week. Never raises on failure."""
    state_file = data_dir / "last_update.json"
    if not force and not _should_update(state_file):
        return

    logger.info("Auto-updater: checking latest free package versions (%s)...", ", ".join(PACKAGES_TO_REFRESH))
    try:
        cmd = [
            sys.executable,
            "-m",
            "pip",
            "install",
            "--upgrade",
            "--quiet",
            "--disable-pip-version-check",
            *PACKAGES_TO_REFRESH,
        ]
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
        if result.returncode == 0:
            logger.info("Auto-updater: all core libraries are up to date!")
            _record_update(state_file, "ok")
        else:
            logger.warning("Auto-updater skipped (exit %d): %s", result.returncode, result.stderr.strip()[:200])
            _record_update(state_file, f"exit_{result.returncode}")
    except Exception as exc:
        logger.warning("Auto-updater skipped safely: %s", exc)
        _record_update(state_file, "error")
