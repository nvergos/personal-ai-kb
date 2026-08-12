"""
discovery.config

Shared configuration for the discovery layer.

Defines:
- source locations (VS Code / Copilot storage) on the local machine
- source locations on remote hosts reachable over SSH
- the inventory output directory

Kept intentionally minimal: discovery is the first stage of the
pipeline and other layers should not import from here.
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

    Can always be overridden with the AI_KB_CODE_USER_DIR environment
    variable (useful for VSCodium/Insiders installs, or non-standard setups).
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
GLOBAL_STORAGE = CODE_USER / "globalStorage"
WORKSPACE_STORAGE = CODE_USER / "workspaceStorage"

COPILOT_STORAGE = GLOBAL_STORAGE / "github.copilot-chat"
COPILOT_SESSION_STORE = COPILOT_STORAGE / "session-store.db"

COPILOT_SUBFOLDERS = (
    "ask-agent",
    "explore-agent",
    "plan-agent",
    "memory-tool",
    "logContextRecordings",
)

# ---------------------------------------------------------------------------
# Remote hosts (SSH)
# ---------------------------------------------------------------------------
#
# VS Code normally keeps Remote-SSH chat UI data on the client, where the
# catalog attributes it via workspace.json. This optional secondary path
# covers environments (for example code-server) that keep chat storage only
# on the remote host.
# ---------------------------------------------------------------------------

REMOTE_HOSTS_FILE = ROOT / "remote_hosts.yaml"
REMOTE_CACHE_DIR = ROOT / "remote_cache"

# Default remote layout for VS Code Server on Linux/macOS remotes.
REMOTE_CODE_USER_DIR = ".vscode-server/data/User"

# ---------------------------------------------------------------------------
# Outputs
# ---------------------------------------------------------------------------

INVENTORY_DIR = PROJECT_ROOT / "inventories"
INVENTORY_DIR.mkdir(parents=True, exist_ok=True)

COPILOT_STORAGE_INVENTORY = INVENTORY_DIR / "copilot_storage_inventory.csv"
WORKSPACE_STORAGE_INVENTORY = INVENTORY_DIR / "workspace_storage_inventory.csv"
SESSION_INVENTORY = INVENTORY_DIR / "session_inventory.csv"
