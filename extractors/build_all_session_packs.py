"""
build_all_session_packs.py

Extraction pipeline orchestrator.

Purpose
-------
Run the complete extraction pipeline against all
normalized sessions.

Pipeline
--------
extract_entities.py
    ↓
detect_workstreams.py
    ↓
detect_entity_shifts.py
    ↓
extract_decisions.py
    ↓
cluster_decisions.py
    ↓
extract_project_facts.py
    ↓
build_session_pack.py

Inputs
------
normalized/copilot/*.json

Outputs
-------
reports/*

outputs/session_packs/*.json
outputs/extraction_summary.json

Implementation notes
--------------------
This orchestrator runs each stage in-process (importing the
extractor modules directly and invoking their `main()` with an
explicit `session_id`) rather than shelling out to `subprocess`.
That avoids paying the Python cold-start and pandas-import cost
7 × N times.

Each stage still receives its input via the same `session_id`
argument that the CLI would supply, so per-stage debugging via
`python extract_entities.py <session_id>` continues to work.

If a stage raises, the orchestrator records the failure and
moves on to the next session so a single malformed chat cannot
halt the entire batch.
"""

from __future__ import annotations

import argparse
import io
import json
import sys
import traceback
from contextlib import redirect_stdout
from datetime import datetime, timezone
from pathlib import Path

from config import (
    ANALYSIS_SCOPE_FILE,
    EXTRACTION_SUMMARY_FILE,
    NORMALIZED_DIR,
    session_pack_file_for,
)

# Stage functions are imported lazily inside the loop to keep this file
# usable even if an individual stage module fails to import; every stage
# is a `main(argv)` callable following the pattern established in Phase 3
# of the refactor.

_PIPELINE = [
    ("extract_entities", "extract_entities"),
    ("detect_workstreams", "detect_workstreams"),
    ("detect_entity_shifts", "detect_entity_shifts"),
    ("extract_decisions", "extract_decisions"),
    ("cluster_decisions", "cluster_decisions"),
    ("extract_project_facts", "extract_project_facts"),
    ("build_session_pack", "build_session_pack"),
]


def _now_iso() -> str:
    return datetime.now(tz=timezone.utc).isoformat()


def _import_stages():
    """
    Import each stage module once and cache its `main` callable.

    Done at first-use time so an import failure surfaces with a clear
    error rather than during module scanning.
    """
    stages = []
    for name, module_name in _PIPELINE:
        module = __import__(module_name)
        if not hasattr(module, "main"):
            raise AttributeError(
                f"Stage module {module_name!r} does not expose a main() function."
            )
        stages.append((name, module.main))
    return stages


def run_stage(stage_name: str, stage_main, session_id: str, verbose: bool) -> dict:
    started_at = _now_iso()

    stdout_buffer = io.StringIO()

    try:
        with redirect_stdout(stdout_buffer):
            stage_main([session_id])
        status = "success"
        error = None
    except SystemExit as exc:
        # argparse or sys.exit(non-zero) → treat non-zero as failure
        code = exc.code if isinstance(exc.code, int) else 1
        if code == 0:
            status = "success"
            error = None
        else:
            status = "failed"
            error = f"exit code {code}"
    except Exception as exc:  # noqa: BLE001 - orchestrator MUST catch broadly
        status = "failed"
        error = f"{type(exc).__name__}: {exc}\n{traceback.format_exc()}"

    completed_at = _now_iso()

    if verbose and stdout_buffer.getvalue().strip():
        for line in stdout_buffer.getvalue().splitlines():
            print(f"    {line}")

    return {
        "stage": stage_name,
        "status": status,
        "started_at": started_at,
        "completed_at": completed_at,
        "error": error,
    }


def process_session(stages, session_file: Path, *, verbose: bool) -> dict:
    session_id = session_file.stem

    print()
    print("=" * 70)
    print(session_id)
    print("=" * 70)

    stage_results: list[dict] = []
    stopped_early = False

    for stage_name, stage_main in stages:
        print(f"Running {stage_name}")

        result = run_stage(stage_name, stage_main, session_id, verbose=verbose)
        stage_results.append(result)

        if result["status"] == "success":
            print(f"[SUCCESS] {stage_name}")
        else:
            stopped_early = True
            print(f"[FAILED] {stage_name}: {result['error']}")
            # Continue to next session; further stages depend on this stage.
            break

    return {
        "session_id": session_id,
        "stages": stage_results,
        "stopped_early": stopped_early,
    }


def _parse_args(argv=None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run the full extraction pipeline against normalized sessions."
    )
    parser.add_argument(
        "--session-id",
        help="Process only this session id. Default: all normalized sessions.",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Echo the captured per-stage stdout to the terminal.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help=(
            "Re-run every stage for every session, even if its session pack "
            "is already newer than its normalized input."
        ),
    )
    return parser.parse_args(argv)


def needs_processing(session_file: Path) -> bool:
    pack_file = session_pack_file_for(session_file.stem)
    if not pack_file.exists():
        return True
    return pack_file.stat().st_mtime < session_file.stat().st_mtime


def main(argv=None) -> int:
    args = _parse_args(argv)

    print()
    print("=" * 70)
    print("EXTRACTION PIPELINE")
    print("=" * 70)

    if args.session_id:
        session_files = [NORMALIZED_DIR / f"{args.session_id}.json"]
        if not session_files[0].exists():
            print(f"Session file not found: {session_files[0]}")
            return 2
    else:
        session_files = sorted(NORMALIZED_DIR.glob("*.json"))
        if ANALYSIS_SCOPE_FILE.exists():
            try:
                scope = json.loads(ANALYSIS_SCOPE_FILE.read_text(encoding="utf-8"))
                selected_ids = set(scope.get("session_ids") or [])
                session_files = [
                    path for path in session_files if path.stem in selected_ids
                ]
            except (OSError, json.JSONDecodeError):
                pass

    print()
    print(f"Normalized Sessions Found: {len(session_files):,}")

    stages = _import_stages()

    all_results: list[dict] = []
    success_count = 0
    failure_count = 0
    skipped_count = 0
    start_time = _now_iso()

    for session_file in session_files:
        if not args.force and not needs_processing(session_file):
            skipped_count += 1
            continue

        session_result = process_session(stages, session_file, verbose=args.verbose)
        all_results.append(session_result)

        if session_result["stopped_early"]:
            failure_count += 1
        else:
            success_count += 1

    end_time = _now_iso()

    summary = {
        "pipeline": "extractors",
        "started_at": start_time,
        "completed_at": end_time,
        "total_sessions": len(session_files),
        "successful_sessions": success_count,
        "skipped_sessions": skipped_count,
        "failed_sessions": failure_count,
        "results": all_results,
    }

    with open(EXTRACTION_SUMMARY_FILE, "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)

    print()
    print("=" * 70)
    print("EXTRACTION COMPLETE")
    print("=" * 70)
    print()
    print(f"Successful Sessions: {success_count:,}")
    print(f"Skipped (already up to date): {skipped_count:,}")
    print(f"Failed Sessions: {failure_count:,}")
    print()
    print(f"Summary: {EXTRACTION_SUMMARY_FILE}")
    print()

    return 0 if failure_count == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
