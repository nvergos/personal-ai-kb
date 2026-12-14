from __future__ import annotations

import importlib.util
import json
import sqlite3
import sys
import tempfile
import types
import unittest
from pathlib import Path

import pandas as pd

REPO_ROOT = Path(__file__).resolve().parent.parent
CATALOG_DIR = REPO_ROOT / "catalog"


def _load_module_from_path(name: str, path: Path) -> types.ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Could not load {name} from {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


class EmptyCatalogTests(unittest.TestCase):
    def test_empty_discovery_writes_readable_header_only_csvs(self) -> None:
        while str(CATALOG_DIR) in sys.path:
            sys.path.remove(str(CATALOG_DIR))
        sys.path.insert(0, str(CATALOG_DIR))

        for name in ("config", "build_chat_catalog"):
            sys.modules.pop(name, None)

        _load_module_from_path("config", CATALOG_DIR / "config.py")
        module = _load_module_from_path(
            "build_chat_catalog", CATALOG_DIR / "build_chat_catalog.py"
        )

        output_dir = Path(tempfile.mkdtemp())
        module.CATALOG_FILE = output_dir / "catalog.csv"
        module.ERROR_FILE = output_dir / "errors.csv"
        module.CHAT_METADATA_CACHE = output_dir / "cache.json"
        module.discover_chat_files = lambda: []
        module.discover_session_store_sessions = lambda: []

        module.build_catalog()

        catalog = pd.read_csv(module.CATALOG_FILE)
        errors = pd.read_csv(module.ERROR_FILE)
        self.assertTrue(catalog.empty)
        self.assertEqual(list(catalog.columns), module.CATALOG_COLUMNS)
        self.assertEqual(list(errors.columns), module.ERROR_COLUMNS)


def _write_store(db_path: Path, session_id: str, *, vscode_schema: bool) -> None:
    extra = ", agent_name TEXT" if vscode_schema else ""
    conn = sqlite3.connect(db_path)
    conn.execute(
        "CREATE TABLE sessions (id TEXT, cwd TEXT, repository TEXT, branch TEXT, "
        f"summary TEXT, created_at TEXT, updated_at TEXT{extra})"
    )
    conn.execute("CREATE TABLE turns (session_id TEXT, turn_index INTEGER)")
    conn.execute(
        "INSERT INTO sessions (id, summary, created_at, updated_at) "
        "VALUES (?, 'Store title', '2026-01-01T00:00:00Z', '2026-01-02T00:00:00Z')",
        (session_id,),
    )
    conn.execute("INSERT INTO turns VALUES (?, 0)", (session_id,))
    conn.commit()
    conn.close()


class CatalogSourceTests(unittest.TestCase):
    def setUp(self) -> None:
        while str(CATALOG_DIR) in sys.path:
            sys.path.remove(str(CATALOG_DIR))
        sys.path.insert(0, str(CATALOG_DIR))
        for name in ("config", "build_chat_catalog"):
            sys.modules.pop(name, None)
        _load_module_from_path("config", CATALOG_DIR / "config.py")
        self.mod = _load_module_from_path(
            "build_chat_catalog", CATALOG_DIR / "build_chat_catalog.py"
        )

        self.root = Path(tempfile.mkdtemp())
        self.mod.CATALOG_FILE = self.root / "catalog.csv"
        self.mod.ERROR_FILE = self.root / "errors.csv"
        self.mod.CHAT_METADATA_CACHE = self.root / "cache.json"

        chat_dir = self.root / "workspaceStorage" / "ws1" / "chatSessions"
        chat_dir.mkdir(parents=True)
        (chat_dir / "shared.json").write_text(
            json.dumps({"requests": [{}]}), encoding="utf-8"
        )
        (chat_dir / "shared.jsonl").write_text(
            "\n".join(
                json.dumps(entry)
                for entry in (
                    {"kind": 0, "v": {"creationDate": 1, "requests": []}},
                    {"kind": 1, "k": ["customTitle"], "v": "Jsonl title"},
                    {
                        "kind": 2,
                        "k": ["requests"],
                        "v": [{"timestamp": 10}, {"timestamp": 20}],
                    },
                )
            ),
            encoding="utf-8",
        )
        self.vscode_db = self.root / "vscode.db"
        self.cli_db = self.root / "cli.db"
        _write_store(self.vscode_db, "shared", vscode_schema=True)
        _write_store(self.cli_db, "cli-only", vscode_schema=False)

        self.mod.discover_workspace_roots = lambda: [
            (self.root / "workspaceStorage", "local")
        ]
        self.mod.discover_session_store_dbs = lambda: [
            (self.vscode_db, "local", "copilot_session_store"),
            (self.cli_db, "local", "copilot_cli_session_store"),
        ]

    def test_jsonl_wins_duplicates_and_cli_store_is_cataloged(self) -> None:
        self.mod.build_catalog()
        catalog = pd.read_csv(self.mod.CATALOG_FILE).set_index("session_id")

        shared = catalog.loc["shared"]
        self.assertTrue(shared["source_file"].endswith("shared.jsonl"))
        self.assertEqual(shared["title"], "Jsonl title")
        self.assertEqual(shared["request_count"], 2)
        self.assertEqual(shared["updated_ms"], 20)
        self.assertIn(str(self.vscode_db), shared["session_store_ref"])

        cli = catalog.loc["cli-only"]
        self.assertEqual(cli["source_type"], "copilot_cli_session_store")
        self.assertEqual(cli["title"], "Store title")

    def test_unchanged_chat_files_are_served_from_cache(self) -> None:
        self.mod.build_catalog()

        def fail(_path):
            raise AssertionError("cached chat file was re-read")

        self.mod.load_chat_session = fail
        self.mod.build_catalog()

        catalog = pd.read_csv(self.mod.CATALOG_FILE).set_index("session_id")
        self.assertEqual(catalog.loc["shared", "request_count"], 2)


if __name__ == "__main__":
    unittest.main()
