"""
catalog.config

Shared configuration for the catalog layer.

Defines:
- source locations (VS Code workspaceStorage / Copilot storage)
- durable output locations under this package
- classification thresholds used to bucket sessions into
  `project`, `high_value`, or `minor`
- canonical output filenames

No business logic runs at import time. `mkdir(exist_ok=True)`
is intentionally allowed because it is idempotent and cheap
and every consumer needs the output directory to exist.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

# ---------------------------------------------------------------------------
# Roots
# ---------------------------------------------------------------------------

ROOT = Path(__file__).resolve().parent
PROJECT_ROOT = ROOT.parent


def _default_code_user_dir() -> Path:
    """Best-effort, cross-platform guess at VS Code's `User` data directory.

    Override with the AI_KB_CODE_USER_DIR environment variable if your
    install lives somewhere non-standard (VSCodium, Insiders, etc.).
    """
    override = os.environ.get("AI_KB_CODE_USER_DIR")
    if override:
        return Path(override)

    if sys.platform == "win32":
        appdata = os.environ.get("APPDATA")
        base = Path(appdata) if appdata else Path.home() / "AppData" / "Roaming"
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        xdg_config = os.environ.get("XDG_CONFIG_HOME")
        base = Path(xdg_config) if xdg_config else Path.home() / ".config"

    return base / "Code" / "User"


CODE_USER = _default_code_user_dir()
WORKSPACE_STORAGE = CODE_USER / "workspaceStorage"
COPILOT_STORAGE = CODE_USER / "globalStorage" / "github.copilot-chat"

# The newer, SQLite-backed session/turn store used by current VS Code
# builds (sessions/turns/checkpoints/session_files/session_refs tables).
# Recent chat activity increasingly lives here rather than in the legacy
# per-workspace chatSessions/*.json files scanned above - both are
# cataloged so nothing recent gets silently missed.
COPILOT_SESSION_STORE = COPILOT_STORAGE / "session-store.db"


def _default_copilot_cli_home() -> Path:
    """GitHub Copilot CLI / agent state directory (override: COPILOT_HOME)."""
    override = os.environ.get("COPILOT_HOME")
    return Path(override) if override else Path.home() / ".copilot"


# GitHub Copilot CLI (and SDK-based agents such as Copilot in VS Code's agent
# host) keep their own session store with the same sessions/turns/
# checkpoints schema, separate from VS Code's chat history.
COPILOT_CLI_SESSION_STORE = _default_copilot_cli_home() / "session-store.db"

# Relative locations inside a synced remote_cache/<host>/ directory.
REMOTE_VSCODE_STORE = Path("globalStorage") / "github.copilot-chat" / "session-store.db"
REMOTE_CLI_STORE = Path(".copilot") / "session-store.db"

SOURCE_TYPE_SESSION_STORE = "copilot_session_store"
SOURCE_TYPE_CLI_SESSION_STORE = "copilot_cli_session_store"

# Sessions synced down from remote (SSH) hosts by
# discovery/inventory_remote_sessions.py get mirrored here, one subfolder
# per host alias, each with its own `workspaceStorage/` tree. They are
# picked up automatically by `discover_workspace_roots()` below - no
# separate remote-specific catalog step is required.
REMOTE_CACHE_DIR = PROJECT_ROOT / "discovery" / "remote_cache"

# Prefix used to encode "this catalog row comes from a session-store.db
# session, not a chatSessions/*.json file" into the `source_file` column,
# so a single catalog/project_chats.csv can carry both formats.
SESSION_STORE_PREFIX = "session_store:"

# Used only to read `Host` -> `HostName` mappings so SSH aliases (e.g. a
# short `dsbi` alias) and FQDNs of the same VM collapse to one source_host.
SSH_CONFIG_FILE = Path(
    os.environ.get("AI_KB_SSH_CONFIG") or Path.home() / ".ssh" / "config"
)


def discover_workspace_roots() -> list[tuple[Path, str]]:
    """Return every `workspaceStorage` root to scan, tagged with its source.

    Always includes the local machine (tagged "local"), plus one entry per
    remote host alias that has been synced into REMOTE_CACHE_DIR.
    """
    roots: list[tuple[Path, str]] = [(WORKSPACE_STORAGE, "local")]

    if REMOTE_CACHE_DIR.exists():
        for host_dir in sorted(REMOTE_CACHE_DIR.iterdir()):
            remote_workspace_storage = host_dir / "workspaceStorage"
            if host_dir.is_dir() and remote_workspace_storage.exists():
                roots.append((remote_workspace_storage, host_dir.name))

    return roots


def discover_session_store_dbs() -> list[tuple[Path, str, str]]:
    """Return every session-store.db to scan as (path, source_host, source_type)."""
    dbs: list[tuple[Path, str, str]] = []

    if COPILOT_SESSION_STORE.exists():
        dbs.append((COPILOT_SESSION_STORE, "local", SOURCE_TYPE_SESSION_STORE))
    if COPILOT_CLI_SESSION_STORE.exists():
        dbs.append((COPILOT_CLI_SESSION_STORE, "local", SOURCE_TYPE_CLI_SESSION_STORE))

    if REMOTE_CACHE_DIR.exists():
        for host_dir in sorted(REMOTE_CACHE_DIR.iterdir()):
            if not host_dir.is_dir():
                continue
            for relative, source_type in (
                (REMOTE_VSCODE_STORE, SOURCE_TYPE_SESSION_STORE),
                (REMOTE_CLI_STORE, SOURCE_TYPE_CLI_SESSION_STORE),
            ):
                remote_db = host_dir / relative
                if remote_db.exists():
                    dbs.append((remote_db, host_dir.name, source_type))

    return dbs


# ---------------------------------------------------------------------------
# Outputs
# ---------------------------------------------------------------------------

OUTPUT_DIR = ROOT / "outputs"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

CATALOG_FILE = OUTPUT_DIR / "chat_catalog.csv"
ERROR_FILE = OUTPUT_DIR / "catalog_errors.csv"
SUMMARY_MD = OUTPUT_DIR / "chat_catalog_summary.md"
WORKSPACE_SUMMARY = OUTPUT_DIR / "workspace_summary.csv"
HIGH_VALUE_CHATS = OUTPUT_DIR / "high_value_chats.csv"
PROJECT_CHATS = OUTPUT_DIR / "project_chats.csv"
BUILD_SUMMARY = OUTPUT_DIR / "catalog_build_summary.json"
CATALOG_OVERVIEW = OUTPUT_DIR / "catalog_overview.json"
CHAT_METADATA_CACHE = OUTPUT_DIR / "chat_metadata_cache.json"

# ---------------------------------------------------------------------------
# Classification thresholds
# ---------------------------------------------------------------------------
#
# A session is a `project` if it has at least PROJECT_MIN_REQUESTS turns.
# A session is `high_value` if it has at least HIGH_VALUE_MIN_REQUESTS turns
#   but fewer than PROJECT_MIN_REQUESTS.
# Everything else is `minor`.
#
# These are deliberately generous defaults; the assumption is that the
# catalog is a broad filter, not a final judgement. Downstream stages
# consume `project_chats.csv` by default.
# ---------------------------------------------------------------------------

PROJECT_MIN_REQUESTS = 30
HIGH_VALUE_MIN_REQUESTS = 10

CLASSIFICATION_PROJECT = "project"
CLASSIFICATION_HIGH_VALUE = "high_value"
CLASSIFICATION_MINOR = "minor"


def classify_request_count(request_count: int) -> str:
    """Return the classification bucket for a session by request count."""
    if request_count >= PROJECT_MIN_REQUESTS:
        return CLASSIFICATION_PROJECT
    if request_count >= HIGH_VALUE_MIN_REQUESTS:
        return CLASSIFICATION_HIGH_VALUE
    return CLASSIFICATION_MINOR
