"""
search.config

Shared paths for the full-text search layer over the knowledge base.
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

NORMALIZED_DIR = ROOT / "normalized" / "copilot"
SESSION_PACK_DIR = ROOT / "outputs" / "session_packs"
ANALYSIS_SCOPE_FILE = ROOT / "normalized" / "analysis_scope.json"
PROJECTS_FILE = ROOT / "outputs" / "project_graph" / "projects.json"

OUTPUT_DIR = ROOT / "outputs"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

INDEX_DB = OUTPUT_DIR / "kb_search_index.db"
