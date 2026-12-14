from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import run_pipeline


def _result(name: str, status: str) -> dict:
    return {
        "stage": name,
        "status": status,
        "started_at": "",
        "completed_at": "",
        "error": None if status == "success" else "boom",
    }


class RunPipelineTests(unittest.TestCase):
    def setUp(self) -> None:
        self.summary_file = Path(tempfile.mkdtemp()) / "summary.json"
        patcher = mock.patch.object(
            run_pipeline, "PIPELINE_SUMMARY_FILE", self.summary_file
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def _run(self, failing_stage: str, argv: list[str]) -> tuple[int, list[str]]:
        called: list[str] = []

        def fake_run_stage(name, *_args, **_kwargs):
            called.append(name)
            return _result(name, "failed" if name == failing_stage else "success")

        with mock.patch.object(run_pipeline, "run_stage", side_effect=fake_run_stage):
            code = run_pipeline.main(argv)
        return code, called

    def test_discovery_failure_is_warning_and_later_stages_run(self) -> None:
        code, called = self._run("discovery", ["--with-discovery"])

        self.assertEqual(code, 0)
        self.assertEqual(called[0], "discovery")
        self.assertIn("search", called)
        summary = json.loads(self.summary_file.read_text(encoding="utf-8"))
        self.assertEqual(summary["warning_count"], 1)
        self.assertEqual(summary["failure_count"], 0)
        self.assertEqual(summary["results"][0]["status"], "warning")

    def test_required_stage_failure_stops_pipeline(self) -> None:
        code, called = self._run("catalog", [])

        self.assertEqual(code, 1)
        self.assertEqual(called, ["catalog"])

    def test_serve_runs_only_after_success(self) -> None:
        with mock.patch.object(run_pipeline, "serve_webui") as serve:
            code, _ = self._run("catalog", ["--serve"])
        self.assertEqual(code, 1)
        serve.assert_not_called()

        with mock.patch.object(run_pipeline, "serve_webui") as serve:
            code, _ = self._run("none", ["--serve", "--port", "8123"])
        self.assertEqual(code, 0)
        serve.assert_called_once_with(8123)


if __name__ == "__main__":
    unittest.main()
