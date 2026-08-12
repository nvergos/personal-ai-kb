"""
Tiny fixture representing a minimal Copilot chat session.

Deliberately kept as raw Python dicts (rather than a real JSON file)
so tests do not depend on file-system layout beyond a temp directory.

The fixture exercises:
- a request with only a user message
- a request with a user message + assistant text
- a request with a legacy tool call
- a request with a modern-schema tool invocation
- an "edit" response item
- fields that force the title/timestamp fallbacks in the normalizer
"""

from __future__ import annotations


def raw_copilot_session() -> dict:
    return {
        # No `sessionId`, no `title` — forces filename + fallback logic.
        "customTitle": "Fixture session",
        "creationDate": 1_700_000_000_000,
        "lastMessageDate": 1_700_000_100_000,
        "requests": [
            {
                "requestId": "r1",
                "responseId": "resp1",
                "timestamp": 1_700_000_010_000,
                "modelId": "gpt-fixture",
                "message": {"text": "Please refactor extract_entities.py"},
                "response": [
                    {"kind": "markdown", "value": "Sure, here is the plan."},
                    {"kind": "toolName", "toolName": "read_file"},
                ],
                "codeCitations": [],
                "contentReferences": [],
                "followups": [],
            },
            {
                "requestId": "r2",
                "responseId": "resp2",
                "timestamp": 1_700_000_020_000,
                "modelId": "gpt-fixture",
                "message": {
                    "text": (
                        "The bug is in normalize_session.py. "
                        "Root cause is None handling."
                    )
                },
                "response": [
                    {
                        "kind": "markdown",
                        "value": "Implemented fix in normalize_session.py.",
                    },
                    {"kind": "textEditGroup", "edits": [{"file": "x.py"}]},
                    {
                        "kind": "toolInvocationSerialized",
                        "toolInvocation": {"toolName": "run_in_terminal"},
                    },
                ],
                "codeCitations": [],
                "contentReferences": [],
                "followups": [],
            },
            {
                "requestId": "r3",
                "responseId": "resp3",
                "timestamp": 1_700_000_030_000,
                "modelId": "gpt-fixture",
                # Missing user message entirely — must not crash.
                "message": None,
                "response": None,
            },
        ],
    }
