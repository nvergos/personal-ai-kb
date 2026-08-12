
# Catalog

## Purpose

The catalog layer identifies and inventories AI conversation sessions
from every source this pipeline knows about: the local machine's legacy
`chatSessions/*.json` files, the newer `session-store.db` (SQLite) chat
store, and any hosts synced by `discovery/inventory_remote_sessions.py`.

Catalog consumes:

- Local Copilot session files (`chatSessions/*.json`)
- Local `session-store.db` sessions
- Remote Copilot session files staged under `discovery/remote_cache/`
  (see the note on Remote-SSH attribution below)

Catalog produces:

- Session inventory (each row tagged with a `source_type` -
  `copilot` or `copilot_session_store` - and a `source_host`)
- Workspace summaries
- Session classifications
- `catalog_overview.json`, a browser-friendly inventory of every discovered
  session and its classification (`project`, `high_value`, or `minor`)

Catalog does not:

- Parse conversation content
- Extract entities
- Build project knowledge

## Classification and scope

The catalog is intentionally broader than downstream extraction. Sessions are
classified by request count:

| Classification | Default threshold | Default downstream behavior |
|---|---:|---|
| `project` | 30+ turns | normalized, extracted, and linked |
| `high_value` | 10-29 turns | cataloged; opt in with `--include-high-value` |
| `minor` | 0-9 turns | cataloged, not extracted by default |

The catalog overview contains every discovered session, including sessions
that are not in the current project graph. This prevents the UI's analyzed
subset from being mistaken for the complete inventory.

## Deduplication

If the same `session_id` were ever recorded by both the legacy
`chatSessions/*.json` scan and `session-store.db` (e.g. during a future
VS Code storage migration), `build_chat_catalog.py` drops the
duplicate, preferring the `session-store.db` row since it tends to
carry richer/more current data. The catalog build prints how many
duplicates it resolved, if any.

---

## How VS Code Remote-SSH sessions are attributed

VS Code's chat UI runs on the *client* even when you're connected to a
remote host over Remote-SSH - its session storage lives in the same
local `workspaceStorage`/`session-store.db` this pipeline already scans,
not on the remote machine. Each remote-connected workspace is marked
with a `vscode-remote://ssh-remote+<host>/<path>` folder URI in its
`workspace.json`; `build_chat_catalog.py`'s `resolve_remote_host()`
detects that URI and tags the session with the real host instead of a
generic `"local"`. This is what actually answers "which sessions came
from which VM" - no SSH connection required.

`discovery/inventory_remote_sessions.py` (SSH pull into
`discovery/remote_cache/`) is kept as a secondary path for setups where
that assumption doesn't hold (e.g. a browser-based `code-server`
instance whose chat history genuinely never touches your local machine).

---

## Pipeline

build_chat_catalog.py
        ↓
analyze_catalog.py

Output:

outputs/chat_catalog.csv

outputs/workspace_summary.csv

outputs/high_value_chats.csv

outputs/project_chats.csv

outputs/high_value_chats.csv

outputs/catalog_overview.json
