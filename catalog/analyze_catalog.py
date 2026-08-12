"""
analyze_catalog.py

Second stage of the catalog pipeline.

Purpose
-------
Consume `chat_catalog.csv` produced by `build_chat_catalog.py`
and derive:

- workspace-level summary
- classification-split CSVs (project / high_value)
- a human-readable markdown summary

Inputs
------
outputs/chat_catalog.csv

Outputs
-------
outputs/workspace_summary.csv
outputs/project_chats.csv
outputs/high_value_chats.csv
outputs/chat_catalog_summary.md
"""

from __future__ import annotations

import json

import pandas as pd
from config import (
    CATALOG_FILE,
    CATALOG_OVERVIEW,
    CLASSIFICATION_HIGH_VALUE,
    CLASSIFICATION_MINOR,
    CLASSIFICATION_PROJECT,
    HIGH_VALUE_CHATS,
    PROJECT_CHATS,
    SUMMARY_MD,
    WORKSPACE_SUMMARY,
    classify_request_count,
)


def _json_value(value):
    if pd.isna(value):
        return None
    if hasattr(value, "item"):
        return value.item()
    return value


def build_catalog_overview(df: pd.DataFrame) -> dict:
    sessions = []
    for _, row in df.iterrows():
        sessions.append(
            {
                "session_id": _json_value(row.get("session_id")),
                "title": _json_value(row.get("title")) or "Untitled session",
                "classification": _json_value(row.get("classification")),
                "request_count": _json_value(row.get("request_count")) or 0,
                "source_host": _json_value(row.get("source_host")),
                "source_type": _json_value(row.get("source_type")),
                "created_at": _json_value(row.get("created_at")),
                "updated_at": _json_value(row.get("updated_at")),
            }
        )

    counts = df["classification"].value_counts().to_dict() if not df.empty else {}
    return {
        "total_sessions": len(sessions),
        "classification_counts": {
            str(key): int(value) for key, value in counts.items()
        },
        "sessions": sessions,
    }


def load_catalog() -> pd.DataFrame:
    if not CATALOG_FILE.exists():
        raise FileNotFoundError(
            f"Catalog not found: {CATALOG_FILE}. Run build_chat_catalog.py first."
        )

    df = pd.read_csv(CATALOG_FILE)

    # Defensive: if an older catalog file predates the classification
    # column, recompute it in-memory so this stage never crashes.
    if "classification" not in df.columns and "request_count" in df.columns:
        df["classification"] = (
            df["request_count"].fillna(0).astype(int).map(classify_request_count)
        )

    return df


def build_workspace_summary(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return pd.DataFrame(
            columns=[
                "workspace_id",
                "chat_count",
                "total_requests",
                "total_size_mb",
            ]
        )

    stats = (
        df.groupby("workspace_id")
        .agg(
            chat_count=("session_id", "count"),
            total_requests=("request_count", "sum"),
            total_size_mb=("size_mb", "sum"),
        )
        .reset_index()
    )

    return stats.sort_values("total_requests", ascending=False)


def build_markdown_summary(
    df: pd.DataFrame,
    project_df: pd.DataFrame,
    high_value_df: pd.DataFrame,
    minor_df: pd.DataFrame,
    workspace_stats: pd.DataFrame,
) -> str:
    lines: list[str] = []

    lines.append("# Chat Catalog Summary")
    lines.append("")

    lines.append("## Overview")
    lines.append("")

    lines.append(f"- Total Sessions: {len(df):,}")

    if not df.empty:
        lines.append(f"- Sessions With Titles: {int(df['has_title'].sum()):,}")
        lines.append(f"- Sessions With Requests: {int(df['has_requests'].sum()):,}")
        lines.append(f"- Total Requests: {int(df['request_count'].sum()):,}")

    lines.append("")
    lines.append("## Classification")
    lines.append("")
    lines.append(f"- Project Sessions: {len(project_df):,}")
    lines.append(f"- High Value Sessions: {len(high_value_df):,}")
    lines.append(f"- Minor Sessions: {len(minor_df):,}")
    lines.append("")

    if not df.empty:
        largest = df.sort_values("size_mb", ascending=False).iloc[0]
        most_active = df.sort_values("request_count", ascending=False).iloc[0]

        lines.append("## Largest Session")
        lines.append("")
        lines.append(f"- Title: {largest.get('title', '')}")
        lines.append(f"- Size: {largest['size_mb']} MB")
        lines.append(f"- Requests: {largest['request_count']}")
        lines.append("")

        lines.append("## Most Active Session")
        lines.append("")
        lines.append(f"- Title: {most_active.get('title', '')}")
        lines.append(f"- Requests: {most_active['request_count']}")
        lines.append(f"- Size: {most_active['size_mb']} MB")
        lines.append("")

    lines.append("## Top 20 Project Sessions")
    lines.append("")

    for _, row in (
        project_df.sort_values("request_count", ascending=False).head(20).iterrows()
    ):
        lines.append(
            f"- {row.get('title', '')} "
            f"(requests={row['request_count']}, size={row['size_mb']} MB)"
        )

    lines.append("")
    lines.append("## Top Workspaces")
    lines.append("")

    for _, row in workspace_stats.head(10).iterrows():
        lines.append(
            f"- {row['workspace_id']} "
            f"(chats={row['chat_count']}, "
            f"requests={row['total_requests']}, "
            f"size={row['total_size_mb']:.2f} MB)"
        )

    return "\n".join(lines)


def main() -> None:
    df = load_catalog()

    print(f"Loaded {len(df):,} sessions")

    project_df = df[df["classification"] == CLASSIFICATION_PROJECT]
    high_value_df = df[df["classification"] == CLASSIFICATION_HIGH_VALUE]
    minor_df = df[df["classification"] == CLASSIFICATION_MINOR]

    project_df.to_csv(PROJECT_CHATS, index=False)
    high_value_df.to_csv(HIGH_VALUE_CHATS, index=False)

    workspace_stats = build_workspace_summary(df)
    workspace_stats.to_csv(WORKSPACE_SUMMARY, index=False)

    with open(CATALOG_OVERVIEW, "w", encoding="utf-8") as f:
        json.dump(build_catalog_overview(df), f, indent=2, ensure_ascii=False)

    markdown = build_markdown_summary(
        df=df,
        project_df=project_df,
        high_value_df=high_value_df,
        minor_df=minor_df,
        workspace_stats=workspace_stats,
    )

    with open(SUMMARY_MD, "w", encoding="utf-8") as f:
        f.write(markdown)

    print()
    print(f"Summary: {SUMMARY_MD}")
    print(f"Workspace Summary: {WORKSPACE_SUMMARY}")
    print(f"Catalog Overview: {CATALOG_OVERVIEW}")
    print(f"Projects: {PROJECT_CHATS}")
    print(f"High Value Chats: {HIGH_VALUE_CHATS}")


if __name__ == "__main__":
    main()
