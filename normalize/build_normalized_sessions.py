"""
build_normalized_sessions.py

Batch normalization orchestrator.

Purpose
-------
Convert cataloged project sessions into normalized
session JSON files suitable for extraction.

Inputs
------
catalog/outputs/project_chats.csv

Outputs
-------
normalized/copilot/*.json
normalized/normalization_summary.json

Incremental runs
----------------
By default, a session is skipped (not re-normalized) if
normalized/copilot/<session_id>.json already exists and its
`request_count` matches the catalog's current `request_count` for
that session - i.e. nothing new was said in that chat since the last
run. Pass --force to always re-normalize everything.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import pandas as pd
from config import (
    ANALYSIS_SCOPE_FILE,
    CHAT_CATALOG_FILE,
    CHAT_PATH_COLUMNS,
    OUTPUT_DIR,
    PROJECT_CHATS_FILE,
    SESSION_STORE_PREFIX,
    SUMMARY_FILE,
)
from normalize_session import normalize_file
from normalize_session_store import normalize_session_store_session
from normalize_session_store import normalize_to_file as normalize_session_store_file


def _parse_session_store_ref(value: object) -> tuple[Path, str] | None:
    if not isinstance(value, str) or not value.startswith(SESSION_STORE_PREFIX):
        return None
    db_path, session_id = value[len(SESSION_STORE_PREFIX) :].split("::", 1)
    return Path(db_path), session_id


def load_project_sessions(include_high_value: bool = False) -> pd.DataFrame:
    input_file = CHAT_CATALOG_FILE if include_high_value else PROJECT_CHATS_FILE
    if not input_file.exists():
        raise FileNotFoundError(
            f"Project chat catalog not found: {input_file}. "
            f"Run the catalog pipeline first."
        )

    df = pd.read_csv(input_file)
    if include_high_value and "classification" in df.columns:
        return df[df["classification"].isin(["project", "high_value"])].copy()
    return df


def find_chat_path_column(df: pd.DataFrame) -> str:
    for col in CHAT_PATH_COLUMNS:
        if col in df.columns:
            return col

    raise ValueError(
        f"Could not find a chat file column in project_chats.csv. "
        f"Expected one of: {CHAT_PATH_COLUMNS}. Got: {list(df.columns)}"
    )


def already_normalized(session_id: str, expected_request_count: int) -> bool:
    output_file = OUTPUT_DIR / f"{session_id}.json"
    if not output_file.exists():
        return False

    try:
        existing = json.loads(output_file.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return False

    return existing.get("request_count") == expected_request_count


def _parse_args(argv=None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Normalize cataloged sessions into normalized/copilot/*.json."
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Re-normalize every session, even if already up to date.",
    )
    parser.add_argument(
        "--include-high-value",
        action="store_true",
        help="Also normalize sessions classified as high_value.",
    )
    return parser.parse_args(argv)


def main(argv=None) -> int:
    args = _parse_args(argv)

    print()
    print("=" * 60)
    print("NORMALIZATION PIPELINE")
    print("=" * 60)
    print()

    df = load_project_sessions(include_high_value=args.include_high_value)

    if df.empty:
        print("No project sessions found in catalog. Nothing to normalize.")
        SUMMARY_FILE.write_text(
            json.dumps(
                {
                    "input_sessions": 0,
                    "normalized_sessions": 0,
                    "failed_sessions": 0,
                    "output_directory": str(OUTPUT_DIR),
                    "failures": [],
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        return 0

    path_column = find_chat_path_column(df)
    selected_session_ids = [str(value) for value in df["session_id"].tolist()]
    ANALYSIS_SCOPE_FILE.write_text(
        json.dumps(
            {
                "include_high_value": args.include_high_value,
                "session_ids": selected_session_ids,
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    success_count = 0
    failure_count = 0
    skipped_count = 0
    failures: list[dict] = []

    total = len(df)

    print(f"Sessions selected: {total:,}")
    print()

    for idx, row in enumerate(df.itertuples(index=False), start=1):
        raw_path = getattr(row, path_column)
        session_id = getattr(row, "session_id", None)
        request_count = getattr(row, "request_count", None)

        if (
            not args.force
            and session_id
            and request_count is not None
            and already_normalized(str(session_id), int(request_count))
        ):
            skipped_count += 1
            continue

        try:
            store_ref = _parse_session_store_ref(raw_path)
            if store_ref is not None:
                output_file = normalize_session_store_file(
                    db_path=store_ref[0],
                    session_id=store_ref[1],
                    output_dir=OUTPUT_DIR,
                )
            else:
                enrichment_ref = _parse_session_store_ref(
                    getattr(row, "session_store_ref", None)
                )
                store_session = None
                if enrichment_ref is not None:
                    try:
                        store_session = normalize_session_store_session(*enrichment_ref)
                    except Exception as exc:
                        print(f"[WARN] session-store enrichment skipped: {exc}")
                output_file = normalize_file(
                    input_file=Path(raw_path),
                    output_dir=OUTPUT_DIR,
                    store_session=store_session,
                )

            success_count += 1

            if idx % 50 == 0 or idx == total:
                print(f"[{idx:,}/{total:,}] normalized {output_file.name}")

        except Exception as exc:
            failure_count += 1
            failures.append(
                {
                    "file": str(raw_path),
                    "error": str(exc),
                }
            )
            print(f"[FAILED] {raw_path}: {exc}")

    summary = {
        "input_sessions": total,
        "normalized_sessions": success_count,
        "skipped_sessions": skipped_count,
        "failed_sessions": failure_count,
        "output_directory": str(OUTPUT_DIR),
        "failures": failures,
    }

    with open(SUMMARY_FILE, "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)

    print()
    print("=" * 60)
    print(f"Normalized: {success_count:,}")
    print(f"Skipped (already up to date): {skipped_count:,}")
    print(f"Failed: {failure_count:,}")
    print()
    print(f"Output Directory: {OUTPUT_DIR}")
    print(f"Summary: {SUMMARY_FILE}")
    print("=" * 60)

    return 1 if failure_count else 0


if __name__ == "__main__":
    raise SystemExit(main())
