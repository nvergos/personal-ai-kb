"""
detect_entity_shifts.py

Detect major transitions in conversation focus by comparing
entity distributions across adjacent windows.

Purpose
-------
Identify likely phase boundaries in a session by detecting:

- new entities
- retired entities
- rapidly emerging entities
- rapidly declining entities

Inputs
------
normalized/copilot/<session>.json

Outputs
-------
reports/<session>_entity_shifts.csv
reports/<session>_significant_entity_shifts.csv
reports/<session>_entity_shifts.md
"""

from __future__ import annotations

import json
import math
import sys
from collections import Counter

import pandas as pd
from config import (
    EMERGENCE_THRESHOLD,
    WINDOW_SIZE,
    build_session_arg_parser,
    chat_file_for,
    entity_shifts_csv_for,
    entity_shifts_md_for,
    significant_entity_shifts_csv_for,
)
from entity_utils import extract_entity_tuples
from windows import build_windows, request_text

# ==========================================================
# LOAD
# ==========================================================


def load_chat(session_id: str) -> dict:
    chat_file = chat_file_for(session_id)
    if not chat_file.exists():
        raise FileNotFoundError(
            f"Normalized chat not found for session {session_id!r}: {chat_file}"
        )
    with open(chat_file, encoding="utf-8") as f:
        return json.load(f)


# ==========================================================
# WINDOWS
# ==========================================================


def _aggregate_shift_window(chunk: list[dict]) -> dict:
    counter: Counter = Counter()
    for req in chunk:
        counter.update(extract_entity_tuples(request_text(req)))
    return {"counter": counter}


# ==========================================================
# TF-IDF
# ==========================================================


def compute_weights(windows: list[dict]) -> list[dict]:
    df_counter: Counter = Counter()

    for window in windows:
        for entity in set(window["counter"]):
            df_counter[entity] += 1

    n_windows = len(windows)

    for window in windows:
        weighted: dict = {}
        for entity, tf in window["counter"].items():
            doc_freq = df_counter[entity]
            idf = math.log(1 + (n_windows / (1 + doc_freq)))
            weighted[entity] = round(tf * idf, 3)
        window["weighted"] = weighted

    return windows


# ==========================================================
# SHIFT DETECTION
# ==========================================================


def calculate_shift_score(
    previous: dict,
    current: dict,
    new_entities: set,
    retired_entities: set,
) -> float:
    score = 0.0
    score += sum(current["weighted"].get(entity, 0) for entity in new_entities)
    score += sum(previous["weighted"].get(entity, 0) for entity in retired_entities)
    return round(score, 3)


def _format_entity_names(entity_tuples, limit: int) -> str:
    """Format `(type, name)` tuples as `type:name` strings, sorted, truncated."""
    return "; ".join(
        f"{entity_type}:{name}" for entity_type, name in sorted(entity_tuples)[:limit]
    )


def detect_shifts(windows: list[dict]) -> pd.DataFrame:
    rows: list[dict] = []

    for idx in range(1, len(windows)):
        previous = windows[idx - 1]
        current = windows[idx]

        prev_entities = set(previous["weighted"])
        curr_entities = set(current["weighted"])

        new_entities = curr_entities - prev_entities
        retired_entities = prev_entities - curr_entities
        common = prev_entities & curr_entities

        growth: list[tuple[tuple, float]] = []
        decline: list[tuple[tuple, float]] = []

        for entity in common:
            delta = current["weighted"].get(entity, 0) - previous["weighted"].get(
                entity, 0
            )
            if delta > EMERGENCE_THRESHOLD:
                growth.append((entity, round(delta, 3)))
            elif delta < -EMERGENCE_THRESHOLD:
                decline.append((entity, round(delta, 3)))

        growth.sort(key=lambda x: x[1], reverse=True)
        decline.sort(key=lambda x: x[1])

        shift_score = calculate_shift_score(
            previous, current, new_entities, retired_entities
        )

        rows.append(
            {
                "window": idx + 1,
                "start_turn": current["start_turn"],
                "end_turn": current["end_turn"],
                "shift_score": shift_score,
                "new_entities": _format_entity_names(new_entities, 15),
                "retired_entities": _format_entity_names(retired_entities, 15),
                "emerging_entities": "; ".join(
                    f"{g[0][0]}:{g[0][1]}" for g in growth[:15]
                ),
                "fading_entities": "; ".join(
                    f"{d[0][0]}:{d[0][1]}" for d in decline[:15]
                ),
            }
        )

    return pd.DataFrame(
        rows,
        columns=[
            "window",
            "start_turn",
            "end_turn",
            "shift_score",
            "new_entities",
            "retired_entities",
            "emerging_entities",
            "fading_entities",
        ],
    )


# ==========================================================
# SAVE
# ==========================================================


def save_outputs(session_id: str, chat: dict, shift_df: pd.DataFrame) -> None:
    shift_csv = entity_shifts_csv_for(session_id)
    shift_df.to_csv(shift_csv, index=False)

    if shift_df.empty:
        significant_df = shift_df
    else:
        significant_df = shift_df.sort_values("shift_score", ascending=False).head(15)

    significant_csv = significant_entity_shifts_csv_for(session_id)
    significant_df.to_csv(significant_csv, index=False)

    markdown_file = entity_shifts_md_for(session_id)

    lines: list[str] = [
        "# Entity Shift Analysis",
        "",
        f"Session: {chat.get('title') or session_id}",
        "",
        "## Highest Entity Shift Windows",
        "",
    ]

    for _, row in significant_df.iterrows():
        lines.append(
            f"### Window {row['window']} (Turns {row['start_turn']}-{row['end_turn']})"
        )
        lines.append("")
        lines.append(f"- Shift Score: {row['shift_score']}")
        lines.append(f"- New Entities: {row['new_entities']}")
        lines.append(f"- Retired Entities: {row['retired_entities']}")
        lines.append(f"- Growing Importance: {row['emerging_entities']}")
        lines.append(f"- Declining Importance: {row['fading_entities']}")
        lines.append("")

    markdown_file.write_text("\n".join(lines), encoding="utf-8")

    print(f"Entity Shifts: {shift_csv}")
    print(f"Significant Shifts: {significant_csv}")
    print(f"Markdown Report: {markdown_file}")


# ==========================================================
# MAIN
# ==========================================================


def main(argv=None) -> int:
    parser = build_session_arg_parser(
        "Detect entity distribution shifts across windows of a normalized session."
    )
    args = parser.parse_args(argv)

    chat = load_chat(args.session_id)
    requests = chat.get("requests", []) or []
    if not requests:
        raise ValueError(f"No requests found for session {args.session_id!r}")

    windows = build_windows(requests, WINDOW_SIZE, _aggregate_shift_window)
    windows = compute_weights(windows)
    shift_df = detect_shifts(windows)
    save_outputs(args.session_id, chat, shift_df)
    return 0


if __name__ == "__main__":
    sys.exit(main())
