"""
cross_session_project_linker.py

Link session packs into project clusters.

Inputs
------
outputs/session_packs/*.json

Outputs
-------
outputs/project_graph/session_links.json
outputs/project_graph/projects.json
outputs/project_graph/linker_summary.json
"""

from __future__ import annotations

import json
import sys
from collections import Counter, defaultdict
from itertools import combinations
from pathlib import Path

from config import (
    BLOCK_ON_SIGNAL_KEYS,
    LINKER_SUMMARY_FILE,
    PROJECTS_FILE,
    SESSION_LINKS_FILE,
    SESSION_PACK_DIR,
    SIMILARITY_THRESHOLD,
    SIMILARITY_WEIGHTS,
)

# ==========================================================
# LOAD
# ==========================================================


def load_session_packs() -> list[dict]:
    packs: list[dict] = []
    for file_path in sorted(SESSION_PACK_DIR.glob("*.json")):
        with open(file_path, encoding="utf-8") as f:
            packs.append(json.load(f))
    return packs


# ==========================================================
# SIGNAL EXTRACTION
# ==========================================================


def _signals_for_pack(pack: dict) -> dict[str, set[str]]:
    """
    Extract the set of signal values used for similarity comparison.

    Kept separate from `session_similarity` so we can (a) precompute
    once per pack and (b) use it for the cheap blocking step.

    All values are coerced to non-empty strings so a stray NaN from
    a pandas CSV round-trip cannot poison the similarity math.
    """

    def _clean(values) -> set[str]:
        out: set[str] = set()
        for value in values or []:
            if isinstance(value, str) and value:
                out.add(value)
        return out

    return {
        "themes": _clean(pack.get("themes")),
        "artifacts": _clean(pack.get("artifacts")),
        "functions": _clean(pack.get("top_functions")),
        "classes": _clean(pack.get("top_classes")),
    }


# ==========================================================
# SIMILARITY
# ==========================================================


def jaccard(left: set, right: set) -> float:
    if not left and not right:
        return 0.0  # unlike the workstream case, "both empty" is NOT a match
    union = left | right
    if not union:
        return 0.0
    return len(left & right) / len(union)


def session_similarity(
    left_signals: dict[str, set[str]],
    right_signals: dict[str, set[str]],
) -> float:
    score = 0.0
    for key, weight in SIMILARITY_WEIGHTS.items():
        score += weight * jaccard(left_signals[key], right_signals[key])
    return round(score, 4)


# ==========================================================
# LINK GENERATION
# ==========================================================


def _share_any_signal(left: dict[str, set[str]], right: dict[str, set[str]]) -> bool:
    for key in BLOCK_ON_SIGNAL_KEYS:
        if left[key] & right[key]:
            return True
    return False


def build_links(session_packs: list[dict]) -> list[dict]:
    signals = [_signals_for_pack(pack) for pack in session_packs]
    links: list[dict] = []

    for (left_idx, left_pack), (right_idx, right_pack) in combinations(
        enumerate(session_packs), 2
    ):
        left_sig = signals[left_idx]
        right_sig = signals[right_idx]

        # Cheap block: if they share no signal at all, skip Jaccard math.
        if not _share_any_signal(left_sig, right_sig):
            continue

        similarity = session_similarity(left_sig, right_sig)
        if similarity < SIMILARITY_THRESHOLD:
            continue

        links.append(
            {
                "session_a": left_pack["session_id"],
                "session_b": right_pack["session_id"],
                "similarity": similarity,
            }
        )

    return links


# ==========================================================
# GRAPH CONSTRUCTION
# ==========================================================


def build_graph(session_packs: list[dict], links: list[dict]) -> dict[str, set[str]]:
    """
    Build an adjacency graph.

    Every session becomes a node so isolated sessions still
    materialise as single-session projects downstream.
    """

    graph: dict[str, set[str]] = defaultdict(set)

    for pack in session_packs:
        graph[pack["session_id"]]

    for link in links:
        left = link["session_a"]
        right = link["session_b"]
        graph[left].add(right)
        graph[right].add(left)

    return graph


def connected_components(graph: dict[str, set[str]]) -> list[list[str]]:
    visited: set[str] = set()
    components: list[list[str]] = []

    for node in graph:
        if node in visited:
            continue

        stack = [node]
        component: list[str] = []

        while stack:
            current = stack.pop()
            if current in visited:
                continue
            visited.add(current)
            component.append(current)
            stack.extend(graph[current])

        components.append(sorted(component))

    return components


# ==========================================================
# PROJECT CREATION
# ==========================================================


def _pick_project_name(component: list[str], pack_lookup: dict[str, dict]) -> str:
    """
    Pick a stable, human-meaningful project name.

    Priority:
      1. Most common non-"general" theme across the component's sessions.
      2. Most common artifact basename across the component's sessions.
      3. Session title of the component's most-request-heavy session.
      4. `project_<first_session_id>` as a stable fallback.
    """

    theme_counter: Counter = Counter()
    artifact_counter: Counter = Counter()
    heaviest_session: tuple[int, str, str | None] = (-1, "", None)

    for session_id in component:
        pack = pack_lookup[session_id]

        for theme in pack.get("themes") or []:
            if theme and theme != "general":
                theme_counter[theme] += 1

        for artifact in pack.get("artifacts") or []:
            if artifact:
                artifact_counter[artifact] += 1

        metadata = pack.get("metadata") or {}
        request_count = int(metadata.get("request_count") or 0)
        if request_count > heaviest_session[0]:
            heaviest_session = (
                request_count,
                session_id,
                metadata.get("title"),
            )

    if theme_counter:
        # `most_common(1)` breaks ties by insertion order which is
        # dependent on iteration order of `themes`. Stabilise by
        # sorting by (-count, name) so runs are reproducible.
        return sorted(theme_counter.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]

    if artifact_counter:
        return sorted(artifact_counter.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]

    title = heaviest_session[2]
    if title:
        return title

    return f"project_{component[0]}"


def build_project_objects(
    session_packs: list[dict], components: list[list[str]]
) -> list[dict]:
    pack_lookup = {pack["session_id"]: pack for pack in session_packs}

    projects: list[dict] = []

    for idx, component in enumerate(components, start=1):
        themes: set[str] = set()
        artifacts: set[str] = set()

        for session_id in component:
            pack = pack_lookup[session_id]
            for theme in pack.get("themes") or []:
                if isinstance(theme, str) and theme:
                    themes.add(theme)
            for artifact in pack.get("artifacts") or []:
                if isinstance(artifact, str) and artifact:
                    artifacts.add(artifact)

        project_name = _pick_project_name(component, pack_lookup)

        projects.append(
            {
                "project_id": f"P{idx:03d}",
                "project_name": project_name,
                "session_count": len(component),
                "sessions": component,
                "themes": sorted(themes),
                "artifacts": sorted(artifacts),
            }
        )

    return projects


# ==========================================================
# SAVE
# ==========================================================


def save_json(path: Path, data) -> None:
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False, allow_nan=False)


# ==========================================================
# MAIN
# ==========================================================


def main() -> int:
    session_packs = load_session_packs()

    if not session_packs:
        print(f"No session packs found in {SESSION_PACK_DIR}")
        save_json(SESSION_LINKS_FILE, [])
        save_json(PROJECTS_FILE, [])
        save_json(
            LINKER_SUMMARY_FILE,
            {
                "session_pack_count": 0,
                "link_count": 0,
                "project_count": 0,
                "similarity_threshold": SIMILARITY_THRESHOLD,
            },
        )
        return 0

    links = build_links(session_packs)
    graph = build_graph(session_packs, links)
    projects = build_project_objects(session_packs, connected_components(graph))

    summary = {
        "session_pack_count": len(session_packs),
        "link_count": len(links),
        "project_count": len(projects),
        "similarity_threshold": SIMILARITY_THRESHOLD,
        "similarity_weights": SIMILARITY_WEIGHTS,
    }

    save_json(SESSION_LINKS_FILE, links)
    save_json(PROJECTS_FILE, projects)
    save_json(LINKER_SUMMARY_FILE, summary)

    print()
    print("=" * 60)
    print("PROJECT LINKING COMPLETE")
    print("=" * 60)
    print(f"Session Packs: {len(session_packs):,}")
    print(f"Links: {len(links):,}")
    print(f"Projects: {len(projects):,}")
    print()
    print(f"Projects: {PROJECTS_FILE}")
    print(f"Links: {SESSION_LINKS_FILE}")
    print(f"Summary: {LINKER_SUMMARY_FILE}")
    print()

    return 0


if __name__ == "__main__":
    sys.exit(main())
