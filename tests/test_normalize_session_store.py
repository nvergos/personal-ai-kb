"""
Tests for normalize.normalize_session_store - the adapter that converts
session-store.db sessions (the newer SQLite-backed chat store) into the
same canonical schema normalize_session.py produces for legacy
chatSessions/*.json files.
"""

from __future__ import annotations

import importlib.util
import json
import sqlite3
import sys
import tempfile
import types
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
NORMALIZE_DIR = REPO_ROOT / "normalize"


def _load_module_from_path(name: str, path: Path) -> types.ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Could not load {name} from {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _build_fixture_db(db_path: Path) -> None:
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()
    cur.execute(
        """
        CREATE TABLE sessions (
            id TEXT PRIMARY KEY,
            cwd TEXT,
            repository TEXT,
            host_type TEXT,
            branch TEXT,
            summary TEXT,
            agent_name TEXT,
            created_at TEXT,
            updated_at TEXT
        )
        """
    )
    cur.execute(
        """
        CREATE TABLE turns (
            id INTEGER PRIMARY KEY,
            session_id TEXT,
            turn_index INTEGER,
            user_message TEXT,
            assistant_response TEXT,
            timestamp TEXT
        )
        """
    )
    cur.execute(
        """
        CREATE TABLE session_files (
            id INTEGER PRIMARY KEY,
            session_id TEXT,
            file_path TEXT,
            tool_name TEXT,
            turn_index INTEGER,
            first_seen_at TEXT
        )
        """
    )

    cur.execute(
        "INSERT INTO sessions VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            "sess-1",
            "c:\\Users\\test\\code\\demo-repo",
            "https://github.com/example/demo-repo.git",
            "vscode",
            "main",
            None,
            "GitHub Copilot Chat",
            "2026-06-01T10:00:00.000Z",
            "2026-06-01T10:05:00.000Z",
        ),
    )
    cur.executemany(
        "INSERT INTO turns VALUES (?, ?, ?, ?, ?, ?)",
        [
            (
                1,
                "sess-1",
                0,
                "Fix the bug",
                "Fixed it in main.py",
                "2026-06-01T10:00:00.000Z",
            ),
            (
                2,
                "sess-1",
                1,
                "Thanks, add a test",
                "Added test_main.py",
                "2026-06-01T10:04:00.000Z",
            ),
        ],
    )
    cur.executemany(
        "INSERT INTO session_files VALUES (?, ?, ?, ?, ?, ?)",
        [
            (1, "sess-1", "main.py", "replace_string_in_file", None, None),
            (2, "sess-1", "test_main.py", "create_file", None, None),
        ],
    )
    conn.commit()
    conn.close()


class NormalizeSessionStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        while str(NORMALIZE_DIR) in sys.path:
            sys.path.remove(str(NORMALIZE_DIR))
        sys.path.insert(0, str(NORMALIZE_DIR))

        sys.modules.pop("normalize_session_store", None)
        self.mod = _load_module_from_path(
            "normalize_session_store", NORMALIZE_DIR / "normalize_session_store.py"
        )

        self.tmp_dir = Path(tempfile.mkdtemp())
        self.db_path = self.tmp_dir / "session-store.db"
        _build_fixture_db(self.db_path)

    def test_normalize_session_store_session_shape(self) -> None:
        normalized = self.mod.normalize_session_store_session(self.db_path, "sess-1")

        self.assertEqual(normalized["source_type"], "github_copilot_session_store")
        self.assertEqual(normalized["session_id"], "sess-1")
        self.assertEqual(normalized["title"], "demo-repo (main)")
        self.assertEqual(normalized["creation_date"], "2026-06-01T10:00:00.000Z")
        self.assertEqual(normalized["last_message_date"], "2026-06-01T10:05:00.000Z")
        self.assertEqual(normalized["request_count"], 2)
        self.assertEqual(len(normalized["requests"]), 2)

        first = normalized["requests"][0]
        self.assertEqual(first["turn_number"], 1)
        self.assertEqual(first["user_message"], "Fix the bug")
        self.assertEqual(first["assistant_text"], "Fixed it in main.py")

        self.assertEqual(
            normalized["repository"], "https://github.com/example/demo-repo.git"
        )
        self.assertEqual(normalized["branch"], "main")
        self.assertIn("main.py", normalized["files_touched"])
        self.assertIn("test_main.py", normalized["files_touched"])
        self.assertEqual(normalized["tool_usage"]["create_file"], 1)

    def test_missing_session_raises(self) -> None:
        with self.assertRaises(ValueError):
            self.mod.normalize_session_store_session(self.db_path, "does-not-exist")

    def test_normalize_to_file_writes_expected_json(self) -> None:
        output_dir = self.tmp_dir / "out"
        output_file = self.mod.normalize_to_file(self.db_path, "sess-1", output_dir)

        self.assertEqual(output_file.name, "sess-1.json")
        data = json.loads(output_file.read_text(encoding="utf-8"))
        self.assertEqual(data["session_id"], "sess-1")
        self.assertEqual(data["request_count"], 2)

    def test_title_falls_back_to_cwd_when_no_summary_or_repository(self) -> None:
        conn = sqlite3.connect(self.db_path)
        cur = conn.cursor()
        cur.execute(
            "INSERT INTO sessions VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                "sess-2",
                "c:\\Users\\test\\code\\local-only-project",
                None,
                "vscode",
                None,
                None,
                None,
                "2026-06-02T10:00:00.000Z",
                "2026-06-02T10:05:00.000Z",
            ),
        )
        conn.commit()
        conn.close()

        normalized = self.mod.normalize_session_store_session(self.db_path, "sess-2")
        self.assertEqual(normalized["title"], "local-only-project")
        self.assertEqual(normalized["request_count"], 0)

    def test_rejects_session_id_path_traversal(self) -> None:
        with self.assertRaises(ValueError):
            self.mod.normalize_session_store_session(self.db_path, "../sess-1")


if __name__ == "__main__":
    unittest.main()
