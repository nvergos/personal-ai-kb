"""
Tests for `normalize_session.py`.

Executed with:

    python -m pytest tests/

or:

    python -m unittest tests.test_normalize_session
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

sys.path.insert(0, str(REPO_ROOT / "normalize"))

from normalize_session import (
    count_file_edits,
    extract_tool_calls,
    normalize_file,
    normalize_session,
)

sys.path.insert(0, str(Path(__file__).resolve().parent))

from fixtures import raw_copilot_session


class NormalizeSessionTests(unittest.TestCase):
    def test_session_id_fallback_uses_filename_stem(self) -> None:
        source = raw_copilot_session()
        source.pop("sessionId", None)
        source.pop("id", None)

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            input_file = tmp_path / "test-session-abc.json"
            input_file.write_text(json.dumps(source), encoding="utf-8")

            output = normalize_file(input_file, tmp_path / "out")

            self.assertTrue(output.exists())
            self.assertEqual(output.name, "test-session-abc.json")

            payload = json.loads(output.read_text(encoding="utf-8"))
            self.assertEqual(payload["session_id"], "test-session-abc")

    def test_legacy_workspace_recovers_repository_and_branch(self) -> None:
        source = raw_copilot_session()

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            workspace_storage = root / "workspaceStorage" / "workspace-1"
            chat_dir = workspace_storage / "chatSessions"
            chat_dir.mkdir(parents=True)
            repo = root / "repo"
            (repo / ".git").mkdir(parents=True)
            (repo / ".git" / "config").write_text(
                '[remote "origin"]\n\turl = https://github.com/example/demo.git\n',
                encoding="utf-8",
            )
            (repo / ".git" / "HEAD").write_text(
                "ref: refs/heads/feature/demo\n", encoding="utf-8"
            )
            (workspace_storage / "workspace.json").write_text(
                json.dumps({"folder": repo.as_uri()}), encoding="utf-8"
            )
            input_file = chat_dir / "legacy-session.json"
            input_file.write_text(json.dumps(source), encoding="utf-8")

            output = normalize_file(input_file, root / "out")
            payload = json.loads(output.read_text(encoding="utf-8"))

            self.assertEqual(
                payload["repository"], "https://github.com/example/demo.git"
            )
            self.assertEqual(payload["branch"], "feature/demo")
            self.assertEqual(payload["cwd"], str(repo))

    def test_title_fallback_prefers_first_available(self) -> None:
        source = raw_copilot_session()
        # `customTitle` is only picked up if `title` and `chatTitle` are absent.
        source["chatTitle"] = "Chat title wins"
        normalized = normalize_session(source, session_id_fallback="s1")
        self.assertEqual(normalized["title"], "Chat title wins")

        source2 = raw_copilot_session()
        source2["title"] = "Title beats chatTitle"
        source2["chatTitle"] = "runner up"
        normalized2 = normalize_session(source2, session_id_fallback="s2")
        self.assertEqual(normalized2["title"], "Title beats chatTitle")

    def test_missing_user_message_does_not_crash(self) -> None:
        normalized = normalize_session(
            raw_copilot_session(), session_id_fallback="fixture"
        )

        # Third request has no message/response — must be preserved with Nones.
        third = normalized["requests"][2]
        self.assertIsNone(third["user_message"])
        self.assertIsNone(third["assistant_text"])
        self.assertEqual(third["tool_call_count"], 0)

    def test_tool_calls_cover_legacy_and_modern_schemas(self) -> None:
        source = raw_copilot_session()
        normalized = normalize_session(source, session_id_fallback="fixture")

        # First request: legacy "toolName" item
        self.assertEqual(normalized["requests"][0]["tool_call_count"], 1)
        # Second request: modern "toolInvocationSerialized"
        second = normalized["requests"][1]
        self.assertEqual(second["tool_call_count"], 1)
        self.assertEqual(second["file_edit_count"], 1)

    def test_extract_tool_calls_direct(self) -> None:
        response = [
            {"kind": "toolName", "toolName": "search"},
            {"kind": "toolInvocationSerialized", "toolInvocation": {"toolName": "run"}},
            {"kind": "markdown", "value": "hi"},
        ]
        calls = extract_tool_calls(response)
        names = [c["tool_name"] for c in calls]
        self.assertEqual(names, ["search", "run"])

    def test_count_file_edits_direct(self) -> None:
        response = [
            {"kind": "textEditGroup", "edits": [{"file": "a"}]},
            {"kind": "codeblockUri"},
            {"kind": "markdown", "value": "hi"},
        ]
        self.assertEqual(count_file_edits(response), 2)

    def test_rejects_session_id_path_traversal(self) -> None:
        source = raw_copilot_session()
        source["sessionId"] = "../outside"

        with self.assertRaises(ValueError):
            normalize_session(source)


if __name__ == "__main__":
    unittest.main()
