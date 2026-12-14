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

from chat_session_log import replay_mutation_log
from normalize_session import (
    count_file_edits,
    enrich_from_session_store,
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


def _log_lines(*entries: dict) -> list[str]:
    return [json.dumps(entry) for entry in entries]


class ChatSessionLogTests(unittest.TestCase):
    """The .jsonl mutation log written by current VS Code builds."""

    def test_replays_set_push_truncate_and_delete(self) -> None:
        state = replay_mutation_log(
            _log_lines(
                {"kind": 0, "v": {"sessionId": "s1", "requests": [], "tmp": 1}},
                {"kind": 1, "k": ["customTitle"], "v": "Title"},
                {"kind": 2, "k": ["requests"], "v": [{"response": []}]},
                {"kind": 2, "k": ["requests", 0, "response"], "v": [{"value": "a"}]},
                {"kind": 2, "k": ["requests", 0, "response"], "v": [{"value": "b"}]},
                # Truncate to the first item, then append a replacement.
                {
                    "kind": 2,
                    "k": ["requests", 0, "response"],
                    "v": [{"value": "c"}],
                    "i": 1,
                },
                {"kind": 2, "k": ["requests"], "v": [{"response": []}]},
                # Truncate without appending.
                {"kind": 2, "k": ["requests"], "i": 1},
                {"kind": 3, "k": ["tmp"]},
            )
        )

        self.assertEqual(state["customTitle"], "Title")
        self.assertEqual(len(state["requests"]), 1)
        self.assertEqual(
            [item["value"] for item in state["requests"][0]["response"]], ["a", "c"]
        )
        self.assertNotIn("tmp", state)

    def test_ignores_truncated_final_line_only(self) -> None:
        lines = _log_lines({"kind": 0, "v": {"requests": []}})
        self.assertEqual(
            replay_mutation_log([*lines, '{"kind": 1, "k"'])["requests"], []
        )

        with self.assertRaises(ValueError):
            replay_mutation_log([*lines, "{broken", *lines])

    def test_requires_initial_entry(self) -> None:
        with self.assertRaises(ValueError):
            replay_mutation_log(_log_lines({"kind": 1, "k": ["a"], "v": 1}))

    def test_normalize_file_reads_jsonl_and_enriches_from_store(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            input_file = tmp_path / "jsonl-session.jsonl"
            input_file.write_text(
                "\n".join(
                    _log_lines(
                        {
                            "kind": 0,
                            "v": {"creationDate": 1000, "requests": []},
                        },
                        {
                            "kind": 2,
                            "k": ["requests"],
                            "v": [
                                {
                                    "timestamp": 5000,
                                    "message": {"text": "hello"},
                                    "response": [{"value": "hi"}],
                                }
                            ],
                        },
                    )
                ),
                encoding="utf-8",
            )

            output = normalize_file(
                input_file,
                tmp_path / "out",
                store_session={
                    "repository": "org/repo",
                    "files_touched": ["a.py"],
                    "refs": [{"ref_type": "pr", "ref_value": "7"}],
                },
            )
            payload = json.loads(output.read_text(encoding="utf-8"))

        self.assertEqual(payload["session_id"], "jsonl-session")
        self.assertEqual(payload["request_count"], 1)
        self.assertEqual(payload["requests"][0]["user_message"], "hello")
        self.assertEqual(payload["last_message_date"], 5000)
        self.assertEqual(payload["repository"], "org/repo")
        self.assertEqual(payload["files_touched"], ["a.py"])
        self.assertEqual(payload["refs"][0]["ref_value"], "7")

    def test_enrichment_keeps_chat_file_location(self) -> None:
        normalized = enrich_from_session_store(
            {"repository": "from-git-config"}, {"repository": "from-store"}
        )
        self.assertEqual(normalized["repository"], "from-git-config")


if __name__ == "__main__":
    unittest.main()
