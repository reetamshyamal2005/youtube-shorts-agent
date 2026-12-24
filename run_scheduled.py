"""Runs main.py silently (for Task Scheduler) and writes all output to data/scheduler.log."""

from __future__ import annotations

import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
LOG_FILE = ROOT / "data" / "scheduler.log"
LOG_FILE.parent.mkdir(parents=True, exist_ok=True)


def main() -> None:
    with LOG_FILE.open("a", encoding="utf-8") as lf:
        lf.write(f"\n=== Scheduled Run: {datetime.now().isoformat()} ===\n")
        lf.flush()
        proc = subprocess.run(
            [sys.executable, str(ROOT / "main.py"), *sys.argv[1:]],
            cwd=str(ROOT),
            stdout=lf,
            stderr=lf,
            creationflags=0x08000000 if sys.platform == "win32" else 0,  # CREATE_NO_WINDOW
        )
        lf.write(f"=== Finished with exit code: {proc.returncode} ===\n")


if __name__ == "__main__":
    main()
