"""
extractors.config

Shared configuration for the extractor pipeline.

Design principles honoured here:

- No execution at import time beyond directory creation.
- No dependency on `sys.argv`.
- All per-session filenames are produced by pure helper
  functions that take `session_id` as an argument.
- All numeric thresholds are declared here (not scattered
  through individual extractor scripts).
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

# ---------------------------------------------------------------------------
# Roots
# ---------------------------------------------------------------------------

ROOT = Path(__file__).resolve().parent.parent

NORMALIZED_DIR = ROOT / "normalized" / "copilot"
ANALYSIS_SCOPE_FILE = ROOT / "normalized" / "analysis_scope.json"

REPORT_DIR = ROOT / "reports"
REPORT_DIR.mkdir(parents=True, exist_ok=True)

SESSION_PACK_DIR = ROOT / "outputs" / "session_packs"
SESSION_PACK_DIR.mkdir(parents=True, exist_ok=True)

EXTRACTION_SUMMARY_FILE = SESSION_PACK_DIR.parent / "extraction_summary.json"

# ---------------------------------------------------------------------------
# Per-session path helpers
# ---------------------------------------------------------------------------


def chat_file_for(session_id: str) -> Path:
    return NORMALIZED_DIR / f"{validate_session_id(session_id)}.json"


def entities_file_for(session_id: str) -> Path:
    return REPORT_DIR / f"{validate_session_id(session_id)}_entities.csv"


def window_analysis_file_for(session_id: str) -> Path:
    return REPORT_DIR / f"{validate_session_id(session_id)}_window_analysis.csv"


def workstreams_csv_for(session_id: str) -> Path:
    return REPORT_DIR / f"{validate_session_id(session_id)}_workstreams.csv"


def workstreams_md_for(session_id: str) -> Path:
    return REPORT_DIR / f"{validate_session_id(session_id)}_workstreams.md"


def entity_shifts_csv_for(session_id: str) -> Path:
    return REPORT_DIR / f"{validate_session_id(session_id)}_entity_shifts.csv"


def significant_entity_shifts_csv_for(session_id: str) -> Path:
    return (
        REPORT_DIR / f"{validate_session_id(session_id)}_significant_entity_shifts.csv"
    )


def entity_shifts_md_for(session_id: str) -> Path:
    return REPORT_DIR / f"{validate_session_id(session_id)}_entity_shifts.md"


def decisions_file_for(session_id: str) -> Path:
    return REPORT_DIR / f"{validate_session_id(session_id)}_decisions.csv"


def decision_clusters_csv_for(session_id: str) -> Path:
    return REPORT_DIR / f"{validate_session_id(session_id)}_decision_clusters.csv"


def decision_clusters_md_for(session_id: str) -> Path:
    return REPORT_DIR / f"{validate_session_id(session_id)}_decision_clusters.md"


def project_facts_file_for(session_id: str) -> Path:
    return REPORT_DIR / f"{validate_session_id(session_id)}_project_facts.json"


def session_pack_file_for(session_id: str) -> Path:
    return SESSION_PACK_DIR / f"{validate_session_id(session_id)}.json"


# ---------------------------------------------------------------------------
# Thresholds shared across extractors
# ---------------------------------------------------------------------------

# Windowing (turns per window) — shared by workstream + entity-shift detection.
WINDOW_SIZE = 25

# Workstream detection.
WORKSTREAM_SIMILARITY_THRESHOLD = 0.35

# Entity shift detection.
EMERGENCE_THRESHOLD = 2.0

# Top-N entity limit for building set-based signatures.
TOP_ENTITY_N = 15

# Session pack.
SESSION_PACK_SCHEMA_VERSION = "1.1"
TOP_ENTITIES_IN_PACK = 50
TOP_ENTITY_SHIFTS_IN_PACK = 20

_SAFE_SESSION_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,254}$")


def validate_session_id(value: str) -> str:
    """Reject session ids that cannot safely be used as filenames."""

    if not _SAFE_SESSION_ID.fullmatch(value):
        raise argparse.ArgumentTypeError(
            "session_id may contain only letters, numbers, dots, underscores, "
            "and hyphens (maximum 255 characters)"
        )
    return value


# ---------------------------------------------------------------------------
# CLI helper for individual extractor scripts
# ---------------------------------------------------------------------------


def build_session_arg_parser(description: str) -> argparse.ArgumentParser:
    """
    Standard argument parser for single-session extractor scripts.

    Every extractor accepts a single positional `session_id` argument.
    Centralising the parser keeps `--help` output uniform across
    the pipeline.
    """

    parser = argparse.ArgumentParser(description=description)
    parser.add_argument(
        "session_id",
        type=validate_session_id,
        help="Normalized session id (basename of normalized/copilot/<id>.json).",
    )
    return parser
