"""
linkers.config

Shared configuration for the project-linking pipeline.

Thresholds and weights are declared here so every knob the
linker exposes lives in one place.
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REPORT_DIR = ROOT / "reports"
NORMALIZED_DIR = ROOT / "normalized" / "copilot"
ANALYSIS_SCOPE_FILE = ROOT / "normalized" / "analysis_scope.json"

SESSION_PACK_DIR = ROOT / "outputs" / "session_packs"

PROJECT_GRAPH_DIR = ROOT / "outputs" / "project_graph"
PROJECT_GRAPH_DIR.mkdir(parents=True, exist_ok=True)

PROJECTS_FILE = PROJECT_GRAPH_DIR / "projects.json"
SESSION_LINKS_FILE = PROJECT_GRAPH_DIR / "session_links.json"
TOPIC_GROUPS_FILE = PROJECT_GRAPH_DIR / "topic_groups.json"
LINKER_SUMMARY_FILE = PROJECT_GRAPH_DIR / "linker_summary.json"

# ---------------------------------------------------------------------------
# Similarity configuration
# ---------------------------------------------------------------------------
#
# Session-to-session similarity is a weighted sum of IDF-weighted Jaccard
# scores over the *distinctive* values of each signal set (weights sum to
# 1.0). A value is distinctive when it appears in at least two sessions but
# no more than MAX_SIGNAL_SESSION_SHARE of them, so ubiquitous names such as
# `README.md`, `__init__.py`, `get`, or `Path` cannot chain unrelated work
# into one giant cluster. Themes are not used for linking: they come from a
# small fixed taxonomy that most long sessions touch almost entirely.
# ---------------------------------------------------------------------------

SIMILARITY_THRESHOLD = 0.15

SIMILARITY_WEIGHTS = {
    "artifacts": 0.50,
    "functions": 0.20,
    "classes": 0.15,
    "repository": 0.15,
}

MAX_SIGNAL_SESSION_SHARE = 0.15
