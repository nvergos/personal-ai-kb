"""
inventory_remote_sessions.py

Sync GitHub Copilot chat sessions from remote hosts reachable over SSH.

Why this exists
----------------
VS Code normally keeps Remote-SSH chat UI data on the client. This secondary
path covers environments such as code-server where session data exists only
under `~/.vscode-server/data/User/` on a remote host.

Using the project's declared dependencies, this script reads each host listed
in `remote_hosts.yaml`, finds VS Code chat session files (`.json` and
`.jsonl`) plus VS Code's SQLite session store under the remote VS Code user
dir, and the GitHub Copilot CLI session store under `~/.copilot/`. It
streams only those files back with `tar` over the existing SSH connection and
stages them under `discovery/remote_cache/<alias>/`. The catalog then
scans that cache exactly like a local workspaceStorage root
(see `catalog.config.discover_workspace_roots`). Hosts where VS Code Server
was never used have no VS Code data, which is reported as zero files rather
than an error.

Configuration
-------------
Copy remote_hosts.example.yaml to remote_hosts.yaml (already git-ignored)
and list your hosts:

    hosts:
      - alias: dev-vm
        host: dev-vm   # an alias from ~/.ssh/config, or user@hostname

Requires key-based SSH auth already working for each host (i.e. `ssh
<host>` succeeds with no prompt) and a remote `tar` binary. Neither passwords
nor SSH keys are ever read or stored by this tool.

Output:
    inventories/remote_sessions_inventory.csv
"""

from __future__ import annotations

import io
import os
import re
import shlex
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path, PurePosixPath

import pandas as pd
import yaml
from config import (
    INVENTORY_DIR,
    REMOTE_CACHE_DIR,
    REMOTE_CODE_USER_DIR,
    REMOTE_HOSTS_FILE,
)

REMOTE_SESSIONS_INVENTORY = INVENTORY_DIR / "remote_sessions_inventory.csv"
SSH_TIMEOUT_SECONDS = 15
# Chat transcripts can be hundreds of MB, so file transfers get far longer
# than the connection/discovery commands.
TRANSFER_TIMEOUT_SECONDS = 600
_SAFE_ALIAS = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")

VSCODE_STORE_FILES = (
    "globalStorage/github.copilot-chat/session-store.db",
    "globalStorage/github.copilot-chat/session-store.db-wal",
    "globalStorage/github.copilot-chat/session-store.db-shm",
)
# GitHub Copilot CLI keeps its own session store under ~/.copilot.
CLI_STORE_FILES = (
    ".copilot/session-store.db",
    ".copilot/session-store.db-wal",
    ".copilot/session-store.db-shm",
)


def load_hosts(hosts_file: Path = REMOTE_HOSTS_FILE) -> list[dict]:
    if not hosts_file.exists():
        return []

    with open(hosts_file, encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}

    hosts = data.get("hosts", [])
    return hosts if isinstance(hosts, list) else []


def _ssh(host: str, remote_command: str) -> subprocess.CompletedProcess:
    command = [
        "ssh",
        "-o",
        "BatchMode=yes",
        "-o",
        f"ConnectTimeout={SSH_TIMEOUT_SECONDS}",
        host,
        remote_command,
    ]
    try:
        return subprocess.run(
            command,
            capture_output=True,
            timeout=SSH_TIMEOUT_SECONDS * 2,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        return subprocess.CompletedProcess(
            command,
            124,
            stdout=exc.stdout or b"",
            stderr=exc.stderr or b"ssh timed out",
        )


def _existing_files_command(paths: tuple[str, ...]) -> str:
    quoted = " ".join(shlex.quote(path) for path in paths)
    return (
        f'for file in {quoted}; do test ! -f "$file" || printf \'%s\\n\' "$file"; done'
    )


def _remote_list(host: str, command: str) -> list[str]:
    result = _ssh(host, command)
    if result.returncode != 0:
        raise RuntimeError("remote session-file discovery failed")
    text = result.stdout.decode("utf-8", errors="replace")
    paths = [line.strip() for line in text.splitlines() if line.strip()]
    return [path for path in paths if _is_safe_relative_path(path)]


def _remote_find_session_files(host: str, remote_dir: str) -> list[str]:
    """Return VS Code chat files and session store, relative to remote_dir.

    A host without `remote_dir` (VS Code Server never used there) simply
    has no VS Code sessions - that is not an error.
    """
    command = (
        f"if cd {shlex.quote(remote_dir)} 2>/dev/null; then "
        "find workspaceStorage -type f -path '*/chatSessions/*' "
        "\\( -name '*.json' -o -name '*.jsonl' \\) 2>/dev/null; "
        f"{_existing_files_command(VSCODE_STORE_FILES)}; fi"
    )
    return _remote_list(host, command)


def _remote_find_cli_files(host: str, remote_home: str) -> list[str]:
    """Return the Copilot CLI session store files, relative to remote_home."""
    command = (
        f"cd {shlex.quote(remote_home)} && {_existing_files_command(CLI_STORE_FILES)}"
    )
    return _remote_list(host, command)


def _is_safe_relative_path(value: str) -> bool:
    path = PurePosixPath(value)
    return (
        bool(value)
        and not path.is_absolute()
        and ".." not in path.parts
        and not any(part in ("", ".") for part in path.parts)
    )


def _extract_archive(
    archive_bytes: bytes, relative_paths: list[str], local_dir: Path
) -> int:
    """Extract only requested regular files, rejecting archive traversal."""

    allowed = set(relative_paths)
    extracted = 0
    local_root = local_dir.resolve()

    with tarfile.open(fileobj=io.BytesIO(archive_bytes), mode="r:*") as archive:
        for member in archive.getmembers():
            if member.name not in allowed or not member.isfile():
                continue

            target = (local_dir / Path(*PurePosixPath(member.name).parts)).resolve()
            if os.path.commonpath((str(local_root), str(target))) != str(local_root):
                continue

            source = archive.extractfile(member)
            if source is None:
                continue

            target.parent.mkdir(parents=True, exist_ok=True)
            with source, open(target, "wb") as destination:
                shutil.copyfileobj(source, destination)
            extracted += 1

    return extracted


def _tar_pull(
    host: str, remote_dir: str, relative_paths: list[str], local_dir: Path
) -> int:
    """Stream the given relative paths from remote_dir into local_dir via tar.

    Returns the number of files pulled.
    """
    if not relative_paths:
        return 0

    local_dir.mkdir(parents=True, exist_ok=True)
    file_list = "\n".join(relative_paths)

    remote_command = f"cd {shlex.quote(remote_dir)} && tar -cf - -T -"
    try:
        pull = subprocess.run(
            [
                "ssh",
                "-o",
                "BatchMode=yes",
                "-o",
                f"ConnectTimeout={SSH_TIMEOUT_SECONDS}",
                host,
                remote_command,
            ],
            input=file_list.encode("utf-8"),
            capture_output=True,
            timeout=TRANSFER_TIMEOUT_SECONDS,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return 0
    if pull.returncode != 0 or not pull.stdout:
        return 0

    try:
        return _extract_archive(pull.stdout, relative_paths, local_dir)
    except (tarfile.TarError, OSError):
        return 0


def _remote_home(host: str) -> str | None:
    result = _ssh(host, 'printf "%s" "$HOME"')
    if result.returncode != 0:
        return None

    remote_home = result.stdout.decode("utf-8", errors="replace").strip()
    return remote_home if remote_home.startswith("/") else None


def _expand_remote_dir(remote_home: str, configured: str) -> str | None:
    if configured == "$HOME" or configured == "~":
        return remote_home
    if configured.startswith("$HOME/"):
        return f"{remote_home}/{configured[len('$HOME/') :]}"
    if configured.startswith("~/"):
        return f"{remote_home}/{configured[2:]}"
    if configured.startswith("/"):
        return configured
    return None


def _resolve_remote_dir(host: str, configured: str) -> str | None:
    """Resolve ``$HOME``/``~`` without interpolating config into a shell."""

    remote_home = _remote_home(host)
    if remote_home is None:
        return None
    return _expand_remote_dir(remote_home, configured)


def sync_host(host_config: dict) -> dict:
    alias = host_config.get("alias") or host_config.get("host")
    host = host_config.get("host")
    remote_dir = host_config.get("remote_user_dir") or f"$HOME/{REMOTE_CODE_USER_DIR}"

    row = {
        "alias": alias,
        "host": host,
        "remote_user_dir": remote_dir,
        "reachable": False,
        "chat_files_synced": 0,
        "session_store_synced": False,
        "cli_session_store_synced": False,
        "error": "",
    }

    if not isinstance(host, str) or not host:
        row["error"] = "missing 'host' field"
        return row
    if host.startswith("-"):
        row["error"] = "invalid 'host' (must not begin with '-')"
        return row

    if not isinstance(alias, str) or not _SAFE_ALIAS.fullmatch(alias):
        row["error"] = (
            "invalid 'alias' (use letters, numbers, dots, underscores, or hyphens)"
        )
        return row

    if not isinstance(remote_dir, str):
        row["error"] = "invalid 'remote_user_dir'"
        return row

    remote_home = _remote_home(host)
    if remote_home is None:
        row["error"] = "ssh connection failed"
        return row

    resolved_dir = _expand_remote_dir(remote_home, remote_dir)
    if resolved_dir is None:
        row["error"] = "invalid 'remote_user_dir'"
        return row

    row["reachable"] = True
    row["remote_user_dir"] = resolved_dir

    local_host_dir = REMOTE_CACHE_DIR / str(alias)

    try:
        session_files = _remote_find_session_files(host, resolved_dir)
        cli_files = _remote_find_cli_files(host, remote_home)
    except RuntimeError as exc:
        row["error"] = str(exc)
        return row

    pulled_count = _tar_pull(host, resolved_dir, session_files, local_host_dir)
    pulled_count += _tar_pull(host, remote_home, cli_files, local_host_dir)
    expected_count = len(session_files) + len(cli_files)
    if pulled_count != expected_count:
        row["error"] = f"remote sync incomplete ({pulled_count}/{expected_count} files)"
        return row
    row["chat_files_synced"] = sum(
        path.endswith((".json", ".jsonl")) and (local_host_dir / path).is_file()
        for path in session_files
    )
    row["session_store_synced"] = (
        VSCODE_STORE_FILES[0] in session_files
        and (local_host_dir / VSCODE_STORE_FILES[0]).exists()
    )
    row["cli_session_store_synced"] = (
        CLI_STORE_FILES[0] in cli_files
        and (local_host_dir / CLI_STORE_FILES[0]).exists()
    )

    return row


def main() -> int:
    hosts = load_hosts()

    if not hosts:
        print(f"No remote hosts configured (expected {REMOTE_HOSTS_FILE}).")
        print(
            "Copy remote_hosts.example.yaml to remote_hosts.yaml to enable this step."
        )
        pd.DataFrame([]).to_csv(REMOTE_SESSIONS_INVENTORY, index=False)
        return 0

    rows = []
    for host_config in hosts:
        if not isinstance(host_config, dict):
            rows.append(
                {
                    "alias": "?",
                    "host": None,
                    "reachable": False,
                    "chat_files_synced": 0,
                    "session_store_synced": False,
                    "error": "host entry must be a mapping",
                }
            )
            print("Skipping invalid host entry (expected a mapping).")
            continue
        alias = host_config.get("alias") or host_config.get("host") or "?"
        print(f"Syncing {alias} ...")
        row = sync_host(host_config)
        rows.append(row)

        if row["error"]:
            print(f"  [FAILED] {row['error']}")
        else:
            print(
                f"  [OK] {row['chat_files_synced']} chat session file(s), "
                f"VS Code session store synced={row['session_store_synced']}, "
                f"Copilot CLI session store synced={row['cli_session_store_synced']}"
            )

    pd.DataFrame(rows).to_csv(REMOTE_SESSIONS_INVENTORY, index=False)
    print(f"\nInventory written to: {REMOTE_SESSIONS_INVENTORY}")

    return 1 if any(row["error"] for row in rows) else 0


if __name__ == "__main__":
    sys.exit(main())
