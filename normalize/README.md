
# Normalize

## Purpose

The normalization layer converts source-specific chat formats into a canonical session representation.

Normalization creates a stable schema that downstream extraction logic can depend upon.

This layer is intentionally source-specific on input and source-agnostic on output.

---

# Pipeline Position

```text
Discovery
    ↓
Catalog
    ↓
Normalize
    ↓
Extractors
    ↓
Session Packs
    ↓
Project Linking
    ↓
Knowledge Base
```

---

# Inputs

Typical inputs come from:

```text
catalog/outputs/chat_catalog.csv
```

which contains discovered chat sessions.

Source files are then read directly from the locations recorded in the catalog.

---

# Scripts

## normalize_session.py

Normalize a single raw chat session file from the per-workspace
`chatSessions/` folder: either the current `*.jsonl` mutation log (replayed
by `chat_session_log.py` exactly as VS Code does) or a legacy `*.json`
snapshot. If the catalog recorded a `session_store_ref` for the session, the
store's files touched, PR/issue references, and checkpoints are merged in.

Input:

```text
Raw Copilot session file (.jsonl or .json)
```

Output:

```text
Canonical session dictionary
```

This file contains the core transformation logic.

---

## normalize_session_store.py

Normalize a session from a `session-store.db` - the SQLite-backed
session/turn store used by VS Code (`globalStorage/github.copilot-chat/`) and
by GitHub Copilot CLI (`~/.copilot/`), with tables `sessions`, `turns`,
`checkpoints`, `session_files`, `session_refs`. Sessions that only exist
here (e.g. Copilot CLI sessions) are normalized into the identical canonical
schema below.

Input:

```text
(db_path, session_id) pair, resolved from catalog/outputs/project_chats.csv
```

Output:

```text
Canonical session dictionary (same shape as normalize_session.py)
```

Known limitation: this store doesn't attribute tool/file-edit activity
(`session_files`) to a specific turn, so per-turn `tool_calls` /
`file_edit_count` are always empty here. A session-level `tool_usage`
counter and `files_touched` list are included instead.

Also surfaced when present: `checkpoints` (pre-written
title/overview/work_done/next_steps summaries, e.g. written on context
compaction) as a `checkpoints` list, and `session_refs` (PR/issue
mentions) as a `refs` list. Both degrade to `[]` gracefully on schema
versions that don't have these tables yet.

For legacy JSON sessions, normalization also inspects the sibling VS Code
`workspace.json` when available. If that workspace is a local Git checkout,
the normalizer can preserve its working directory, `origin` URL, and branch.
This is provenance recovery, not repository inference; missing or deleted
checkouts remain explicitly unknown.

---

## build_normalized_sessions.py

Batch normalization orchestrator.

Reads:

```text
catalog/outputs/project_chats.csv
```

or

```text
catalog/outputs/chat_catalog.csv
```

and produces:

```text
normalized/copilot/*.json
```

By default, a session is skipped (not re-normalized) if its output file
already exists with the same `request_count` as the catalog's current
value for it — i.e. nothing new was said since the last run. Pass
`--force` to always re-normalize everything.

Use the opt-in flag to include medium-length sessions:

```bash
python build_normalized_sessions.py --include-high-value
```

The selected session IDs are recorded in `normalized/analysis_scope.json` so
the extractors, linker, and search index use the same scope. The default mode
selects only `project` sessions (30 or more turns).

---

# Output Schema

Normalized sessions follow a common format:

```json
{
  "source_type": "github_copilot",

  "session_id": "...",

  "title": "...",

  "creation_date": "...",

  "last_message_date": "...",

  "request_count": 123,

  "requests": [...]
}
```

The extraction layer relies exclusively on this format, regardless of
which normalizer produced it.

---

# Design Principles

Normalization should:

- preserve information
- avoid summarization
- avoid inference
- avoid project-specific logic

Normalization should only transform source structure into a reusable schema.
