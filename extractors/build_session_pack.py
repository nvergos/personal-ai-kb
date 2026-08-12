"""
build_session_pack.py

Assemble the final session knowledge pack from all
extractor outputs.

Purpose
-------
Create a single canonical artifact representing
everything known about a session. This is the
contract that downstream stages (linker, LLM
synthesis) consume — it is intentionally the ONLY
input the linker needs from the extraction stage.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pandas as pd
from config import (
    SESSION_PACK_SCHEMA_VERSION,
    TOP_ENTITIES_IN_PACK,
    TOP_ENTITY_SHIFTS_IN_PACK,
    build_session_arg_parser,
    chat_file_for,
    decision_clusters_csv_for,
    entities_file_for,
    entity_shifts_csv_for,
    project_facts_file_for,
    session_pack_file_for,
    workstreams_csv_for,
)

# ==========================================================
# LOADERS
# ==========================================================


def _load_csv(path: Path) -> pd.DataFrame:
    if not path.exists() or path.stat().st_size == 0:
        return pd.DataFrame()
    try:
        return pd.read_csv(path)
    except pd.errors.EmptyDataError:
        return pd.DataFrame()


def _load_json(path: Path):
    if not path.exists() or path.stat().st_size == 0:
        return []
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _load_chat_metadata(session_id: str) -> dict:
    """Load lightweight metadata from the normalized session file."""
    path = chat_file_for(session_id)
    if not path.exists():
        return {}
    try:
        with open(path, encoding="utf-8") as f:
            chat = json.load(f)
    except json.JSONDecodeError:
        return {}
    return {
        "title": chat.get("title"),
        "creation_date": chat.get("creation_date"),
        "last_message_date": chat.get("last_message_date"),
        "request_count": chat.get("request_count"),
        "source_type": chat.get("source_type"),
        "cwd": chat.get("cwd"),
        "repository": chat.get("repository") or chat.get("repository_url"),
        "branch": chat.get("branch"),
        "cwd": chat.get("cwd"),
        "files_touched": chat.get("files_touched") or [],
    }


# ==========================================================
# SUMMARIZERS
# ==========================================================


def top_entities(df: pd.DataFrame, n: int = TOP_ENTITIES_IN_PACK) -> list[dict]:
    if df.empty:
        return []

    return [
        {
            "type": row["entity_type"],
            "name": row["entity_name"],
            "count": int(row["count"]),
        }
        for _, row in df.sort_values("count", ascending=False).head(n).iterrows()
        if isinstance(row["entity_name"], str) and row["entity_name"]
    ]


def extract_artifacts(entity_df: pd.DataFrame) -> list[str]:
    if entity_df.empty:
        return []

    files = entity_df[entity_df["entity_type"] == "FILE"]
    names = (
        files.sort_values("count", ascending=False)["entity_name"]
        .dropna()
        .astype(str)
        .drop_duplicates()
        .tolist()
    )
    return [n for n in names if n]


def _artifact_refs(artifacts: list[str], metadata: dict) -> list[dict]:
    """Resolve artifact names only against exact known paths or explicit URLs."""
    touched = [Path(path) for path in metadata.get("files_touched") or [] if path]
    workspace = Path(metadata["cwd"]) if metadata.get("cwd") else None
    refs: list[dict] = []

    for artifact in artifacts:
        recorded_matches = [path for path in touched if path.name == artifact]
        existing_matches = [path for path in recorded_matches if path.exists()]
        if existing_matches:
            refs.append(
                {
                    "name": artifact,
                    "url": existing_matches[0].as_uri(),
                    "link_type": "local_file",
                    "path": str(existing_matches[0]),
                }
            )
            continue

        workspace_matches: list[Path] = []
        if workspace and workspace.exists() and not Path(artifact).is_absolute():
            direct = workspace / artifact
            if direct.is_file():
                workspace_matches = [direct]
            elif Path(artifact).name == artifact:
                try:
                    workspace_matches = [
                        path for path in workspace.rglob(artifact) if path.is_file()
                    ][:2]
                except OSError:
                    workspace_matches = []

        if len(workspace_matches) == 1:
            path = workspace_matches[0]
            refs.append(
                {
                    "name": artifact,
                    "url": path.as_uri(),
                    "link_type": "workspace_file",
                    "path": str(path),
                }
            )
            continue

        if recorded_matches:
            refs.append(
                {
                    "name": artifact,
                    "url": None,
                    "link_type": "stale_local_path",
                    "path": str(recorded_matches[0]),
                }
            )
            continue

        if artifact.startswith(("http://", "https://")):
            refs.append(
                {"name": artifact, "url": artifact, "link_type": "external_url"}
            )
            continue

        refs.append({"name": artifact, "url": None, "link_type": "unresolved"})

    return refs


def extract_top_symbols(
    entity_df: pd.DataFrame, entity_type: str, n: int = 25
) -> list[str]:
    if entity_df.empty:
        return []
    subset = entity_df[entity_df["entity_type"] == entity_type]
    names = (
        subset.sort_values("count", ascending=False)["entity_name"]
        .dropna()
        .astype(str)
        .drop_duplicates()
        .head(n)
        .tolist()
    )
    return [n for n in names if n]


def extract_themes(project_facts: list[dict]) -> list[str]:
    return sorted({item.get("topic") for item in project_facts if item.get("topic")})


def summarize_workstreams(df: pd.DataFrame) -> list[dict]:
    if df.empty:
        return []

    return [
        {
            "workstream_id": int(row["workstream_id"]),
            "theme": row["theme"] if isinstance(row["theme"], str) else "general",
            "start_turn": int(row["start_turn"]),
            "end_turn": int(row["end_turn"]),
            "tool_calls": int(row.get("tool_calls", 0) or 0),
            "file_edits": int(row.get("file_edits", 0) or 0),
        }
        for _, row in df.iterrows()
    ]


def summarize_entity_shifts(df: pd.DataFrame) -> list[dict]:
    if df.empty:
        return []

    return [
        {
            "window": int(row["window"]),
            "start_turn": int(row["start_turn"]),
            "end_turn": int(row["end_turn"]),
            "shift_score": float(row["shift_score"]),
            "emerging_entities": (
                row.get("emerging_entities")
                if isinstance(row.get("emerging_entities"), str)
                else ""
            ),
            "fading_entities": (
                row.get("fading_entities")
                if isinstance(row.get("fading_entities"), str)
                else ""
            ),
        }
        for _, row in df.sort_values("shift_score", ascending=False)
        .head(TOP_ENTITY_SHIFTS_IN_PACK)
        .iterrows()
    ]


def summarize_decision_clusters(df: pd.DataFrame) -> list[dict]:
    if df.empty:
        return []

    return [
        {
            "topic": row["decision_topic"],
            "decision_count": int(row["decision_count"]),
            "importance": int(row["max_importance"]),
            "decision_types": (
                [x for x in row["decision_types"].split("|") if x]
                if isinstance(row["decision_types"], str)
                else []
            ),
        }
        for _, row in df.iterrows()
    ]


# ==========================================================
# BUILD
# ==========================================================


def build_session_pack(session_id: str) -> dict:
    entity_path = entities_file_for(session_id)
    workstream_path = workstreams_csv_for(session_id)
    entity_shift_path = entity_shifts_csv_for(session_id)
    cluster_path = decision_clusters_csv_for(session_id)
    project_facts_path = project_facts_file_for(session_id)

    entity_df = _load_csv(entity_path)
    workstream_df = _load_csv(workstream_path)
    entity_shift_df = _load_csv(entity_shift_path)
    cluster_df = _load_csv(cluster_path)
    project_facts = _load_json(project_facts_path)

    metadata = _load_chat_metadata(session_id)
    artifacts = extract_artifacts(entity_df)

    # `warnings` records which upstream artifacts were missing so
    # downstream consumers can detect partial packs deterministically
    # instead of silently treating an empty pack as complete.
    warnings: list[str] = []
    if not entity_path.exists():
        warnings.append("entities_missing")
    if not workstream_path.exists():
        warnings.append("workstreams_missing")
    if not entity_shift_path.exists():
        warnings.append("entity_shifts_missing")
    if not cluster_path.exists():
        warnings.append("decision_clusters_missing")
    if not project_facts_path.exists():
        warnings.append("project_facts_missing")

    return {
        "schema_version": SESSION_PACK_SCHEMA_VERSION,
        "session_id": session_id,
        "metadata": metadata,
        "themes": extract_themes(project_facts),
        "artifacts": artifacts,
        "artifact_refs": _artifact_refs(artifacts, metadata),
        "top_functions": extract_top_symbols(entity_df, "FUNCTION"),
        "top_classes": extract_top_symbols(entity_df, "CLASS"),
        "top_fields": extract_top_symbols(entity_df, "FIELD"),
        "top_entities": top_entities(entity_df),
        "workstreams": summarize_workstreams(workstream_df),
        "entity_shifts": summarize_entity_shifts(entity_shift_df),
        "decision_clusters": summarize_decision_clusters(cluster_df),
        "evidence_packs": project_facts,
        "warnings": warnings,
    }


# ==========================================================
# SAVE
# ==========================================================


def save_pack(session_id: str, pack: dict) -> Path:
    output_file = session_pack_file_for(session_id)
    with open(output_file, "w", encoding="utf-8") as f:
        json.dump(pack, f, indent=2, ensure_ascii=False, allow_nan=False)
    return output_file


# ==========================================================
# MAIN
# ==========================================================


def main(argv=None) -> int:
    parser = build_session_arg_parser(
        "Assemble a session pack from all extractor outputs for a session."
    )
    args = parser.parse_args(argv)

    pack = build_session_pack(args.session_id)
    output_file = save_pack(args.session_id, pack)

    print(f"Session Pack: {output_file}")
    print(f"Themes: {len(pack['themes'])}")
    print(f"Artifacts: {len(pack['artifacts'])}")
    print(f"Workstreams: {len(pack['workstreams'])}")
    print(f"Evidence Packs: {len(pack['evidence_packs'])}")
    if pack["warnings"]:
        print(f"Warnings: {', '.join(pack['warnings'])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
