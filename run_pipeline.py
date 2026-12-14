"""
run_pipeline.py

Single top-level entrypoint for the full personal-ai-kb pipeline.

Replaces manually `cd`-ing into each stage's directory and running its
script by hand:

    cd catalog    && python build_catalog.py
    cd normalize  && python build_normalized_sessions.py
    cd extractors && python build_all_session_packs.py
    cd linkers    && python cross_session_project_linker.py

Usage
-----
    python run_pipeline.py                 # run catalog -> normalize -> extractors -> linkers
    python run_pipeline.py --with-discovery  # also run discovery/build_source_inventory.py first
    python run_pipeline.py --only normalize  # run a single stage
    python run_pipeline.py --force           # bypass incremental skip-if-unchanged logic
    python run_pipeline.py --serve           # refresh, then browse at http://127.0.0.1:8000/webui/

Notes
-----
`discovery/` is NOT run by default. It's a diagnostic/inventory step
(local workspace + optional SSH remote scanning) that nothing
downstream depends on - `catalog/` scans the OS chat storage locations
directly. Pass --with-discovery to include it. A discovery failure, such
as an unreachable SSH host, is reported as a warning and the remaining
stages still run with whatever sources were available.

Each stage is invoked as a subprocess with its own directory as `cwd`,
matching the convention already used by catalog/build_catalog.py, so
per-stage scripts continue to work unmodified when run directly.
"""

from __future__ import annotations

import argparse
import functools
import json
import subprocess
import sys
from datetime import datetime, timezone
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent

PIPELINE_SUMMARY_FILE = REPO_ROOT / "outputs" / "run_pipeline_summary.json"
REMOTE_INVENTORY_FILE = REPO_ROOT / "inventories" / "remote_sessions_inventory.csv"

# Nothing downstream depends on discovery, so its failures must not block
# a refresh of the knowledge base from the sources that were reachable.
NON_BLOCKING_STAGES = {"discovery"}

SERVE_HOST = "127.0.0.1"

# (stage name, directory, script, extra args supported by --force)
STAGES = [
    ("discovery", "discovery", "build_source_inventory.py", False, False),
    ("catalog", "catalog", "build_catalog.py", False, False),
    ("normalize", "normalize", "build_normalized_sessions.py", True, True),
    ("extractors", "extractors", "build_all_session_packs.py", True, False),
    ("linkers", "linkers", "cross_session_project_linker.py", False, False),
    ("search", "search", "build_search_index.py", False, False),
]


def _now() -> str:
    return datetime.now(tz=timezone.utc).isoformat()


def run_stage(
    name: str,
    directory: str,
    script: str,
    *,
    force: bool,
    include_high_value: bool,
) -> dict:
    stage_dir = REPO_ROOT / directory
    script_path = stage_dir / script

    args = [sys.executable, str(script_path)]
    if force:
        args.append("--force")
    if include_high_value and name == "normalize":
        args.append("--include-high-value")

    started_at = _now()
    try:
        subprocess.run(args, check=True, cwd=str(stage_dir))
        status = "success"
        error = None
    except subprocess.CalledProcessError as exc:
        status = "failed"
        error = str(exc)

    completed_at = _now()

    return {
        "stage": name,
        "status": status,
        "started_at": started_at,
        "completed_at": completed_at,
        "error": error,
    }


def _parse_args(argv=None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run the personal-ai-kb pipeline end to end."
    )
    parser.add_argument(
        "--with-discovery",
        action="store_true",
        help="Also run discovery/build_source_inventory.py first (includes SSH remote scanning).",
    )
    parser.add_argument(
        "--only",
        choices=[name for name, *_ in STAGES],
        help="Run only this single stage.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Bypass incremental skip-if-unchanged logic in normalize/extractors.",
    )
    parser.add_argument(
        "--include-high-value",
        action="store_true",
        help="Also normalize high-value sessions (10-29 turns) before extraction.",
    )
    parser.add_argument(
        "--serve",
        action="store_true",
        help=(
            "After a successful run, serve the Web UI on 127.0.0.1 until "
            "interrupted with Ctrl+C."
        ),
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8000,
        help="Port for --serve (default: 8000).",
    )
    return parser.parse_args(argv)


def serve_webui(port: int) -> None:
    """Serve the repository root locally so the Web UI can read its outputs."""
    handler = functools.partial(SimpleHTTPRequestHandler, directory=str(REPO_ROOT))
    with ThreadingHTTPServer((SERVE_HOST, port), handler) as server:
        print(
            f"Web UI: http://{SERVE_HOST}:{port}/webui/  (Ctrl+C to stop)", flush=True
        )
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("\nWeb UI server stopped.")


def main(argv=None) -> int:
    args = _parse_args(argv)

    stages = STAGES
    if args.only:
        stages = [s for s in STAGES if s[0] == args.only]
    elif not args.with_discovery:
        stages = [s for s in STAGES if s[0] != "discovery"]

    print()
    print("=" * 60)
    print("PERSONAL-AI-KB PIPELINE")
    print("=" * 60)
    print()
    print(f"Stages: {', '.join(name for name, *_ in stages)}")
    print()

    overall_start = _now()
    results = []
    failures = 0
    warnings = 0

    for name, directory, script, supports_force, supports_high_value in stages:
        print(f"--- {name} ({script}) ---")

        result = run_stage(
            name,
            directory,
            script,
            force=args.force and supports_force,
            include_high_value=args.include_high_value and supports_high_value,
        )
        results.append(result)

        if result["status"] == "success":
            print(f"[SUCCESS] {name}")
        elif name in NON_BLOCKING_STAGES:
            result["status"] = "warning"
            warnings += 1
            print(f"[WARNING] {name} did not fully succeed; continuing.")
            print(f"Review unreachable hosts in: {REMOTE_INVENTORY_FILE}")
        else:
            failures += 1
            print(f"[FAILED] {name}")
            print(result["error"])
            print()
            print("Stopping - later stages depend on this one's output.")
            break

        print()

    overall_end = _now()

    summary = {
        "started_at": overall_start,
        "completed_at": overall_end,
        "stage_count": len(stages),
        "failure_count": failures,
        "warning_count": warnings,
        "success_count": len(results) - failures - warnings,
        "results": results,
    }

    PIPELINE_SUMMARY_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(PIPELINE_SUMMARY_FILE, "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)

    print("=" * 60)
    if failures:
        print(f"PIPELINE FAILED ({failures} stage(s) failed)")
    elif warnings:
        print(f"PIPELINE COMPLETE WITH WARNINGS ({warnings} stage(s))")
    else:
        print("PIPELINE COMPLETE")
    print("=" * 60)
    print(f"Summary: {PIPELINE_SUMMARY_FILE}")

    if failures:
        return 1
    if args.serve:
        serve_webui(args.port)
    return 0


if __name__ == "__main__":
    sys.exit(main())
