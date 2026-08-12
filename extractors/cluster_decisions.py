"""
cluster_decisions.py

Aggregate extracted decisions into project-level topics.

Empty / missing decision files are handled gracefully so that
short sessions with no extracted decisions do not break the
downstream pipeline stages.
"""

from __future__ import annotations

import sys

import pandas as pd
from config import (
    build_session_arg_parser,
    decision_clusters_csv_for,
    decision_clusters_md_for,
    decisions_file_for,
)

_CLUSTER_COLUMNS = [
    "decision_topic",
    "decision_count",
    "decision_types",
    "max_importance",
    "first_turn",
    "last_turn",
    "representative_examples",
]


def _read_decisions(path) -> pd.DataFrame:
    if not path.exists() or path.stat().st_size == 0:
        return pd.DataFrame()
    try:
        return pd.read_csv(path)
    except pd.errors.EmptyDataError:
        return pd.DataFrame()


def representative_examples(topic_df: pd.DataFrame, n: int = 5) -> list[str]:
    topic_df = topic_df.sort_values(
        ["importance_score", "confidence_score"], ascending=False
    )
    return topic_df["excerpt"].head(n).tolist()


def unique_types(series: pd.Series) -> str:
    values: list[str] = []
    for item in series:
        values.extend(str(item).split("|"))
    return "|".join(sorted({v for v in values if v}))


def build_clusters(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return pd.DataFrame(columns=_CLUSTER_COLUMNS)

    rows: list[dict] = []
    for topic in sorted(df["decision_topic"].dropna().unique()):
        topic_df = df[df["decision_topic"] == topic]

        rows.append(
            {
                "decision_topic": topic,
                "decision_count": len(topic_df),
                "decision_types": unique_types(topic_df["decision_types"]),
                "max_importance": int(topic_df["importance_score"].max()),
                "first_turn": int(topic_df["turn_number"].min()),
                "last_turn": int(topic_df["turn_number"].max()),
                "representative_examples": "\n\n".join(
                    representative_examples(topic_df)
                ),
            }
        )

    return pd.DataFrame(rows, columns=_CLUSTER_COLUMNS)


def write_markdown(session_id: str, cluster_df: pd.DataFrame):
    output_md = decision_clusters_md_for(session_id)

    lines: list[str] = ["# Decision Clusters", ""]

    if cluster_df.empty:
        lines.append("_No decisions detected._")
    else:
        for _, row in cluster_df.iterrows():
            lines.append(f"## {row['decision_topic']}")
            lines.append("")
            lines.append(f"- Decisions: {row['decision_count']}")
            lines.append(f"- Importance: {row['max_importance']}")
            lines.append(f"- Types: {row['decision_types']}")
            lines.append("")
            lines.append(row["representative_examples"])
            lines.append("")

    output_md.write_text("\n".join(lines), encoding="utf-8")
    return output_md


def main(argv=None) -> int:
    parser = build_session_arg_parser(
        "Cluster extracted decisions by topic for a session."
    )
    args = parser.parse_args(argv)

    decisions_path = decisions_file_for(args.session_id)
    clusters_path = decision_clusters_csv_for(args.session_id)

    df = _read_decisions(decisions_path)

    cluster_df = build_clusters(df)
    if not cluster_df.empty:
        cluster_df = cluster_df.sort_values(
            ["max_importance", "decision_count"], ascending=False
        )

    cluster_df.to_csv(clusters_path, index=False)
    markdown_file = write_markdown(args.session_id, cluster_df)

    print(f"Clusters: {clusters_path} ({len(cluster_df)} rows)")
    print(f"Markdown: {markdown_file}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
