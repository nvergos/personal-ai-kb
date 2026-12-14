"""
normalize_session.py

Normalize a single GitHub Copilot session into the
canonical Personal AI KB session format.

Input
-----
Raw Copilot chat session file (`.json` snapshot or `.jsonl` mutation log)

Output
------
normalized/copilot/<session_id>.json
"""

from __future__ import annotations

import argparse
import configparser
import json
import re
import sys
import urllib.parse
from pathlib import Path

from chat_session_log import last_request_timestamp, load_chat_session

# ============================================================
# Field-fallback tables
# ============================================================
#
# Copilot's chat JSON schema has drifted over time and across
# releases. We centralize the known aliases here so future
# schema changes only require touching one location.
# ============================================================

_TITLE_KEYS = ("title", "chatTitle", "customTitle")
_CREATED_KEYS = ("creationDate", "createdAt", "createdAtMs")
_UPDATED_KEYS = ("lastMessageDate", "lastUpdatedAt", "updatedAt")
_SESSION_ID_KEYS = ("sessionId", "id")
_SAFE_SESSION_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,254}$")


def _first_present(data: dict, keys):
    for key in keys:
        value = data.get(key)
        if value is not None and value != "":
            return value
    return None


def _workspace_folder_for_chat(input_file: Path) -> Path | None:
    workspace_json = input_file.parent.parent / "workspace.json"
    if not workspace_json.exists():
        return None
    try:
        data = json.loads(workspace_json.read_text(encoding="utf-8"))
        folder = data.get("folder")
        if not isinstance(folder, str) or not folder.startswith("file://"):
            return None
        parsed = urllib.parse.urlparse(folder)
        path = urllib.parse.unquote(parsed.path)
        if parsed.netloc:
            path = f"//{parsed.netloc}{path}"
        if sys.platform == "win32" and path.startswith("/"):
            path = path[1:]
        return Path(path)
    except (OSError, ValueError):
        return None


def _git_metadata(workspace: Path | None) -> dict:
    if workspace is None:
        return {}
    git_dir = workspace / ".git"
    if not git_dir.exists() or not git_dir.is_dir():
        return {"cwd": str(workspace)}

    result = {"cwd": str(workspace)}
    config_path = git_dir / "config"
    try:
        parser = configparser.ConfigParser()
        parser.read(config_path, encoding="utf-8")
        result["repository"] = parser.get('remote "origin"', "url", fallback=None)
    except (OSError, configparser.Error):
        pass

    try:
        head = (git_dir / "HEAD").read_text(encoding="utf-8").strip()
        if head.startswith("ref: refs/heads/"):
            result["branch"] = head.removeprefix("ref: refs/heads/")
    except OSError:
        pass

    return result


def validate_session_id(session_id: object) -> str:
    """Return a filesystem-safe session id or raise ``ValueError``.

    Session ids become filenames in several pipeline stages. Treat source chat
    files as untrusted input and reject path separators, traversal components,
    control characters, and platform-specific filename punctuation.
    """

    value = str(session_id)
    if not _SAFE_SESSION_ID.fullmatch(value):
        raise ValueError(
            "Session id must contain only letters, numbers, dots, underscores, "
            f"or hyphens (maximum 255 characters); got {value!r}."
        )
    return value


# ============================================================
# Helpers
# ============================================================


def extract_user_message(message_obj):
    if message_obj is None:
        return None

    if isinstance(message_obj, str):
        return message_obj

    if isinstance(message_obj, dict):
        text = message_obj.get("text")

        if isinstance(text, str):
            return text

    return None


def extract_assistant_text(response):
    if not isinstance(response, list):
        return None

    texts = []

    for item in response:
        if not isinstance(item, dict):
            continue

        value = item.get("value")

        if not isinstance(value, str):
            continue

        value = value.strip()

        if not value:
            continue

        texts.append(value)

    return "\n\n".join(texts) if texts else None


def extract_tool_calls(response):
    """
    Extract tool invocations from a response list.

    Supports multiple schemas:
      - modern: `toolInvocationSerialized` / `toolInvocation`
      - legacy: items with `toolName` or `toolId`
    """

    tool_calls: list[dict] = []

    if not isinstance(response, list):
        return tool_calls

    for item in response:
        if not isinstance(item, dict):
            continue

        kind = item.get("kind")

        # Modern schema: toolInvocationSerialized / toolInvocation blocks
        if kind in ("toolInvocationSerialized", "toolInvocation"):
            payload = item.get("toolInvocation") or item.get("value") or {}
            if isinstance(payload, dict):
                name = payload.get("toolName") or payload.get("name")
                tool_id = payload.get("toolId") or payload.get("id")
            else:
                name = None
                tool_id = None
            tool_calls.append(
                {
                    "tool_name": name,
                    "tool_id": tool_id,
                    "kind": kind,
                }
            )
            continue

        # Legacy schema
        if "toolName" in item:
            tool_calls.append(
                {
                    "tool_name": item.get("toolName"),
                    "tool_id": None,
                    "kind": kind,
                }
            )
        elif "toolId" in item:
            tool_calls.append(
                {
                    "tool_name": None,
                    "tool_id": item.get("toolId"),
                    "kind": kind,
                }
            )

    return tool_calls


def count_file_edits(response):
    """
    Count response items that represent file edits.

    Recognises both the legacy `edits`-keyed items and the
    modern `textEditGroup` / `codeblockUri` variants that
    current Copilot builds emit.
    """

    if not isinstance(response, list):
        return 0

    count = 0
    for item in response:
        if not isinstance(item, dict):
            continue

        if "edits" in item:
            count += 1
            continue

        kind = item.get("kind")
        if kind in ("textEditGroup", "codeblockUri", "notebookEdit"):
            count += 1

    return count


# ============================================================
# Normalization
# ============================================================


def normalize_session(source: dict, session_id_fallback: str | None = None) -> dict:
    requests = source.get("requests", []) or []

    session_id = _first_present(source, _SESSION_ID_KEYS) or session_id_fallback

    if session_id is None:
        raise ValueError(
            "Session id could not be determined from the source JSON "
            "and no filename fallback was provided."
        )

    session_id = validate_session_id(session_id)

    normalized = {
        "source_type": "github_copilot",
        "session_id": session_id,
        "title": _first_present(source, _TITLE_KEYS),
        "creation_date": _first_present(source, _CREATED_KEYS),
        "last_message_date": _first_present(source, _UPDATED_KEYS)
        or last_request_timestamp(source),
        "request_count": len(requests),
        "requests": [],
    }

    for idx, request in enumerate(requests, start=1):
        if not isinstance(request, dict):
            continue

        response = request.get("response")

        tools = extract_tool_calls(response)

        normalized_request = {
            "turn_number": idx,
            "request_id": request.get("requestId"),
            "response_id": request.get("responseId"),
            "timestamp": request.get("timestamp"),
            "model_id": request.get("modelId"),
            "user_message": extract_user_message(request.get("message")),
            "assistant_text": extract_assistant_text(response),
            "tool_calls": tools,
            "tool_call_count": len(tools),
            "file_edit_count": count_file_edits(response),
            "citation_count": len(request.get("codeCitations", []) or []),
            "content_reference_count": len(request.get("contentReferences", []) or []),
            "followup_count": len(request.get("followups", []) or []),
        }

        normalized["requests"].append(normalized_request)

    return normalized


# ============================================================
# I/O
# ============================================================


_STORE_ENRICHMENT_FIELDS = ("tool_usage", "files_touched", "checkpoints", "refs")
_STORE_LOCATION_FIELDS = ("repository", "branch", "cwd")


def enrich_from_session_store(normalized: dict, store_session: dict) -> dict:
    """Add session-store-only context (files, refs, checkpoints) to a
    chat-file session without replacing its richer per-turn transcript."""

    for field in _STORE_ENRICHMENT_FIELDS:
        value = store_session.get(field)
        if value:
            normalized[field] = value
    for field in _STORE_LOCATION_FIELDS:
        if not normalized.get(field) and store_session.get(field):
            normalized[field] = store_session[field]
    return normalized


def normalize_file(
    input_file: Path,
    output_dir: Path,
    store_session: dict | None = None,
) -> Path:
    """
    Normalize a single Copilot chat file (`.json` or `.jsonl`) and write
    the canonical session JSON to `output_dir`.

    The output filename is always `<session_id>.json` where
    `session_id` comes from the source JSON if present, else
    from the input filename stem. This guarantees stable,
    non-colliding filenames.

    `store_session` is an optional normalized session-store.db copy of the
    same chat whose session-level context is merged in.
    """

    source = load_chat_session(input_file)

    normalized = normalize_session(source, session_id_fallback=input_file.stem)
    normalized.update(_git_metadata(_workspace_folder_for_chat(input_file)))
    if store_session:
        enrich_from_session_store(normalized, store_session)

    output_dir.mkdir(parents=True, exist_ok=True)
    output_file = output_dir / f"{normalized['session_id']}.json"

    with open(output_file, "w", encoding="utf-8") as f:
        json.dump(normalized, f, indent=2, ensure_ascii=False)

    return output_file


# ============================================================
# CLI (single-session usage)
# ============================================================


def _parse_args(argv=None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Normalize a single GitHub Copilot chat JSON file.",
    )
    parser.add_argument(
        "input_file",
        type=Path,
        help="Path to the raw Copilot chat JSON file.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=None,
        help=(
            "Directory to write the normalized JSON into. "
            "Defaults to <repo>/normalized/copilot."
        ),
    )
    return parser.parse_args(argv)


def main(argv=None) -> int:
    args = _parse_args(argv)

    output_dir = args.output_dir
    if output_dir is None:
        # Local import to avoid a hard dependency on the sibling
        # module when this file is used as a library.
        from config import OUTPUT_DIR  # type: ignore

        output_dir = OUTPUT_DIR

    output_file = normalize_file(args.input_file, output_dir)
    print(f"Normalized: {output_file}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
