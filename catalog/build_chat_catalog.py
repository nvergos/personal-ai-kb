"""
build_chat_catalog.py

Build a catalog of all discovered GitHub Copilot chat sessions.

Purpose
-------
Scan VS Code workspace chat session files and create a
canonical session inventory for downstream processing.

This script does NOT:

- parse conversation content in detail
- extract decisions
- perform NLP
- build summaries

It only inventories sessions, plus assigns a coarse
`classification` bucket used by downstream stages
(catalog/analyze_catalog.py -> normalize -> extractors).

Input
-----
workspaceStorage/**/chatSessions/*.json (local machine, legacy format)
discovery/remote_cache/<host>/workspaceStorage/**/chatSessions/*.json
    (any hosts synced by discovery/inventory_remote_sessions.py)
globalStorage/github.copilot-chat/session-store.db (local machine, current
    format - see normalize/normalize_session_store.py for why this exists)
discovery/remote_cache/<host>/globalStorage/github.copilot-chat/session-store.db

Outputs
-------
outputs/chat_catalog.csv
outputs/catalog_errors.csv
"""

from __future__ import annotations

import json
import sqlite3
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath, PureWindowsPath

import pandas as pd
from config import (
    CATALOG_FILE,
    ERROR_FILE,
    SESSION_STORE_PREFIX,
    classify_request_count,
    discover_session_store_dbs,
    discover_workspace_roots,
)

CATALOG_COLUMNS = [
    "source_type",
    "source_host",
    "session_id",
    "workspace_id",
    "title",
    "has_title",
    "request_count",
    "has_requests",
    "classification",
    "created_ms",
    "updated_ms",
    "created_at",
    "updated_at",
    "size_bytes",
    "size_mb",
    "source_file",
]
ERROR_COLUMNS = ["file", "error"]


def _portable_basename(value: object) -> str:
    text = str(value).rstrip("/\\")
    if "\\" in text:
        return PureWindowsPath(text).name
    return PurePosixPath(text).name


def extract_workspace_id(chat_file: Path) -> str:
    """
    Extract VS Code workspace ID from the file path.

    Example:

    workspaceStorage/
        abc123/
            chatSessions/
                xyz.json

    -> abc123
    """

    parts = chat_file.parts

    try:
        idx = parts.index("workspaceStorage")
        return parts[idx + 1]

    except Exception:
        return ""


def safe_load_json(path: Path):
    with open(
        path,
        encoding="utf-8",
    ) as f:
        return json.load(f)


def resolve_remote_host(chat_file: Path, default_host: str) -> str:
    """
    VS Code Remote-SSH sessions store their chat data on the CLIENT
    machine (under the same local workspaceStorage tree), not on the
    remote host - the workspace is just tagged with a
    `vscode-remote://ssh-remote+<host>/<path>` folder URI instead of a
    plain local path. Detect that here so these sessions are attributed
    to the actual VM they came from instead of a generic "local" tag.
    """
    workspace_json = chat_file.parent.parent / "workspace.json"

    if not workspace_json.exists():
        return default_host

    try:
        data = json.loads(workspace_json.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default_host

    folder = data.get("folder")
    if not isinstance(folder, str) or not folder.startswith("vscode-remote://"):
        return default_host

    authority = folder[len("vscode-remote://") :].split("/", 1)[0]
    authority = urllib.parse.unquote(authority)

    authority = authority.removeprefix("ssh-remote+")

    return authority or default_host


def epoch_ms_to_iso(epoch_ms):
    if epoch_ms is None:
        return None

    try:
        return datetime.fromtimestamp(epoch_ms / 1000, tz=timezone.utc).isoformat()

    except Exception:
        return None


def extract_session_metadata(
    chat_file: Path,
    source_host: str = "local",
) -> dict:
    data = safe_load_json(chat_file)

    request_count = 0

    if isinstance(data, dict):
        requests = data.get("requests", [])

        if isinstance(
            requests,
            list,
        ):
            request_count = len(requests)

    stat = chat_file.stat()

    title = None

    if isinstance(data, dict):
        title = (
            data.get("title") or data.get("chatTitle") or data.get("customTitle") or ""
        )

    created_ms = None
    updated_ms = None

    if isinstance(data, dict):
        created_ms = (
            data.get("creationDate") or data.get("createdAt") or data.get("createdAtMs")
        )

        updated_ms = (
            data.get("lastMessageDate")
            or data.get("lastUpdatedAt")
            or data.get("updatedAt")
        )

    session_id = chat_file.stem

    resolved_host = resolve_remote_host(chat_file, source_host)

    return {
        "source_type": "copilot",
        "source_host": resolved_host,
        "session_id": session_id,
        "workspace_id": extract_workspace_id(chat_file),
        "title": title,
        "has_title": bool(str(title).strip()),
        "request_count": request_count,
        "has_requests": request_count > 0,
        "classification": classify_request_count(request_count),
        "created_ms": created_ms,
        "updated_ms": updated_ms,
        "created_at": epoch_ms_to_iso(created_ms),
        "updated_at": epoch_ms_to_iso(updated_ms),
        "size_bytes": stat.st_size,
        "size_mb": round(
            stat.st_size / 1024 / 1024,
            3,
        ),
        "source_file": str(chat_file),
    }


def discover_chat_files() -> list[tuple[Path, str]]:
    """Return (chat_file, source_host) pairs across all configured roots."""
    pattern = "chatSessions/*.json"

    found: list[tuple[Path, str]] = []
    for root, source_host in discover_workspace_roots():
        if not root.exists():
            continue
        found.extend((path, source_host) for path in root.rglob(pattern))

    return sorted(found, key=lambda item: item[0])


def _iso_to_epoch_ms(iso_timestamp):
    if not iso_timestamp:
        return None
    try:
        return int(
            datetime.fromisoformat(iso_timestamp.replace("Z", "+00:00")).timestamp()
            * 1000
        )
    except (ValueError, AttributeError):
        return None


def _session_store_title(session_row: dict) -> str:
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

    return ""


def discover_session_store_sessions() -> list[tuple[Path, str, str]]:
    """Return (db_path, session_id, source_host) triples across all configured DBs."""
    found: list[tuple[Path, str, str]] = []

    for db_path, source_host in discover_session_store_dbs():
        try:
            conn = sqlite3.connect(f"{db_path.resolve().as_uri()}?mode=ro", uri=True)
            cur = conn.cursor()
            cur.execute("SELECT id FROM sessions")
            found.extend((db_path, row[0], source_host) for row in cur.fetchall())
            conn.close()
        except sqlite3.Error:
            continue

    return found


def extract_session_store_metadata(
    db_path: Path,
    session_id: str,
    source_host: str,
) -> dict:
    conn = sqlite3.connect(f"{db_path.resolve().as_uri()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        cur = conn.cursor()
        cur.execute(
            "SELECT cwd, repository, branch, summary, agent_name, "
            "created_at, updated_at FROM sessions WHERE id = ?",
            (session_id,),
        )
        session_row = cur.fetchone()
        session_row = dict(session_row) if session_row else {}

        cur.execute(
            "SELECT COUNT(*) FROM turns WHERE session_id = ?",
            (session_id,),
        )
        request_count = cur.fetchone()[0]
    finally:
        conn.close()

    title = _session_store_title(session_row)
    created_ms = _iso_to_epoch_ms(session_row.get("created_at"))
    updated_ms = _iso_to_epoch_ms(session_row.get("updated_at"))
    stat = db_path.stat()

    return {
        "source_type": "copilot_session_store",
        "source_host": source_host,
        "session_id": session_id,
        "workspace_id": session_row.get("repository") or session_row.get("cwd") or "",
        "title": title,
        "has_title": bool(title.strip()),
        "request_count": request_count,
        "has_requests": request_count > 0,
        "classification": classify_request_count(request_count),
        "created_ms": created_ms,
        "updated_ms": updated_ms,
        "created_at": epoch_ms_to_iso(created_ms),
        "updated_at": epoch_ms_to_iso(updated_ms),
        "size_bytes": stat.st_size,
        "size_mb": round(stat.st_size / 1024 / 1024, 3),
        "source_file": f"{SESSION_STORE_PREFIX}{db_path}::{session_id}",
    }


def build_catalog():
    rows = []

    errors = []

    chat_files = discover_chat_files()

    print(f"Discovered {len(chat_files):,} chat files")

    for idx, (chat_file, source_host) in enumerate(
        chat_files,
        start=1,
    ):
        if idx % 500 == 0:
            print(f"Processed {idx:,} / {len(chat_files):,}")

        try:
            rows.append(extract_session_metadata(chat_file, source_host))

        except Exception as exc:
            errors.append(
                {
                    "file": str(chat_file),
                    "error": str(exc),
                }
            )

    session_store_sessions = discover_session_store_sessions()

    print(f"Discovered {len(session_store_sessions):,} session-store sessions")

    for db_path, session_id, source_host in session_store_sessions:
        try:
            rows.append(
                extract_session_store_metadata(db_path, session_id, source_host)
            )

        except Exception as exc:
            errors.append(
                {
                    "file": f"{db_path}::{session_id}",
                    "error": str(exc),
                }
            )

    catalog_df = pd.DataFrame(rows, columns=CATALOG_COLUMNS)

    duplicate_count = 0
    if not catalog_df.empty and "session_id" in catalog_df.columns:
        duplicate_count = int(catalog_df.duplicated(subset="session_id").sum())
        if duplicate_count:
            # A session_id could in theory be recorded by both the legacy
            # chatSessions/*.json scan and session-store.db (e.g. during a
            # future VS Code migration window). Prefer the session_store
            # row since it tends to carry richer/more current data.
            catalog_df["_source_rank"] = (
                catalog_df["source_type"] == "copilot_session_store"
            ).astype(int)
            catalog_df = (
                catalog_df.sort_values("_source_rank", ascending=False)
                .drop_duplicates(subset="session_id", keep="first")
                .drop(columns="_source_rank")
            )

    if not catalog_df.empty and "updated_ms" in catalog_df.columns:
        catalog_df = catalog_df.sort_values(
            "updated_ms",
            ascending=False,
            na_position="last",
        )

    catalog_df.to_csv(
        CATALOG_FILE,
        index=False,
    )

    pd.DataFrame(errors, columns=ERROR_COLUMNS).to_csv(
        ERROR_FILE,
        index=False,
    )

    print()
    print(f"Sessions: {len(catalog_df):,}")

    if duplicate_count:
        print(f"Duplicate session_ids resolved: {duplicate_count:,}")

    print(f"Errors: {len(errors):,}")

    print(f"Catalog: {CATALOG_FILE}")

    print(f"Errors: {ERROR_FILE}")


def main():
    build_catalog()


if __name__ == "__main__":
    main()
