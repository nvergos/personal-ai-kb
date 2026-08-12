"""
entity_utils.py

Shared entity extraction utilities used throughout
the extractor pipeline.

Provides:

- entity regex patterns
- stopword filtering
- file/function/class/field extraction
"""

import re
from collections import Counter
from pathlib import Path

# ==========================================================
# PATTERNS
# ==========================================================

FILE_PATTERN = re.compile(
    r"([\w\-/\\\.]+\.(?:py|sql|csv|json|yaml|yml|xlsx|xls|md|txt))",
    re.IGNORECASE,
)

FUNCTION_PATTERN = re.compile(r"\b([A-Za-z_][A-Za-z0-9_]+)\(")

CLASS_DECLARATION_PATTERN = re.compile(r"\bclass\s+([A-Z][A-Za-z0-9_]*)\b")
CLASS_CALL_PATTERN = re.compile(r"\b([A-Z][A-Za-z0-9_]{2,})\(")

FIELD_PATTERN = re.compile(r"\b[A-Z][A-Z0-9_]{3,}\b")


# ==========================================================
# STOPWORDS
# ==========================================================

STOP_FUNCTIONS = {
    "append",
    "dict",
    "join",
    "len",
    "list",
    "lower",
    "open",
    "print",
    "range",
    "set",
    "sorted",
    "split",
    "str",
    "upper",
}

STOP_FIELDS = {
    "TRUE",
    "FALSE",
    "NULL",
    "WITH",
    "FROM",
    "ONLY",
    "THEN",
    "WHEN",
    "DATA",
    "STEP",
}


# ==========================================================
# RAW ENTITY EXTRACTION
# ==========================================================


def extract_entity_tuples(text: str):
    """
    Returns:

    [
        ("FILE", "..."),
        ("FUNCTION", "..."),
        ("CLASS", "..."),
        ("FIELD", "...")
    ]
    """

    entities = []

    for match in FILE_PATTERN.findall(text):
        entities.append(("FILE", Path(match).name))

    for match in FUNCTION_PATTERN.findall(text):
        if match not in STOP_FUNCTIONS and not match[0].isupper():
            entities.append(("FUNCTION", match))

    for match in CLASS_DECLARATION_PATTERN.findall(text):
        entities.append(("CLASS", match))

    for match in CLASS_CALL_PATTERN.findall(text):
        entities.append(("CLASS", match))

    for match in FIELD_PATTERN.findall(text):
        if match not in STOP_FIELDS:
            entities.append(("FIELD", match))

    return entities


# ==========================================================
# STRUCTURED EXTRACTION
# ==========================================================


def extract_entity_counters(text: str):
    """
    Returns separate counters for each entity type.
    """

    files = Counter()
    functions = Counter()
    classes = Counter()
    fields = Counter()

    for entity_type, value in extract_entity_tuples(text):
        if entity_type == "FILE":
            files[value] += 1

        elif entity_type == "FUNCTION":
            functions[value] += 1

        elif entity_type == "CLASS":
            classes[value] += 1

        elif entity_type == "FIELD":
            fields[value] += 1

    return {
        "files": files,
        "functions": functions,
        "classes": classes,
        "fields": fields,
    }


# ==========================================================
# HELPERS
# ==========================================================


def top_entity_set(counter, n=15):
    return {key for key, _ in counter.most_common(n)}
