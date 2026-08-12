"""
decision_rules.py

Rule tables used by the decision extractor.

TOPIC_RULES is intentionally domain-agnostic: it uses broad,
generic engineering categories rather than one specific
project's vocabulary. Users are expected to override or extend
this table by editing (or, later, by loading a user-supplied
YAML file). Keeping it generic avoids labeling every session
in every workspace with the terms of a single prior project.

DECISION_PATTERNS and IMPORTANT_TERMS are generic engineering
vocabulary and stay in the source tree.
"""

from __future__ import annotations

DECISION_PATTERNS: dict[str, list[str]] = {
    "ROOT_CAUSE": [
        "root cause",
        "caused by",
        "issue is",
        "problem is",
        "reason is",
    ],
    "DESIGN": [
        "architecture",
        "design",
        "approach",
        "strategy",
        "recommend",
    ],
    "IMPLEMENTATION": [
        "implemented",
        "implement",
        "add support",
        "add logic",
        "created",
    ],
    "BUG_FIX": [
        "fix",
        "fixed",
        "resolved",
        "bug",
        "issue",
    ],
    "VALIDATION": [
        "validated",
        "verification",
        "verify",
        "confirmed",
    ],
    "TESTING": [
        "pytest",
        "coverage",
        "unit test",
        "e2e",
        "regression test",
    ],
    "PERFORMANCE": [
        "latency",
        "performance",
        "optimize",
        "cache",
        "async",
    ],
    "DEPLOYMENT": [
        "deploy",
        "deployment",
        "production",
        "release",
    ],
    "REFACTORING": [
        "refactor",
        "cleanup",
        "simplify",
        "restructure",
    ],
}


# ---------------------------------------------------------------------------
# Generic topic rules
# ---------------------------------------------------------------------------
#
# These are intentionally broad. They act as a coarse first pass.
# Sessions that do not match any topic fall through to "general"
# and are subsequently grouped by shared filenames/entities in the
# linker — which is where the real project inference lives.
# ---------------------------------------------------------------------------

TOPIC_RULES: dict[str, list[str]] = {
    "infrastructure": [
        "terraform",
        "bicep",
        "azure",
        "aws",
        "gcp",
        "kubernetes",
        "docker",
        "helm",
    ],
    "data_engineering": [
        "etl",
        "airflow",
        "dbt",
        "pipeline",
        "warehouse",
        "snowflake",
        "databricks",
    ],
    "web_backend": [
        "fastapi",
        "django",
        "flask",
        "express",
        "endpoint",
        "rest api",
    ],
    "web_frontend": [
        "react",
        "vue",
        "angular",
        "svelte",
        "tailwind",
        "typescript",
        "javascript",
    ],
    "ml_and_ai": [
        "model",
        "embedding",
        "llm",
        "openai",
        "prompt",
        "training",
        "inference",
    ],
    "testing_and_quality": [
        "pytest",
        "coverage",
        "unit test",
        "integration test",
        "regression",
    ],
    "devops_and_ci": [
        "github actions",
        "ci/cd",
        "pipeline",
        "workflow",
        "yaml",
    ],
    "database_and_storage": [
        "postgres",
        "mysql",
        "sqlite",
        "mongodb",
        "cosmos",
        "sql query",
    ],
    "refactoring_and_cleanup": [
        "refactor",
        "cleanup",
        "restructure",
        "simplify",
    ],
    "documentation": [
        "readme",
        "docs",
        "documentation",
        "docstring",
    ],
}


IMPORTANT_TERMS: dict[str, int] = {
    "production": 15,
    "deploy": 15,
    "latency": 15,
    "performance": 12,
    "critical": 12,
    "blocking": 12,
    "root cause": 10,
    "architecture": 10,
    "stakeholder": 10,
    "validated": 8,
    "confirmed": 8,
    "fix": 5,
    "implement": 5,
}
