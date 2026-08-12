"""
extract_entities.py

Extract frequently referenced entities from a normalized session.

Purpose
-------
Identify:

- files
- functions
- classes
- fields

that appear throughout the conversation.

Inputs
------
normalized/copilot/<session>.json

Outputs
-------
reports/<session>_entities.csv
"""

from __future__ import annotations

import json
import sys
from collections import Counter

import pandas as pd
from config import build_session_arg_parser, chat_file_for, entities_file_for
from entity_utils import extract_entity_tuples
from windows import request_text


def load_chat(session_id: str) -> dict:
    chat_file = chat_file_for(session_id)
    if not chat_file.exists():
        raise FileNotFoundError(
            f"Normalized chat not found for session {session_id!r}: {chat_file}"
        )

    with open(chat_file, encoding="utf-8") as f:
        return json.load(f)


def build_entity_dataframe(requests: list[dict]) -> pd.DataFrame:
    counter: Counter = Counter()

    for request in requests:
        counter.update(extract_entity_tuples(request_text(request)))

    rows = [
        {
            "entity_type": entity_type,
            "entity_name": entity_name,
            "count": count,
        }
        for (entity_type, entity_name), count in counter.items()
    ]

    df = pd.DataFrame(rows, columns=["entity_type", "entity_name", "count"])

    if df.empty:
        return df

    return df.sort_values("count", ascending=False)


def save_entities(session_id: str, df: pd.DataFrame) -> None:
    output_file = entities_file_for(session_id)
    df.to_csv(output_file, index=False)
    print(f"Entities: {output_file}")


def main(argv=None) -> int:
    parser = build_session_arg_parser(
        "Extract frequently referenced entities from a normalized session."
    )
    args = parser.parse_args(argv)

    chat = load_chat(args.session_id)

    requests = chat.get("requests", []) or []
    if not requests:
        raise ValueError(f"No requests found for session {args.session_id!r}")

    df = build_entity_dataframe(requests)
    save_entities(args.session_id, df)
    return 0


if __name__ == "__main__":
    sys.exit(main())
