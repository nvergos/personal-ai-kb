"""
build_catalog.py

Catalog orchestration entrypoint.

Purpose
-------
Execute the complete catalog pipeline and produce
all catalog artifacts required by downstream stages.

Pipeline
--------
1. build_chat_catalog.py
       ↓
2. analyze_catalog.py

Outputs
-------
outputs/chat_catalog.csv
outputs/catalog_errors.csv
outputs/workspace_summary.csv
outputs/high_value_chats.csv
outputs/project_chats.csv
outputs/chat_catalog_summary.md
outputs/catalog_build_summary.json
"""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from config import BUILD_SUMMARY

CATALOG_DIR = Path(__file__).resolve().parent

PIPELINE = [
    "build_chat_catalog.py",
    "analyze_catalog.py",
]


def _now() -> str:
    return datetime.now(tz=timezone.utc).isoformat()


def run_script(script_name: str) -> dict:
    script_path = CATALOG_DIR / script_name

    start = _now()

    try:
        subprocess.run(
            [sys.executable, str(script_path)],
            check=True,
            cwd=str(CATALOG_DIR),
        )

        status = "success"
        error = None

    except subprocess.CalledProcessError as exc:
        status = "failed"
        error = str(exc)

    end = _now()

    return {
        "script": script_name,
        "status": status,
        "started_at": start,
        "completed_at": end,
        "error": error,
    }


def main() -> int:
    print()
    print("=" * 60)
    print("CATALOG PIPELINE")
    print("=" * 60)
    print()

    overall_start = _now()

    results = []
    failures = 0

    for script in PIPELINE:
        print(f"Running {script}...")

        result = run_script(script)
        results.append(result)

        if result["status"] == "success":
            print(f"[SUCCESS] {script}")
        else:
            failures += 1
            print(f"[FAILED] {script}")
            print(result["error"])
            print("Stopping - analyze_catalog.py depends on a valid catalog.")
            break

        print()

    overall_end = _now()

    summary = {
        "pipeline": "catalog",
        "started_at": overall_start,
        "completed_at": overall_end,
        "script_count": len(results),
        "failure_count": failures,
        "success_count": len(results) - failures,
        "results": results,
    }

    with open(BUILD_SUMMARY, "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)

    print("=" * 60)

    if failures == 0:
        print("Catalog pipeline completed successfully.")
    else:
        print(f"Catalog pipeline completed with {failures} failure(s).")

    print()
    print(f"Summary: {BUILD_SUMMARY}")
    print("=" * 60)

    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
