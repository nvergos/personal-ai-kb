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
# Session-to-session similarity is a weighted Jaccard over four
# signal sets pulled from the session pack. Weights sum to 1.0.
# Themes remain the strongest single signal because they represent
# semantically-grouped topics, but they are no longer the sole signal
# (previously the linker used themes + artifacts only, which is very
# weak now that themes are broad/generic).
# ---------------------------------------------------------------------------

SIMILARITY_THRESHOLD = 0.35

SIMILARITY_WEIGHTS = {
    "themes": 0.35,
    "artifacts": 0.30,
    "functions": 0.20,
    "classes": 0.15,
}

# Skip the pairwise comparison entirely when two packs share zero
# artifacts AND zero themes AND zero functions AND zero classes.
# This is a cheap O(1) block that turns the O(N^2) linker loop into
# a near-linear operation for large corpora with narrow project
# overlap.
BLOCK_ON_SIGNAL_KEYS = ("themes", "artifacts", "functions", "classes")
