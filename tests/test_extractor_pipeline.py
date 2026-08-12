"""
Tests for the extractor pipeline against the tiny fixture.

Runs the full extractor pipeline end-to-end in-process and
asserts the resulting session pack has the expected shape.
"""

from __future__ import annotations

import importlib
import importlib.util
import json
import shutil
import sys
import tempfile
import types
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
EXTRACTORS_DIR = REPO_ROOT / "extractors"
NORMALIZE_DIR = REPO_ROOT / "normalize"
TESTS_DIR = Path(__file__).resolve().parent


def _load_module_from_path(name: str, path: Path) -> types.ModuleType:
    """
    Load a module from an explicit file path, bypassing sys.path resolution.

    Multiple layers of the repo ship a `config.py`. Relying on sys.path
    ordering to import "the right" one is fragile inside a shared test
    process — we resolve directly to the file we want.
    """
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Could not load {name} from {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


class ExtractorPipelineTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.mkdtemp(prefix="paikb-test-")
        self.tmp_path = Path(self.tmp)

        # Ensure the extractors directory wins for module resolution
        # in case a prior test polluted sys.path with another layer's
        # `config.py`.
        for path in (str(NORMALIZE_DIR), str(EXTRACTORS_DIR), str(TESTS_DIR)):
            while path in sys.path:
                sys.path.remove(path)
        sys.path.insert(0, str(NORMALIZE_DIR))
        sys.path.insert(0, str(TESTS_DIR))
        sys.path.insert(0, str(EXTRACTORS_DIR))

        # Force-load the extractors' config module by explicit path so
        # subsequent `import config` inside extractor scripts resolves
        # to the same module we've just monkey-patched.
        for cached in [
            "config",
            "extract_entities",
            "detect_workstreams",
            "detect_entity_shifts",
            "extract_decisions",
            "cluster_decisions",
            "extract_project_facts",
            "build_session_pack",
            "windows",
            "entity_utils",
            "decision_rules",
            "normalize_session",
        ]:
            sys.modules.pop(cached, None)

        extractor_config = _load_module_from_path(
            "config", EXTRACTORS_DIR / "config.py"
        )

        self._orig_normalized = extractor_config.NORMALIZED_DIR
        self._orig_reports = extractor_config.REPORT_DIR
        self._orig_packs = extractor_config.SESSION_PACK_DIR

        extractor_config.NORMALIZED_DIR = self.tmp_path / "normalized"
        extractor_config.REPORT_DIR = self.tmp_path / "reports"
        extractor_config.SESSION_PACK_DIR = self.tmp_path / "packs"

        extractor_config.NORMALIZED_DIR.mkdir(parents=True, exist_ok=True)
        extractor_config.REPORT_DIR.mkdir(parents=True, exist_ok=True)
        extractor_config.SESSION_PACK_DIR.mkdir(parents=True, exist_ok=True)

        self.extractor_config = extractor_config

        # Load the normalizer AFTER we've stabilised sys.path so its
        # lazy `from config import OUTPUT_DIR` inside main() (never
        # invoked here) would not conflict with our patched module.
        from fixtures import raw_copilot_session  # noqa: WPS433
        from normalize_session import normalize_file  # noqa: WPS433

        source_file = self.tmp_path / "raw.json"
        source_file.write_text(json.dumps(raw_copilot_session()), encoding="utf-8")
        normalize_file(source_file, extractor_config.NORMALIZED_DIR)

        self.session_id = "raw"

    def tearDown(self) -> None:
        cfg = self.extractor_config
        cfg.NORMALIZED_DIR = self._orig_normalized
        cfg.REPORT_DIR = self._orig_reports
        cfg.SESSION_PACK_DIR = self._orig_packs

        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_full_pipeline_produces_valid_session_pack(self) -> None:
        # Import extractor stages AFTER config has been patched.
        import build_session_pack
        import cluster_decisions
        import detect_entity_shifts
        import detect_workstreams
        import extract_decisions
        import extract_entities
        import extract_project_facts

        # Reload each stage to be sure they see the patched paths
        # in case a previous test cached them against a different
        # `config` module identity.
        for mod in (
            extract_entities,
            detect_workstreams,
            detect_entity_shifts,
            extract_decisions,
            cluster_decisions,
            extract_project_facts,
            build_session_pack,
        ):
            importlib.reload(mod)

        argv = [self.session_id]

        extract_entities.main(argv)
        detect_workstreams.main(argv)
        detect_entity_shifts.main(argv)
        extract_decisions.main(argv)
        cluster_decisions.main(argv)
        extract_project_facts.main(argv)
        build_session_pack.main(argv)

        pack_file = self.extractor_config.SESSION_PACK_DIR / f"{self.session_id}.json"
        self.assertTrue(pack_file.exists(), f"pack file missing: {pack_file}")

        pack = json.loads(pack_file.read_text(encoding="utf-8"))
        self.assertEqual(pack["session_id"], self.session_id)
        self.assertIn("schema_version", pack)
        self.assertIn("themes", pack)
        self.assertIn("artifacts", pack)
        self.assertIn("artifact_refs", pack)
        self.assertIn("workstreams", pack)
        self.assertIn("decision_clusters", pack)
        self.assertIn("evidence_packs", pack)
        self.assertIn("warnings", pack)


if __name__ == "__main__":
    unittest.main()
