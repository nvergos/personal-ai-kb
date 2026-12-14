"""
normalize_session_store.py

Normalize a GitHub Copilot session stored in session-store.db - the
newer, SQLite-backed session/turn/checkpoint store used by current VS
Code builds - into the same canonical schema produced by
normalize_session.py for the legacy chatSessions/*.json format.

Why this exists
----------------
Recent VS Code builds record chat activity into session-store.db
(tables: sessions, turns, checkpoints, session_files, session_refs)
instead of - or in addition to - per-workspace chatSessions/*.json
files. Without this module, the pipeline would silently miss any
session that only exists in that store.

Known limitation
----------------
`session_files` (tool invocations) in this store is not attributed to
a specific `turn_index`, so per-turn `tool_calls` / `file_edit_count`
are always empty/zero here. A session-level `tool_usage` summary and
`files_touched` list are provided instead so that information isn't
lost entirely - just not attributable to a single turn.

Enrichment
----------
`checkpoints` (pre-written title/overview/work_done/next_steps summaries,
written e.g. on context-compaction) and `session_refs` (PR/issue
references mentioned in the session) are also pulled in as extra
session-level fields when present, since both are high-value data this
store uniquely provides.

Output
------
normalized/copilot/<session_id>.json (same directory and schema as
normalize_session.py, so extractors need no changes)
"""

from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path, PurePosixPath, PureWindowsPath

_SAFE_SESSION_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,254}$")


def _validate_session_id(session_id: object) -> str:
    value = str(session_id)
    if not _SAFE_SESSION_ID.fullmatch(value):
        raise ValueError(
            "Session id must contain only letters, numbers, dots, underscores, "
            f"or hyphens (maximum 255 characters); got {value!r}."
        )
    return value


def _portable_basename(value: object) -> str:
    """Return the final component of either a POSIX or Windows path/URL."""

    text = str(value).rstrip("/\\")
    if "\\" in text:
        return PureWindowsPath(text).name
    return PurePosixPath(text).name


def _rows(cur: sqlite3.Cursor, query: str, params: tuple = ()) -> list[dict]:
    cur.execute(query, params)
    columns = [description[0] for description in cur.description]
    return [dict(zip(columns, row, strict=True)) for row in cur.fetchall()]


def _rows_if_table_exists(
    cur: sqlite3.Cursor, table: str, query: str, params: tuple = ()
) -> list[dict]:
    """
    Like `_rows`, but returns [] instead of raising when `table` doesn't
    exist. Older session-store.db schema versions may not have the
    `checkpoints` / `session_refs` tables yet.
    """
    cur.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)
    )
    if cur.fetchone() is None:
        return []
    return _rows(cur, query, params)


def _session_store_title(session_row: dict) -> str | None:
    summary = session_row.get("summary")
    if summary:
        return summary

    repository = session_row.get("repository")
    if repository:
        name = repository.rstrip("/\\")
        name = name.removesuffix(".git")
        name = _portable_basename(name)
        branch = session_row.get("branch")
        return f"{name} ({branch})" if branch else name

    cwd = session_row.get("cwd")
    if cwd:
        return _portable_basename(cwd)

    return None


def normalize_session_store_session(db_path: Path, session_id: str) -> dict:
    session_id = _validate_session_id(session_id)
    conn = sqlite3.connect(f"{db_path.resolve().as_uri()}?mode=ro", uri=True)
    try:
        cur = conn.cursor()

        # SELECT * because the VS Code and Copilot CLI stores have slightly
        # different `sessions` columns (e.g. only VS Code has agent_name).
        session_rows = _rows(
            cur,
            "SELECT * FROM sessions WHERE id = ?",
            (session_id,),
        )
        if not session_rows:
            raise ValueError(f"Session {session_id!r} not found in {db_path}")
        session_row = session_rows[0]

        turn_rows = _rows(
            cur,
            "SELECT turn_index, user_message, assistant_response, timestamp "
            "FROM turns WHERE session_id = ? ORDER BY turn_index",
            (session_id,),
        )

        tool_rows = _rows_if_table_exists(
            cur,
            "session_files",
            "SELECT file_path, tool_name FROM session_files WHERE session_id = ?",
            (session_id,),
        )

        checkpoint_rows = _rows_if_table_exists(
            cur,
            "checkpoints",
            "SELECT checkpoint_number, title, overview, work_done, "
            "technical_details, important_files, next_steps FROM checkpoints "
            "WHERE session_id = ? ORDER BY checkpoint_number",
            (session_id,),
        )

        ref_rows = _rows_if_table_exists(
            cur,
            "session_refs",
            "SELECT ref_type, ref_value FROM session_refs WHERE session_id = ?",
            (session_id,),
        )
    finally:
        conn.close()

    tool_usage: dict[str, int] = {}
    for tool_row in tool_rows:
        name = tool_row.get("tool_name") or "unknown"
        tool_usage[name] = tool_usage.get(name, 0) + 1

    normalized = {
        "source_type": "github_copilot_session_store",
        "session_id": session_id,
        "title": _session_store_title(session_row),
        "creation_date": session_row.get("created_at"),
        "last_message_date": session_row.get("updated_at"),
        "request_count": len(turn_rows),
        "requests": [],
        # Extra session-level context this store carries that the legacy
        # chatSessions/*.json format doesn't.
        "repository": session_row.get("repository"),
        "branch": session_row.get("branch"),
        "cwd": session_row.get("cwd"),
        "tool_usage": tool_usage,
        "files_touched": sorted(
            {row["file_path"] for row in tool_rows if row.get("file_path")}
        ),
        "checkpoints": checkpoint_rows,
        "refs": [
            {"ref_type": row.get("ref_type"), "ref_value": row.get("ref_value")}
            for row in ref_rows
        ],
    }

    for turn in turn_rows:
        normalized["requests"].append(
            {
                "turn_number": (turn.get("turn_index") or 0) + 1,
                "request_id": None,
                "response_id": None,
                "timestamp": turn.get("timestamp"),
                "model_id": None,
                "user_message": turn.get("user_message"),
                "assistant_text": turn.get("assistant_response"),
                "tool_calls": [],
                "tool_call_count": 0,
                "file_edit_count": 0,
                "citation_count": 0,
                "content_reference_count": 0,
                "followup_count": 0,
            }
        )

    return normalized


def normalize_to_file(db_path: Path, session_id: str, output_dir: Path) -> Path:
    normalized = normalize_session_store_session(db_path, session_id)

    output_dir.mkdir(parents=True, exist_ok=True)
    output_file = output_dir / f"{normalized['session_id']}.json"

    with open(output_file, "w", encoding="utf-8") as f:
        json.dump(normalized, f, indent=2, ensure_ascii=False)

    return output_file
