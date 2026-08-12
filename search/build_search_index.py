"""
build_search_index.py

Build a SQLite FTS5 full-text search index over the knowledge base:

- Raw conversation turns (normalized/copilot/*.json)
- Curated evidence excerpts (outputs/session_packs/*.json)
- Project summaries (outputs/project_graph/projects.json)

Output
------
outputs/kb_search_index.db (single FTS5 virtual table: kb_search)

The index is always rebuilt from scratch (the KB is small enough - tens
of sessions - that this is fast, and it keeps the logic simple: no
incremental-index bookkeeping to get wrong).
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from config import (
    ANALYSIS_SCOPE_FILE,
    INDEX_DB,
    NORMALIZED_DIR,
    PROJECTS_FILE,
    SESSION_PACK_DIR,
)


def _selected_ids() -> set[str] | None:
    if not ANALYSIS_SCOPE_FILE.exists():
        return None
    try:
        return set(
            json.loads(ANALYSIS_SCOPE_FILE.read_text(encoding="utf-8")).get(
                "session_ids", []
            )
        )
    except (OSError, json.JSONDecodeError):
        return None


def _create_schema(conn: sqlite3.Connection) -> None:
    conn.execute("DROP TABLE IF EXISTS kb_search")
    conn.execute(
        """
        CREATE VIRTUAL TABLE kb_search USING fts5(
            content,
            kind UNINDEXED,
            session_id UNINDEXED,
            ref UNINDEXED,
            title UNINDEXED
        )
        """
    )


def _index_turns(conn: sqlite3.Connection) -> int:
    count = 0
    selected_ids = _selected_ids()
    for session_file in sorted(NORMALIZED_DIR.glob("*.json")):
        if selected_ids is not None and session_file.stem not in selected_ids:
            continue
        try:
            data = json.loads(session_file.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            continue

        session_id = data.get("session_id", session_file.stem)
        title = data.get("title") or session_id

        for request in data.get("requests", []):
            user_message = request.get("user_message") or ""
            assistant_text = request.get("assistant_text") or ""
            content = f"{user_message}\n{assistant_text}".strip()
            if not content:
                continue

            conn.execute(
                "INSERT INTO kb_search (content, kind, session_id, ref, title) "
                "VALUES (?, 'turn', ?, ?, ?)",
                (content, session_id, str(request.get("turn_number", "")), title),
            )
            count += 1

    return count


def _index_evidence(conn: sqlite3.Connection) -> int:
    count = 0
    selected_ids = _selected_ids()
    for pack_file in sorted(SESSION_PACK_DIR.glob("*.json")):
        if selected_ids is not None and pack_file.stem not in selected_ids:
            continue
        try:
            data = json.loads(pack_file.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            continue

        session_id = data.get("session_id", pack_file.stem)
        title = (data.get("metadata") or {}).get("title") or session_id

        for evidence in data.get("evidence_packs", []):
            topic = evidence.get("topic", "")
            excerpts = evidence.get("representative_excerpts", []) or []
            content = f"{topic}\n" + "\n".join(excerpts)
            if not content.strip():
                continue

            conn.execute(
                "INSERT INTO kb_search (content, kind, session_id, ref, title) "
                "VALUES (?, 'evidence', ?, ?, ?)",
                (content, session_id, topic, title),
            )
            count += 1

    return count


def _index_projects(conn: sqlite3.Connection) -> int:
    if not PROJECTS_FILE.exists():
        return 0

    try:
        projects = json.loads(PROJECTS_FILE.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return 0

    count = 0
    for project in projects:
        project_id = project.get("project_id", "")
        title = project.get("project_name", project_id)
        themes = project.get("themes", []) or []
        artifacts = project.get("artifacts", []) or []
        content = f"{title}\n" + " ".join(themes) + "\n" + " ".join(artifacts)

        conn.execute(
            "INSERT INTO kb_search (content, kind, session_id, ref, title) "
            "VALUES (?, 'project', '', ?, ?)",
            (content, project_id, title),
        )
        count += 1

    return count


def build_index(index_db: Path = INDEX_DB) -> dict:
    conn = sqlite3.connect(index_db)
    try:
        _create_schema(conn)

        turn_count = _index_turns(conn)
        evidence_count = _index_evidence(conn)
        project_count = _index_projects(conn)

        conn.commit()
    finally:
        conn.close()

    return {
        "turns_indexed": turn_count,
        "evidence_indexed": evidence_count,
        "projects_indexed": project_count,
        "total_indexed": turn_count + evidence_count + project_count,
        "index_db": str(index_db),
    }


def main() -> None:
    print()
    print("=" * 60)
    print("SEARCH INDEX BUILD")
    print("=" * 60)
    print()

    stats = build_index()

    print(f"Turns indexed:     {stats['turns_indexed']:,}")
    print(f"Evidence indexed:  {stats['evidence_indexed']:,}")
    print(f"Projects indexed:  {stats['projects_indexed']:,}")
    print(f"Total:             {stats['total_indexed']:,}")
    print()
    print(f"Index: {stats['index_db']}")


if __name__ == "__main__":
    main()
