
# Discovery

## Purpose

The discovery layer identifies data sources that may contain AI conversation
history - on the local machine, and on any remote hosts you SSH into.

Discovery does **not**:

- parse conversations
- normalize chat data
- extract knowledge
- generate reports

Discovery only answers:

- What sources exist?
- Where are they located?
- How many records are available?

Discovery is optional in the recommended workflow. The catalog stage reads
the local Copilot storage locations directly, so `python run_pipeline.py`
skips discovery unless `--with-discovery` is supplied. This keeps the normal
run local and avoids unnecessary SSH work.

---


## Position in Pipeline

Discovery
    ↓
Catalog
    ↓
Normalization
    ↓
Extraction
    ↓
Session Packs
    ↓
Project Linking

    ↓
Search Index / Web UI


# Scripts

## inventory_copilot_storage.py

Inventories known GitHub Copilot storage directories.

Output:

inventories/copilot_storage_inventory.csv

---

## inventory_workspace_storage.py

Inventories VS Code workspace databases.

Output:

inventories/workspace_storage_inventory.csv

---

## inventory_sessions.py

Inventories session metadata from session-store.db.

Output:

inventories/session_inventory.csv

---

## inventory_remote_sessions.py

Syncs GitHub Copilot chat sessions from remote hosts reachable over SSH,
into `discovery/remote_cache/<alias>/`.

**Important:** in practice, this is *not* the primary way remote work
gets captured. VS Code's chat UI (including GitHub Copilot Chat) runs on
the client even when you're connected to a host over Remote-SSH, so its
session storage - both the legacy `chatSessions/*.json` files and the
newer `session-store.db` - lives in your local `%APPDATA%`/`~/.config`/
`~/Library` folder, tagged with a `vscode-remote://ssh-remote+<host>/...`
workspace URI. `catalog/build_chat_catalog.py`'s `resolve_remote_host()`
detects that URI and attributes the session to the real host automatically
- no SSH connection required.

This script is kept for the cases where the assumption above doesn't
hold - GitHub Copilot CLI sessions run directly on a VM (stored in the
VM's `~/.copilot/session-store.db`), a browser-based `code-server` setup,
or a future VS Code release that moves the chat extension host back to the
remote side.

Setup:

```bash
cp discovery/remote_hosts.example.yaml discovery/remote_hosts.yaml
# edit remote_hosts.yaml with your hosts (must already work with `ssh <host>`)
```

Usage:

```bash
python discovery/inventory_remote_sessions.py
```

This uses your existing `ssh` client (key-based auth, no credentials are read
or stored) plus remote `tar` to stream only the relevant files - chat
session `.json`/`.jsonl` files and VS Code's `session-store.db` from the
remote VS Code user dir, plus `~/.copilot/session-store.db` - back into
`discovery/remote_cache/<alias>/`. `catalog/build_chat_catalog.py` then
scans that cache automatically alongside your local sessions. A reachable
host with no VS Code Server data (you only SSH into it) is reported with zero
files, not as an error.

If `remote_hosts.yaml` doesn't exist, this script is a no-op (exit code 0)
- remote discovery is entirely optional.

Output:

inventories/remote_sessions_inventory.csv

---

## build_source_inventory.py

Runs all discovery inventories in sequence (local + remote).

Usage:

```bash
python discovery/build_source_inventory.py
```

The top-level equivalent is:

```bash
python run_pipeline.py --with-discovery
```

Run standalone, `build_source_inventory.py` exits non-zero if any inventory
step fails. Through `run_pipeline.py`, that failure is reported as a warning
and the downstream stages still run, so one unreachable host does not block a
knowledge-base refresh.

---

## Cross-platform notes

Local VS Code storage paths are auto-detected for Windows, macOS, and
Linux. Override with the `AI_KB_CODE_USER_DIR` environment variable if
your install lives somewhere non-standard (VSCodium, Insiders, a portable
install, etc.).

All inventories and remote caches are local generated data and are ignored by
Git. Review them as sensitive because they can contain workspace names,
hostnames, paths, and session metadata.
