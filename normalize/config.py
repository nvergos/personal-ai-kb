"""
normalize.config

Shared configuration for the normalization layer.
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parent

PROJECT_ROOT = ROOT.parent

OUTPUT_DIR = PROJECT_ROOT / "normalized" / "copilot"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

CATALOG_DIR = PROJECT_ROOT / "catalog" / "outputs"

PROJECT_CHATS_FILE = CATALOG_DIR / "project_chats.csv"
CHAT_CATALOG_FILE = CATALOG_DIR / "chat_catalog.csv"

# The normalization summary lives next to the normalized files so
# the entire stage's durable artifacts sit under `normalized/`.
SUMMARY_FILE = OUTPUT_DIR.parent / "normalization_summary.json"
ANALYSIS_SCOPE_FILE = OUTPUT_DIR.parent / "analysis_scope.json"

# Candidate column names in the catalog CSV that point at the raw chat file.
# `source_file` is what the current catalog writer emits; older schemas
# used `path` or `file_path`.
CHAT_PATH_COLUMNS = ("source_file", "path", "file_path")

# Prefix catalog/build_chat_catalog.py uses to encode session-store.db
# sessions into the `source_file` column, as
# "session_store:<db_path>::<session_id>". Rows with this prefix are
# routed to normalize_session_store.py instead of normalize_session.py.
SESSION_STORE_PREFIX = "session_store:"
