"""
chat_session_log.py

Load a VS Code Copilot chat session file into the session dict shape that
the rest of the pipeline expects.

Two on-disk formats exist under `workspaceStorage/<id>/chatSessions/`:

- `<session_id>.json`  - legacy: one JSON document holding the full session.
- `<session_id>.jsonl` - current (VS Code 1.10x+): an append-only mutation
  log. The first line is a full snapshot and every later line patches it.

The `.jsonl` replay mirrors VS Code's own reader
(src/vs/workbench/contrib/chat/common/model/objectMutationLog.ts):

    {"kind": 0, "v": <state>}                 initial snapshot
    {"kind": 1, "k": [path...], "v": <value>} set value at path
    {"kind": 2, "k": [path...], "v": [items], "i": <n>}
                                              truncate array to n (if given),
                                              then append items (if given)
    {"kind": 3, "k": [path...]}               delete value at path
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from pathlib import Path

_INITIAL = 0
_SET = 1
_PUSH = 2
_DELETE = 3


def _parent(state, path: list):
    current = state
    for key in path[:-1]:
        current = current[key]
    return current


def _get(container, key):
    if isinstance(container, list):
        return container[key] if 0 <= key < len(container) else None
    return container.get(key)


def _put(container, key, value) -> None:
    if isinstance(container, list) and key == len(container):
        container.append(value)
    else:
        container[key] = value


def _apply(state, entry: dict) -> None:
    kind = entry.get("kind")
    path = entry.get("k") or []
    if not path:
        # VS Code ignores root-level set/delete; root replacement is kind 0.
        return

    parent = _parent(state, path)
    key = path[-1]

    if kind == _SET:
        _put(parent, key, entry.get("v"))
    elif kind == _DELETE:
        if isinstance(parent, dict):
            parent.pop(key, None)
        else:
            _put(parent, key, None)
    elif kind == _PUSH:
        items = _get(parent, key) or []
        start = entry.get("i")
        if start is not None:
            del items[start:]
        values = entry.get("v")
        if values:
            items.extend(values)
        _put(parent, key, items)
    else:
        raise ValueError(f"Unknown chat session log entry kind: {kind!r}")


def replay_mutation_log(lines: Iterable[str]) -> dict:
    """Rebuild a chat session dict from `.jsonl` mutation-log lines.

    A truncated final line (e.g. VS Code was killed mid-write) is ignored;
    corruption anywhere else raises ``ValueError``.
    """

    state = None
    pending_error: ValueError | None = None

    for line in lines:
        line = line.strip()
        if not line:
            continue
        if pending_error is not None:
            raise pending_error

        try:
            entry = json.loads(line)
        except json.JSONDecodeError as exc:
            pending_error = ValueError(f"Malformed chat session log line: {exc}")
            continue

        if entry.get("kind") == _INITIAL:
            state = entry.get("v")
        elif state is None:
            raise ValueError("Chat session log is missing its initial entry")
        else:
            _apply(state, entry)

    if not isinstance(state, dict):
        raise ValueError("Chat session log did not produce a session object")
    return state


def load_chat_session(path: Path) -> dict:
    """Load a `.json` or `.jsonl` chat session file as a session dict."""

    with open(path, encoding="utf-8") as f:
        if path.suffix == ".jsonl":
            return replay_mutation_log(f)
        data = json.load(f)

    if not isinstance(data, dict):
        raise ValueError("Chat session file does not contain a JSON object")
    return data


def last_request_timestamp(session: dict):
    """Latest per-request timestamp (epoch ms), used when no session-level
    last-updated field exists (the `.jsonl` format has none)."""

    requests = session.get("requests")
    if not isinstance(requests, list):
        return None
    timestamps = [
        request.get("timestamp")
        for request in requests
        if isinstance(request, dict)
        and isinstance(request.get("timestamp"), (int, float))
    ]
    return max(timestamps) if timestamps else None
