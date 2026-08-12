"""
extract_decisions.py

Extract decision-oriented conversation segments from a
normalized session.
"""

from __future__ import annotations

import json
import sys

import pandas as pd
from config import (
    build_session_arg_parser,
    chat_file_for,
    decisions_file_for,
)
from decision_rules import (
    DECISION_PATTERNS,
    IMPORTANT_TERMS,
    TOPIC_RULES,
)
from windows import request_text


def load_chat(session_id: str) -> dict:
    chat_file = chat_file_for(session_id)
    if not chat_file.exists():
        raise FileNotFoundError(
            f"Normalized chat not found for session {session_id!r}: {chat_file}"
        )
    with open(chat_file, encoding="utf-8") as f:
        return json.load(f)


def infer_topic(text: str) -> str:
    text = text.lower()
    for topic, keywords in TOPIC_RULES.items():
        if any(keyword in text for keyword in keywords):
            return topic
    return "general"


def classify_decision_types(text: str) -> list[str]:
    text = text.lower()
    matches: list[str] = []
    for decision_type, keywords in DECISION_PATTERNS.items():
        if any(keyword in text for keyword in keywords):
            matches.append(decision_type)
    return matches


def importance_score(text: str) -> int:
    text = text.lower()
    score = 1
    for term, weight in IMPORTANT_TERMS.items():
        if term in text:
            score += weight
    return score


def build_decision_dataframe(requests: list[dict]) -> pd.DataFrame:
    rows: list[dict] = []
    decision_id = 1

    for request in requests:
        text = request_text(request)
        if not text:
            continue

        decision_types = classify_decision_types(text)
        if not decision_types:
            continue

        rows.append(
            {
                "decision_id": decision_id,
                "turn_number": request.get("turn_number"),
                "decision_topic": infer_topic(text),
                "decision_types": "|".join(sorted(decision_types)),
                "importance_score": importance_score(text),
                "confidence_score": len(decision_types),
                "excerpt": text[:2000],
            }
        )
        decision_id += 1

    return pd.DataFrame(
        rows,
        columns=[
            "decision_id",
            "turn_number",
            "decision_topic",
            "decision_types",
            "importance_score",
            "confidence_score",
            "excerpt",
        ],
    )


def main(argv=None) -> int:
    parser = build_session_arg_parser(
        "Extract decision-oriented segments from a normalized session."
    )
    args = parser.parse_args(argv)

    chat = load_chat(args.session_id)
    requests = chat.get("requests", []) or []
    if not requests:
        raise ValueError(f"No requests found for session {args.session_id!r}")

    decisions_df = build_decision_dataframe(requests)
    output_file = decisions_file_for(args.session_id)
    decisions_df.to_csv(output_file, index=False)
    print(f"Decisions: {output_file} ({len(decisions_df)} rows)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
