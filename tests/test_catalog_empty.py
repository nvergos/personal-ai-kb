from __future__ import annotations

import importlib.util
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
        module.discover_chat_files = lambda: []
        module.discover_session_store_sessions = lambda: []

        module.build_catalog()

        catalog = pd.read_csv(module.CATALOG_FILE)
        errors = pd.read_csv(module.ERROR_FILE)
        self.assertTrue(catalog.empty)
        self.assertEqual(list(catalog.columns), module.CATALOG_COLUMNS)
        self.assertEqual(list(errors.columns), module.ERROR_COLUMNS)


if __name__ == "__main__":
    unittest.main()
