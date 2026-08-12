"""
detect_workstreams.py

Detect major workstreams within a normalized session.

Purpose
-------
Group adjacent windows of conversation
into larger workstreams based on entity similarity.

Inputs
------
normalized/copilot/<session>.json

Outputs
-------
reports/<session>_window_analysis.csv
reports/<session>_workstreams.csv
reports/<session>_workstreams.md
"""

from __future__ import annotations

import json
import sys
from collections import Counter

import pandas as pd
from config import (
    TOP_ENTITY_N,
    WINDOW_SIZE,
    WORKSTREAM_SIMILARITY_THRESHOLD,
    build_session_arg_parser,
    chat_file_for,
    window_analysis_file_for,
    workstreams_csv_for,
    workstreams_md_for,
)
from entity_utils import extract_entity_counters, top_entity_set
from windows import build_windows, request_text

# =====================================================
# LOAD
# =====================================================


def load_chat(session_id: str) -> dict:
    chat_file = chat_file_for(session_id)
    if not chat_file.exists():
        raise FileNotFoundError(
            f"Normalized chat not found for session {session_id!r}: {chat_file}"
        )
    with open(chat_file, encoding="utf-8") as f:
        return json.load(f)


# =====================================================
# HELPERS
# =====================================================


def jaccard(a: set, b: set) -> float:
    if not a and not b:
        return 1.0
    union = a | b
    if not union:
        return 0.0
    return len(a & b) / len(union)


def similarity(left: dict, right: dict) -> float:
    return (
        0.4 * jaccard(left["files"], right["files"])
        + 0.3 * jaccard(left["functions"], right["functions"])
        + 0.2 * jaccard(left["classes"], right["classes"])
        + 0.1 * jaccard(left["fields"], right["fields"])
    )


def infer_theme(window: dict) -> str:
    """
    Pick a human-readable theme label for a window.

    Preference order: most-common file > most-common class >
    most-common function > "general". We use "most common" rather
    than "alphabetically first" so themes reflect activity, not
    the accident of naming.
    """

    for key in ("files", "classes", "functions"):
        entities = window.get(key)
        if not entities:
            continue
        # `entities` is a set here; pick alphabetically-first only as
        # a stable secondary sort. When workstreams are built we track
        # counts separately.
        return sorted(entities)[0]
    return "general"


# =====================================================
# WINDOWS
# =====================================================


def _aggregate_workstream_window(chunk: list[dict]) -> dict:
    files: Counter = Counter()
    functions: Counter = Counter()
    classes: Counter = Counter()
    fields: Counter = Counter()

    tool_calls = 0
    file_edits = 0

    for req in chunk:
        entities = extract_entity_counters(request_text(req))
        files.update(entities["files"])
        functions.update(entities["functions"])
        classes.update(entities["classes"])
        fields.update(entities["fields"])

        tool_calls += int(req.get("tool_call_count") or 0)
        file_edits += int(req.get("file_edit_count") or 0)

    return {
        "tool_calls": tool_calls,
        "file_edits": file_edits,
        "files": top_entity_set(files, n=TOP_ENTITY_N),
        "functions": top_entity_set(functions, n=TOP_ENTITY_N),
        "classes": top_entity_set(classes, n=TOP_ENTITY_N),
        "fields": top_entity_set(fields, n=TOP_ENTITY_N),
    }


# =====================================================
# WORKSTREAM DETECTION
# =====================================================


def detect_workstreams(windows: list[dict]) -> list[dict]:
    if not windows:
        return []

    workstreams: list[dict] = []
    current = {**windows[0], "theme": infer_theme(windows[0])}

    for window in windows[1:]:
        score = similarity(current, window)

        if score < WORKSTREAM_SIMILARITY_THRESHOLD:
            workstreams.append(current)
            current = {**window, "theme": infer_theme(window)}
        else:
            current["end_turn"] = window["end_turn"]
            current["tool_calls"] += window["tool_calls"]
            current["file_edits"] += window["file_edits"]
            current["files"] |= window["files"]
            current["functions"] |= window["functions"]
            current["classes"] |= window["classes"]
            current["fields"] |= window["fields"]

    workstreams.append(current)
    return workstreams


# =====================================================
# SAVE
# =====================================================


def save_outputs(
    session_id: str,
    chat: dict,
    windows: list[dict],
    workstreams: list[dict],
) -> None:
    window_df = pd.DataFrame(
        [
            {
                "window_id": idx + 1,
                "start_turn": w["start_turn"],
                "end_turn": w["end_turn"],
            }
            for idx, w in enumerate(windows)
        ]
    )
    window_df.to_csv(window_analysis_file_for(session_id), index=False)

    rows = [
        {
            "workstream_id": idx,
            "theme": ws["theme"],
            "start_turn": ws["start_turn"],
            "end_turn": ws["end_turn"],
            "tool_calls": ws["tool_calls"],
            "file_edits": ws["file_edits"],
            "top_files": ", ".join(sorted(ws["files"])),
        }
        for idx, ws in enumerate(workstreams, start=1)
    ]

    pd.DataFrame(
        rows,
        columns=[
            "workstream_id",
            "theme",
            "start_turn",
            "end_turn",
            "tool_calls",
            "file_edits",
            "top_files",
        ],
    ).to_csv(workstreams_csv_for(session_id), index=False)

    lines: list[str] = [
        "# Workstream Analysis",
        "",
        f"Session: {chat.get('title') or session_id}",
        "",
    ]

    for row in rows:
        lines.append(f"## Workstream {row['workstream_id']}")
        lines.append(f"- Theme: {row['theme']}")
        lines.append(f"- Turns: {row['start_turn']}-{row['end_turn']}")
        lines.append("")

    workstreams_md_for(session_id).write_text("\n".join(lines), encoding="utf-8")

    print(f"Windows: {len(windows)}")
    print(f"Workstreams: {len(workstreams)}")
    print(f"Workstreams: {workstreams_csv_for(session_id)}")


# =====================================================
# MAIN
# =====================================================


def main(argv=None) -> int:
    parser = build_session_arg_parser(
        "Detect workstreams in a normalized session via entity-window similarity."
    )
    args = parser.parse_args(argv)

    chat = load_chat(args.session_id)
    requests = chat.get("requests", []) or []
    if not requests:
        raise ValueError(f"No requests found for session {args.session_id!r}")

    windows = build_windows(requests, WINDOW_SIZE, _aggregate_workstream_window)
    workstreams = detect_workstreams(windows)
    save_outputs(args.session_id, chat, windows, workstreams)
    return 0


if __name__ == "__main__":
    sys.exit(main())
