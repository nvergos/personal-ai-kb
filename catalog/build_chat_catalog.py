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
workspaceStorage/**/chatSessions/*.jsonl (local machine, current VS Code
    mutation-log format - see normalize/chat_session_log.py)
workspaceStorage/**/chatSessions/*.json (local machine, legacy format)
discovery/remote_cache/<host>/workspaceStorage/**/chatSessions/*.json[l]
    (any hosts synced by discovery/inventory_remote_sessions.py)
globalStorage/github.copilot-chat/session-store.db (VS Code's SQLite
    session index - see normalize/normalize_session_store.py)
~/.copilot/session-store.db (GitHub Copilot CLI / agent sessions)
discovery/remote_cache/<host>/... (the same stores synced from remote hosts)

Outputs
-------
outputs/chat_catalog.csv
outputs/catalog_errors.csv
"""

from __future__ import annotations

import ipaddress
import json
import sqlite3
import sys
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath, PureWindowsPath

import pandas as pd
from config import (
    CATALOG_FILE,
    CHAT_METADATA_CACHE,
    ERROR_FILE,
    SESSION_STORE_PREFIX,
    SOURCE_TYPE_SESSION_STORE,
    SSH_CONFIG_FILE,
    classify_request_count,
    discover_session_store_dbs,
    discover_workspace_roots,
)

# The chat-file reader is shared with the normalize stage.
sys.path.append(str(Path(__file__).resolve().parent.parent / "normalize"))
from chat_session_log import (  # noqa: E402
    last_request_timestamp,
    load_chat_session,
)

CHAT_FILE_PATTERNS = ("chatSessions/*.jsonl", "chatSessions/*.json")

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
    # session-store.db reference for a session whose chat file won the
    # de-duplication; normalize uses it to add files/refs/checkpoints.
    "session_store_ref",
]
ERROR_COLUMNS = ["file", "error"]

# Metadata fields computed from a chat file's content (cached by size/mtime
# because replaying large .jsonl logs is expensive).
_CONTENT_FIELDS = ("title", "request_count", "created_ms", "updated_ms")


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


def load_ssh_host_aliases(config_path: Path) -> dict[str, str]:
    """Map each literal `Host` alias in an OpenSSH config to its `HostName`."""
    try:
        lines = config_path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        return {}

    aliases: dict[str, str] = {}
    current: list[str] = []

    for raw in lines:
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        keyword, _, value = line.replace("=", " ", 1).partition(" ")
        keyword = keyword.lower()
        value = value.strip()

        if keyword in ("host", "match"):
            current = (
                [a.lower() for a in value.split() if not any(c in a for c in "*?!")]
                if keyword == "host"
                else []
            )
        elif keyword == "hostname" and value:
            for alias in current:
                aliases.setdefault(alias, value)

    return aliases


def canonical_host(host: str, ssh_aliases: dict[str, str]) -> str:
    """
    Collapse the different names one VM is known by (SSH alias, short
    hostname, FQDN, `user@host`) into a single short hostname, so per-host
    counts are not split across spellings.
    """
    if not isinstance(host, str) or not host.strip():
        return host

    name = host.strip().lower().rsplit("@", 1)[-1]
    if name == "local":
        return name

    name = ssh_aliases.get(name, name).lower()
    if name.count(":") == 1:
        name = name.split(":", 1)[0]

    try:
        ipaddress.ip_address(name)
        return name
    except ValueError:
        return name.split(".", 1)[0]


def epoch_ms_to_iso(epoch_ms):
    if epoch_ms is None:
        return None

    try:
        return datetime.fromtimestamp(epoch_ms / 1000, tz=timezone.utc).isoformat()

    except Exception:
        return None


def _content_metadata(data: dict) -> dict:
    requests = data.get("requests", [])

    return {
        "title": (
            data.get("title") or data.get("chatTitle") or data.get("customTitle") or ""
        ),
        "request_count": len(requests) if isinstance(requests, list) else 0,
        "created_ms": (
            data.get("creationDate") or data.get("createdAt") or data.get("createdAtMs")
        ),
        "updated_ms": (
            data.get("lastMessageDate")
            or data.get("lastUpdatedAt")
            or data.get("updatedAt")
            or last_request_timestamp(data)
        ),
    }


def _cache_key(stat) -> list:
    return [stat.st_size, stat.st_mtime_ns]


def load_metadata_cache(cache_file: Path | None = None) -> dict:
    try:
        data = json.loads(
            (cache_file or CHAT_METADATA_CACHE).read_text(encoding="utf-8")
        )
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def save_metadata_cache(cache: dict, cache_file: Path | None = None) -> None:
    (cache_file or CHAT_METADATA_CACHE).write_text(json.dumps(cache), encoding="utf-8")


def extract_session_metadata(
    chat_file: Path,
    source_host: str = "local",
    cache: dict | None = None,
) -> dict:
    stat = chat_file.stat()
    cache_key = str(chat_file)
    cached = (cache or {}).get(cache_key)

    if cached and cached.get("key") == _cache_key(stat):
        content = {field: cached.get(field) for field in _CONTENT_FIELDS}
    else:
        content = _content_metadata(load_chat_session(chat_file))
        if cache is not None:
            cache[cache_key] = {"key": _cache_key(stat), **content}

    title = content["title"]
    request_count = content["request_count"]
    created_ms = content["created_ms"]
    updated_ms = content["updated_ms"]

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
    found: list[tuple[Path, str]] = []
    for root, source_host in discover_workspace_roots():
        if not root.exists():
            continue
        for pattern in CHAT_FILE_PATTERNS:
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


def discover_session_store_sessions() -> list[tuple[Path, str, str, str]]:
    """Return (db_path, session_id, source_host, source_type) for every DB session."""
    found: list[tuple[Path, str, str, str]] = []

    for db_path, source_host, source_type in discover_session_store_dbs():
        try:
            conn = sqlite3.connect(f"{db_path.resolve().as_uri()}?mode=ro", uri=True)
            cur = conn.cursor()
            cur.execute("SELECT id FROM sessions")
            found.extend(
                (db_path, row[0], source_host, source_type) for row in cur.fetchall()
            )
            conn.close()
        except sqlite3.Error:
            continue

    return found


def extract_session_store_metadata(
    db_path: Path,
    session_id: str,
    source_host: str,
    source_type: str = SOURCE_TYPE_SESSION_STORE,
) -> dict:
    conn = sqlite3.connect(f"{db_path.resolve().as_uri()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        cur = conn.cursor()
        # SELECT * because the VS Code and Copilot CLI stores have slightly
        # different `sessions` columns (e.g. only VS Code has agent_name).
        cur.execute("SELECT * FROM sessions WHERE id = ?", (session_id,))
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
        "source_type": source_type,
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


def _source_rank(row: dict) -> int:
    """Higher wins when one session_id is recorded by several sources.

    The .jsonl log is VS Code's full, current transcript (per-turn tool calls
    and edits); session-store.db is a thinner index of the same chats; legacy
    .json files are older snapshots.
    """
    source_file = str(row.get("source_file") or "")
    if source_file.endswith(".jsonl"):
        return 3
    if source_file.startswith(SESSION_STORE_PREFIX):
        return 2
    return 1


def resolve_duplicate_sessions(rows: list[dict]) -> tuple[list[dict], int]:
    """Keep one row per session_id, remembering any session-store copy."""
    groups: dict[str, list[dict]] = {}
    for row in rows:
        groups.setdefault(str(row["session_id"]), []).append(row)

    resolved: list[dict] = []
    duplicate_count = 0
    for group in groups.values():
        duplicate_count += len(group) - 1
        winner = max(
            group, key=lambda row: (_source_rank(row), row.get("updated_ms") or 0)
        )
        store_copy = next(
            (
                row["source_file"]
                for row in group
                if row is not winner
                and str(row["source_file"]).startswith(SESSION_STORE_PREFIX)
            ),
            None,
        )
        if store_copy:
            winner = {**winner, "session_store_ref": store_copy}
        resolved.append(winner)

    return resolved, duplicate_count


def build_catalog():
    rows = []

    errors = []

    chat_files = discover_chat_files()

    print(f"Discovered {len(chat_files):,} chat files")

    cache = load_metadata_cache()
    live_cache: dict = {}

    for idx, (chat_file, source_host) in enumerate(
        chat_files,
        start=1,
    ):
        if idx % 50 == 0:
            print(f"Processed {idx:,} / {len(chat_files):,}", flush=True)

        try:
            rows.append(extract_session_metadata(chat_file, source_host, cache))
            if str(chat_file) in cache:
                live_cache[str(chat_file)] = cache[str(chat_file)]

        except Exception as exc:
            errors.append(
                {
                    "file": str(chat_file),
                    "error": str(exc),
                }
            )

    save_metadata_cache(live_cache)

    session_store_sessions = discover_session_store_sessions()

    print(f"Discovered {len(session_store_sessions):,} session-store sessions")

    for db_path, session_id, source_host, source_type in session_store_sessions:
        try:
            rows.append(
                extract_session_store_metadata(
                    db_path, session_id, source_host, source_type
                )
            )

        except Exception as exc:
            errors.append(
                {
                    "file": f"{db_path}::{session_id}",
                    "error": str(exc),
                }
            )

    ssh_aliases = load_ssh_host_aliases(SSH_CONFIG_FILE)
    for row in rows:
        row["source_host"] = canonical_host(row.get("source_host"), ssh_aliases)

    rows, duplicate_count = resolve_duplicate_sessions(rows)
    catalog_df = pd.DataFrame(rows, columns=CATALOG_COLUMNS)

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
