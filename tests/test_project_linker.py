"""Tests for deterministic project metadata and overlapping topic groups."""

from __future__ import annotations

import importlib.util
import sys
import types
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
LINKERS_DIR = REPO_ROOT / "linkers"


def _load_module_from_path(name: str, path: Path) -> types.ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Could not load {name} from {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


class ProjectLinkerMetadataTests(unittest.TestCase):
    def setUp(self) -> None:
        path = str(LINKERS_DIR)
        while path in sys.path:
            sys.path.remove(path)
        sys.path.insert(0, path)
        sys.modules.pop("config", None)
        sys.modules.pop("cross_session_project_linker", None)
        _load_module_from_path("config", LINKERS_DIR / "config.py")
        self.mod = _load_module_from_path(
            "cross_session_project_linker",
            LINKERS_DIR / "cross_session_project_linker.py",
        )

    def test_project_contains_deterministic_summary_metadata(self) -> None:
        packs = [
            {
                "session_id": "s1",
                "metadata": {
                    "title": "Clinical Rules Deployment",
                    "request_count": 40,
                    "creation_date": "2026-01-01",
                    "last_message_date": "2026-01-02",
                },
                "themes": ["infrastructure", "general"],
                "artifacts": ["function_app.py"],
                "top_functions": [],
                "top_classes": [],
                "evidence_packs": [
                    {
                        "topic": "infrastructure",
                        "evidence_count": 4,
                        "turn_range": {"first": 1, "last": 40},
                        "representative_excerpts": ["Deploy the function app"],
                    }
                ],
            }
        ]

        projects = self.mod.build_project_objects(packs, [["s1"]])
        project = projects[0]

        self.assertEqual(project["project_name"], "Clinical Rules Deployment")
        self.assertIn("summary", project)
        self.assertEqual(project["decision_count"], 4)
        self.assertEqual(
            project["date_range"], {"first": "2026-01-01", "last": "2026-01-02"}
        )
        self.assertGreater(project["confidence"], 0)

    def test_topic_groups_allow_one_session_in_multiple_topics(self) -> None:
        packs = [
            {
                "session_id": "s1",
                "metadata": {"title": "Mixed session"},
                "evidence_packs": [
                    {
                        "topic": "infrastructure",
                        "evidence_count": 2,
                        "turn_range": {"first": 1, "last": 10},
                        "representative_excerpts": ["Configure hosting"],
                    },
                    {
                        "topic": "testing_and_quality",
                        "evidence_count": 1,
                        "turn_range": {"first": 11, "last": 20},
                        "representative_excerpts": ["Add a regression test"],
                    },
                ],
            }
        ]

        groups = self.mod.build_topic_groups(packs)

        self.assertEqual(
            {group["topic_id"] for group in groups},
            {"infrastructure", "testing_and_quality"},
        )
        self.assertTrue(all(group["session_count"] == 1 for group in groups))
        self.assertEqual(
            {
                session["turn_range"]["first"]
                for group in groups
                for session in group["sessions"]
            },
            {1, 11},
        )

    def test_noisy_prompt_title_uses_topics_and_artifact(self) -> None:
        packs = [
            {
                "session_id": "s2",
                "metadata": {
                    "title": "Can you connect to AWS and assess cost/billing estimates?",
                    "request_count": 50,
                },
                "themes": ["infrastructure"],
                "artifacts": ["s3_cost_report.py"],
                "top_functions": [],
                "top_classes": [],
                "evidence_packs": [
                    {
                        "topic": "infrastructure",
                        "evidence_count": 6,
                        "representative_excerpts": [],
                    },
                    {
                        "topic": "database_and_storage",
                        "evidence_count": 4,
                        "representative_excerpts": [],
                    },
                ],
            }
        ]

        project = self.mod.build_project_objects(packs, [["s2"]])[0]

        self.assertEqual(
            project["project_name"],
            "Infrastructure & Database And Storage: s3_cost_report.py",
        )

    def test_project_aggregates_repositories_and_branches(self) -> None:
        packs = [
            {
                "session_id": "s3",
                "metadata": {
                    "title": "Repository work",
                    "request_count": 20,
                    "repository": "https://github.com/example/service.git",
                    "branch": "main",
                },
                "themes": ["web_backend"],
                "artifacts": [],
                "evidence_packs": [],
            },
            {
                "session_id": "s4",
                "metadata": {
                    "title": "Repository tests",
                    "request_count": 20,
                    "repository": "example/service",
                    "branch": "feature/tests",
                },
                "themes": ["testing_and_quality"],
                "artifacts": [],
                "evidence_packs": [],
            },
        ]

        project = self.mod.build_project_objects(packs, [["s3", "s4"]])[0]

        self.assertEqual(len(project["repositories"]), 1)
        self.assertEqual(project["repositories"][0]["name"], "service")
        self.assertEqual(
            project["repositories"][0]["url"], "https://github.com/example/service"
        )
        self.assertEqual(
            project["repositories"][0]["branches"], ["feature/tests", "main"]
        )
        self.assertEqual(project["repositories"][0]["session_count"], 2)

    def test_project_exposes_cluster_quality_metrics(self) -> None:
        packs = [
            {
                "session_id": "s8",
                "metadata": {"title": "A", "request_count": 30},
                "themes": ["infrastructure"],
                "artifacts": [],
                "evidence_packs": [],
            },
            {
                "session_id": "s9",
                "metadata": {"title": "B", "request_count": 30},
                "themes": ["infrastructure"],
                "artifacts": [],
                "evidence_packs": [],
            },
        ]

        projects = self.mod.build_project_objects(
            packs,
            [["s8", "s9"]],
            [{"session_a": "s8", "session_b": "s9", "similarity": 0.37}],
        )

        self.assertEqual(projects[0]["quality"]["cluster_type"], "connected_cluster")
        self.assertEqual(projects[0]["quality"]["link_count"], 1)
        self.assertEqual(projects[0]["quality"]["similarity_min"], 0.37)

    def test_theme_contains_evidence_backed_knowledge_slice(self) -> None:
        packs = [
            {
                "session_id": "s5",
                "metadata": {"title": "Deployment review", "request_count": 30},
                "themes": ["infrastructure"],
                "artifacts": ["function_app.py"],
                "evidence_packs": [
                    {
                        "topic": "infrastructure",
                        "importance": 80,
                        "evidence_count": 3,
                        "turn_range": {"first": 4, "last": 18},
                        "decision_types": ["ROOT_CAUSE", "DEPLOYMENT", "VALIDATION"],
                        "representative_excerpts": [
                            "The deployment failed because the setting was missing."
                        ],
                    }
                ],
            }
        ]

        project = self.mod.build_project_objects(packs, [["s5"]])[0]
        slice_data = project["theme_details"][0]["knowledge_slices"][0]

        self.assertEqual(slice_data["turn_range"], {"first": 4, "last": 18})
        self.assertEqual(
            slice_data["knowledge_types"],
            ["Root cause", "Deployment", "Validation"],
        )
        self.assertIn("The deployment failed", slice_data["statements"][0])

    def test_project_prefers_live_duplicate_artifact_reference(self) -> None:
        packs = [
            {
                "session_id": "s6",
                "metadata": {"title": "Unresolved", "request_count": 30},
                "themes": ["infrastructure"],
                "artifacts": ["app.py"],
                "artifact_refs": [
                    {"name": "app.py", "link_type": "unresolved", "url": None}
                ],
                "evidence_packs": [],
            },
            {
                "session_id": "s7",
                "metadata": {"title": "Resolved", "request_count": 30},
                "themes": ["infrastructure"],
                "artifacts": ["app.py"],
                "artifact_refs": [
                    {
                        "name": "app.py",
                        "link_type": "workspace_file",
                        "url": "file:///c:/repo/app.py",
                    }
                ],
                "evidence_packs": [],
            },
        ]

        project = self.mod.build_project_objects(packs, [["s6", "s7"]])[0]

        self.assertEqual(project["artifact_refs"][0]["link_type"], "workspace_file")

    def test_links_ignore_ubiquitous_signals_and_themes(self) -> None:
        def pack(session_id: str, artifacts: list[str], repo: str = "") -> dict:
            return {
                "session_id": session_id,
                "metadata": {"repository": repo},
                "themes": ["infrastructure", "general"],
                "artifacts": ["README.md", "__init__.py", *artifacts],
                "top_functions": ["get"],
                "top_classes": ["Path"],
            }

        packs = [pack(f"u{i}", [f"unique_{i}.py"]) for i in range(8)]
        packs.append(pack("r1", ["routing_rules.py"]))
        packs.append(pack("r2", ["routing_rules.py"]))
        packs.append(pack("g1", [], "https://github.com/org/Svc.git"))
        packs.append(pack("g2", [], "org/svc"))

        links = self.mod.build_links(packs)

        self.assertEqual(
            {frozenset((x["session_a"], x["session_b"])) for x in links},
            {frozenset(("r1", "r2")), frozenset(("g1", "g2"))},
        )


if __name__ == "__main__":
    unittest.main()
