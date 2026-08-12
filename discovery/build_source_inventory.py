"""
build_source_inventory.py

Discovery orchestrator.

Runs all discovery inventory scripts and
produces a complete inventory of available
Copilot sources.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

DISCOVERY_DIR = Path(__file__).resolve().parent

SCRIPTS = (
    "inventory_copilot_storage.py",
    "inventory_workspace_storage.py",
    "inventory_sessions.py",
    "inventory_remote_sessions.py",
)


def main() -> int:
    print("\n=== DISCOVERY INVENTORY ===\n")

    failures: list[tuple[str, int]] = []

    for script in SCRIPTS:
        path = DISCOVERY_DIR / script
        print(f"Running {script}")

        result = subprocess.run(
            [sys.executable, str(path)],
            cwd=str(DISCOVERY_DIR),
            check=False,
        )
        if result.returncode != 0:
            print(f"[FAILED] {script} (exit code {result.returncode})")
            failures.append((script, result.returncode))
        else:
            print(f"[SUCCESS] {script}")

    print()
    if failures:
        print(f"Discovery completed with {len(failures)} failure(s):")
        for script, code in failures:
            print(f"  - {script} exit={code}")
        return 1

    print("Discovery complete.\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
