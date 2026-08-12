"""
extract_project_facts.py

Generate evidence packs from clustered decisions.

Empty inputs produce an empty (`[]`) facts file rather than
failing, so short sessions with no detected decisions still
produce a complete downstream session pack.
"""

from __future__ import annotations

import json
import re
import sys

import pandas as pd
from config import (
    build_session_arg_parser,
    decision_clusters_csv_for,
    decisions_file_for,
    project_facts_file_for,
)


def _read_csv_safe(path) -> pd.DataFrame:
    if not path.exists() or path.stat().st_size == 0:
        return pd.DataFrame()
    try:
        return pd.read_csv(path)
    except pd.errors.EmptyDataError:
        return pd.DataFrame()


def clean_excerpt(text) -> str:
    text = str(text)
    text = re.sub(r"\s+", " ", text)
    return text[:600]


def build_project_facts(decisions: pd.DataFrame, clusters: pd.DataFrame) -> list[dict]:
    topics: list[dict] = []

    if clusters.empty:
        return topics

    for _, cluster in clusters.iterrows():
        topic = cluster["decision_topic"]

        topic_df = (
            decisions[decisions["decision_topic"] == topic]
            if not decisions.empty
            else pd.DataFrame()
        )

        examples: list[str] = []
        if not topic_df.empty:
            ordered = topic_df.sort_values(
                ["importance_score", "confidence_score"], ascending=False
            )["excerpt"]

            for excerpt in ordered:
                candidate = clean_excerpt(excerpt)
                if candidate not in examples:
                    examples.append(candidate)
                if len(examples) >= 10:
                    break

        topics.append(
            {
                "topic": topic,
                "importance": int(cluster["max_importance"]),
                "evidence_count": int(cluster["decision_count"]),
                "turn_range": {
                    "first": int(cluster["first_turn"]),
                    "last": int(cluster["last_turn"]),
                },
                "decision_types": sorted(
                    {
                        x.strip()
                        for x in (
                            cluster["decision_types"].split("|")
                            if isinstance(cluster["decision_types"], str)
                            else []
                        )
                        if x.strip()
                    }
                ),
                "representative_excerpts": examples,
            }
        )

    return topics


def main(argv=None) -> int:
    parser = build_session_arg_parser(
        "Build evidence packs from clustered decisions for a session."
    )
    args = parser.parse_args(argv)

    decisions = _read_csv_safe(decisions_file_for(args.session_id))
    clusters = _read_csv_safe(decision_clusters_csv_for(args.session_id))

    facts = build_project_facts(decisions, clusters)

    output_file = project_facts_file_for(args.session_id)
    with open(output_file, "w", encoding="utf-8") as f:
        json.dump(facts, f, indent=2, ensure_ascii=False)

    print(f"Project Facts: {output_file} ({len(facts)} topics)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
