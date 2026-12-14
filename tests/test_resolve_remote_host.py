"""
Tests for catalog.build_chat_catalog.resolve_remote_host - detecting VS
Code Remote-SSH sessions from the `workspace.json` folder URI.

Context: Remote-SSH chat sessions store their data on the CLIENT
machine (same local workspaceStorage tree the pipeline already scans),
not on the remote host. The only way to tell a session came from a VM
is to inspect the sibling `workspace.json`'s `folder` field for a
`vscode-remote://ssh-remote+<host>/<path>` URI.
"""

from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import types
import unittest
from pathlib import Path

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


class ResolveRemoteHostTests(unittest.TestCase):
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

        self.tmp_root = Path(tempfile.mkdtemp())

    def _make_workspace(self, folder_value: str | None) -> Path:
        workspace_dir = self.tmp_root / "workspaceStorage" / "abc123"
        chat_dir = workspace_dir / "chatSessions"
        chat_dir.mkdir(parents=True)
        chat_file = chat_dir / "session1.json"
        chat_file.write_text("{}", encoding="utf-8")

        if folder_value is not None:
            (workspace_dir / "workspace.json").write_text(
                json.dumps({"folder": folder_value}), encoding="utf-8"
            )

        return chat_file

    def test_local_folder_keeps_default_host(self) -> None:
        chat_file = self._make_workspace("file:///c%3A/Users/test/code/demo")
        self.assertEqual(self.mod.resolve_remote_host(chat_file, "local"), "local")

    def test_missing_workspace_json_keeps_default_host(self) -> None:
        chat_file = self._make_workspace(None)
        self.assertEqual(self.mod.resolve_remote_host(chat_file, "local"), "local")

    def test_ssh_remote_folder_resolves_to_host_alias(self) -> None:
        chat_file = self._make_workspace(
            "vscode-remote://ssh-remote%2Bmy-vm.example.com/home/user/project"
        )
        self.assertEqual(
            self.mod.resolve_remote_host(chat_file, "local"), "my-vm.example.com"
        )

    def test_ssh_remote_with_short_alias(self) -> None:
        chat_file = self._make_workspace("vscode-remote://ssh-remote%2Bdev-vm/data")
        self.assertEqual(self.mod.resolve_remote_host(chat_file, "local"), "dev-vm")

    def test_canonical_host_merges_alias_fqdn_and_user_spellings(self) -> None:
        ssh_config = self.tmp_root / "ssh_config"
        ssh_config.write_text(
            "Host *\n  User me\n"
            "Host vm-001 vm\n  HostName VM-001.corp.example.com\n"
            "Match host other\n  HostName ignored.example.com\n",
            encoding="utf-8",
        )
        aliases = self.mod.load_ssh_host_aliases(ssh_config)

        spellings = ["vm", "vm-001", "VM-001.corp.example.com", "me@vm-001"]
        self.assertEqual(
            {self.mod.canonical_host(name, aliases) for name in spellings},
            {"vm-001"},
        )
        self.assertEqual(self.mod.canonical_host("local", aliases), "local")
        self.assertEqual(self.mod.canonical_host("10.0.0.5", aliases), "10.0.0.5")
        self.assertNotIn("other", aliases)


if __name__ == "__main__":
    unittest.main()
