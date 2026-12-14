"""
Tests for the remote (SSH) discovery/catalog wiring.

These tests never touch a real network or SSH connection - they only
exercise the pure-Python config/parsing logic:

- discovery.inventory_remote_sessions.load_hosts()
- catalog.config.discover_workspace_roots()
"""

from __future__ import annotations

import importlib.util
import io
import subprocess
import sys
import tarfile
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
DISCOVERY_DIR = REPO_ROOT / "discovery"
CATALOG_DIR = REPO_ROOT / "catalog"


def _load_module_from_path(name: str, path: Path) -> types.ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Could not load {name} from {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


class LoadHostsTests(unittest.TestCase):
    def setUp(self) -> None:
        for path in (str(DISCOVERY_DIR), str(CATALOG_DIR)):
            while path in sys.path:
                sys.path.remove(path)
        sys.path.insert(0, str(DISCOVERY_DIR))

        for name in ("config", "inventory_remote_sessions"):
            sys.modules.pop(name, None)

        self.disc_config = _load_module_from_path("config", DISCOVERY_DIR / "config.py")
        self.remote = _load_module_from_path(
            "inventory_remote_sessions", DISCOVERY_DIR / "inventory_remote_sessions.py"
        )

    def test_missing_file_returns_empty_list(self) -> None:
        missing = Path(tempfile.mkdtemp()) / "does_not_exist.yaml"
        self.assertEqual(self.remote.load_hosts(missing), [])

    def test_parses_hosts_from_yaml(self) -> None:
        tmp_dir = Path(tempfile.mkdtemp())
        hosts_file = tmp_dir / "remote_hosts.yaml"
        hosts_file.write_text(
            "hosts:\n"
            "  - alias: dev-vm\n"
            "    host: dev-vm\n"
            "  - alias: gpu-box\n"
            "    host: ubuntu@10.0.0.42\n"
            "    remote_user_dir: /home/ubuntu/.vscode-server/data/User\n",
            encoding="utf-8",
        )

        hosts = self.remote.load_hosts(hosts_file)

        self.assertEqual(len(hosts), 2)
        self.assertEqual(hosts[0]["alias"], "dev-vm")
        self.assertEqual(
            hosts[1]["remote_user_dir"], "/home/ubuntu/.vscode-server/data/User"
        )

    def test_empty_yaml_returns_empty_list(self) -> None:
        tmp_dir = Path(tempfile.mkdtemp())
        hosts_file = tmp_dir / "remote_hosts.yaml"
        hosts_file.write_text("", encoding="utf-8")

        self.assertEqual(self.remote.load_hosts(hosts_file), [])

    def test_default_remote_dir_expands_against_remote_home(self) -> None:
        completed = subprocess.CompletedProcess(
            args=[], returncode=0, stdout=b"/home/example", stderr=b""
        )
        with mock.patch.object(self.remote, "_ssh", return_value=completed):
            resolved = self.remote._resolve_remote_dir(
                "dev-vm", "$HOME/.vscode-server/data/User"
            )

        self.assertEqual(resolved, "/home/example/.vscode-server/data/User")

    def test_rejects_path_traversal_alias_without_connecting(self) -> None:
        with mock.patch.object(self.remote, "_ssh") as ssh:
            row = self.remote.sync_host({"alias": "../escape", "host": "dev-vm"})

        self.assertIn("invalid 'alias'", row["error"])
        ssh.assert_not_called()

    def test_rejects_unsafe_remote_relative_paths(self) -> None:
        self.assertTrue(
            self.remote._is_safe_relative_path(
                "workspaceStorage/abc/chatSessions/session.json"
            )
        )
        self.assertFalse(self.remote._is_safe_relative_path("../../private.txt"))
        self.assertFalse(self.remote._is_safe_relative_path("/etc/passwd"))

    def test_archive_extraction_cannot_escape_cache(self) -> None:
        archive_buffer = io.BytesIO()
        payload = b"not safe"
        with tarfile.open(fileobj=archive_buffer, mode="w") as archive:
            member = tarfile.TarInfo("../../outside.txt")
            member.size = len(payload)
            archive.addfile(member, io.BytesIO(payload))

        cache_dir = Path(tempfile.mkdtemp()) / "cache"
        extracted = self.remote._extract_archive(
            archive_buffer.getvalue(), ["../../outside.txt"], cache_dir
        )

        self.assertEqual(extracted, 0)
        self.assertFalse((cache_dir.parent / "outside.txt").exists())

    def _sync_with_listing(self, vscode_listing: bytes, cli_listing: bytes):
        def fake_ssh(_host, command):
            if command.startswith("printf"):
                stdout = b"/home/example"
            elif ".copilot" in command and "workspaceStorage" not in command:
                stdout = cli_listing
            else:
                stdout = vscode_listing
            return subprocess.CompletedProcess([], 0, stdout=stdout, stderr=b"")

        pulls = []

        def fake_pull(_host, remote_dir, paths, _local_dir):
            pulls.append((remote_dir, list(paths)))
            return len(paths)

        with (
            mock.patch.object(self.remote, "_ssh", side_effect=fake_ssh),
            mock.patch.object(self.remote, "_tar_pull", side_effect=fake_pull),
        ):
            row = self.remote.sync_host({"alias": "dev-vm", "host": "dev-vm"})
        return row, pulls

    def test_host_without_vscode_data_is_not_an_error(self) -> None:
        row, _ = self._sync_with_listing(b"", b"")

        self.assertEqual(row["error"], "")
        self.assertTrue(row["reachable"])
        self.assertEqual(row["chat_files_synced"], 0)

    def test_syncs_jsonl_chats_and_cli_store_from_home(self) -> None:
        row, pulls = self._sync_with_listing(
            b"workspaceStorage/w/chatSessions/a.jsonl\n",
            b".copilot/session-store.db\n",
        )

        self.assertEqual(row["error"], "")
        self.assertEqual(
            pulls,
            [
                (
                    "/home/example/.vscode-server/data/User",
                    ["workspaceStorage/w/chatSessions/a.jsonl"],
                ),
                ("/home/example", [".copilot/session-store.db"]),
            ],
        )

    def test_vscode_discovery_tolerates_missing_user_dir(self) -> None:
        completed = subprocess.CompletedProcess([], 0, stdout=b"", stderr=b"")
        with mock.patch.object(self.remote, "_ssh", return_value=completed) as ssh:
            self.remote._remote_find_session_files("dev-vm", "/missing")

        command = ssh.call_args.args[1]
        self.assertTrue(command.startswith("if cd /missing 2>/dev/null; then"))
        self.assertIn("*.jsonl", command)


class DiscoverWorkspaceRootsTests(unittest.TestCase):
    def setUp(self) -> None:
        for path in (str(DISCOVERY_DIR), str(CATALOG_DIR)):
            while path in sys.path:
                sys.path.remove(path)
        sys.path.insert(0, str(CATALOG_DIR))

        sys.modules.pop("config", None)
        self.catalog_config = _load_module_from_path(
            "config", CATALOG_DIR / "config.py"
        )

        self.tmp_root = Path(tempfile.mkdtemp())
        self.catalog_config.REMOTE_CACHE_DIR = self.tmp_root

    def test_local_only_when_no_remote_cache(self) -> None:
        empty_cache = self.tmp_root / "no_such_dir"
        self.catalog_config.REMOTE_CACHE_DIR = empty_cache

        roots = self.catalog_config.discover_workspace_roots()

        self.assertEqual(len(roots), 1)
        self.assertEqual(roots[0][1], "local")

    def test_includes_synced_remote_host(self) -> None:
        remote_ws = self.tmp_root / "dev-vm" / "workspaceStorage"
        remote_ws.mkdir(parents=True)

        roots = self.catalog_config.discover_workspace_roots()
        hosts = {source_host for _, source_host in roots}

        self.assertIn("local", hosts)
        self.assertIn("dev-vm", hosts)
        self.assertEqual(len(roots), 2)

    def test_ignores_host_dir_without_workspace_storage(self) -> None:
        (self.tmp_root / "incomplete-host").mkdir(parents=True)

        roots = self.catalog_config.discover_workspace_roots()

        self.assertEqual(len(roots), 1)
        self.assertEqual(roots[0][1], "local")


if __name__ == "__main__":
    unittest.main()
