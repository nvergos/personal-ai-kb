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
import math
import re
import sys
from collections import Counter, defaultdict
from itertools import combinations
from pathlib import Path

from config import (
    ANALYSIS_SCOPE_FILE,
    LINKER_SUMMARY_FILE,
    MAX_SIGNAL_SESSION_SHARE,
    PROJECTS_FILE,
    REPORT_DIR,
    SESSION_LINKS_FILE,
    SESSION_PACK_DIR,
    SIMILARITY_THRESHOLD,
    SIMILARITY_WEIGHTS,
    TOPIC_GROUPS_FILE,
)

# ==========================================================
# LOAD
# ==========================================================


def load_session_packs() -> list[dict]:
    selected_ids = None
    if ANALYSIS_SCOPE_FILE.exists():
        try:
            selected_ids = set(
                json.loads(ANALYSIS_SCOPE_FILE.read_text(encoding="utf-8")).get(
                    "session_ids", []
                )
            )
        except (OSError, json.JSONDecodeError):
            selected_ids = None

    packs: list[dict] = []
    for file_path in sorted(SESSION_PACK_DIR.glob("*.json")):
        if selected_ids is not None and file_path.stem not in selected_ids:
            continue
        with open(file_path, encoding="utf-8") as f:
            packs.append(json.load(f))
    return packs


# ==========================================================
# SIGNAL EXTRACTION
# ==========================================================


def _signals_for_pack(pack: dict) -> dict[str, set[str]]:
    """
    Extract the set of signal values used for similarity comparison.

    Kept separate from `session_similarity` so it can be precomputed once
    per pack. Themes are deliberately excluded: they come from a small fixed
    taxonomy and long sessions hit most of it, so sharing a theme says
    almost nothing about two sessions belonging to the same project.

    All values are coerced to non-empty strings so a stray NaN from
    a pandas CSV round-trip cannot poison the similarity math.
    """

    def _clean(values) -> set[str]:
        out: set[str] = set()
        for value in values or []:
            if isinstance(value, str) and value:
                out.add(value)
        return out

    repository = (pack.get("metadata") or {}).get("repository")
    repositories = (
        {_repository_name(_normalize_repository(repository)).lower()}
        if isinstance(repository, str) and repository.strip()
        else set()
    )

    return {
        "artifacts": _clean(pack.get("artifacts")),
        "functions": _clean(pack.get("top_functions")),
        "classes": _clean(pack.get("top_classes")),
        "repository": repositories,
    }


# ==========================================================
# SIMILARITY
# ==========================================================


def distinctive_signal_weights(
    signals: list[dict[str, set[str]]],
) -> dict[tuple[str, str], float]:
    """
    IDF weight for every signal value that can distinguish projects.

    Values seen in only one session cannot link anything; values seen in
    more than MAX_SIGNAL_SESSION_SHARE of sessions (`README.md`, `get`,
    `Path`, ...) link unrelated work, so both are dropped.
    """
    total = len(signals)
    counts = Counter(
        (key, value)
        for signal in signals
        for key in SIMILARITY_WEIGHTS
        for value in signal[key]
    )
    max_count = max(2, int(total * MAX_SIGNAL_SESSION_SHARE))
    return {
        signal: math.log(1 + total / count)
        for signal, count in counts.items()
        if 2 <= count <= max_count
    }


def session_similarity(
    left_signals: dict[str, set[str]],
    right_signals: dict[str, set[str]],
    weights: dict[tuple[str, str], float],
) -> float:
    """Weighted sum of IDF-weighted Jaccard scores over distinctive values."""
    score = 0.0
    for key, key_weight in SIMILARITY_WEIGHTS.items():
        left = {v for v in left_signals[key] if (key, v) in weights}
        right = {v for v in right_signals[key] if (key, v) in weights}
        if not left or not right:
            continue
        union = sum(weights[(key, v)] for v in left | right)
        shared = sum(weights[(key, v)] for v in left & right)
        score += key_weight * shared / union
    return round(score, 4)


# ==========================================================
# LINK GENERATION
# ==========================================================


def build_links(session_packs: list[dict]) -> list[dict]:
    signals = [_signals_for_pack(pack) for pack in session_packs]
    weights = distinctive_signal_weights(signals)

    # Only pairs sharing at least one distinctive value can score above 0.
    holders: dict[tuple[str, str], list[int]] = defaultdict(list)
    for idx, signal in enumerate(signals):
        for key in SIMILARITY_WEIGHTS:
            for value in signal[key]:
                if (key, value) in weights:
                    holders[(key, value)].append(idx)

    candidate_pairs: set[tuple[int, int]] = set()
    for members in holders.values():
        candidate_pairs.update(combinations(members, 2))

    links: list[dict] = []
    for left_idx, right_idx in sorted(candidate_pairs):
        similarity = session_similarity(signals[left_idx], signals[right_idx], weights)
        if similarity < SIMILARITY_THRESHOLD:
            continue

        links.append(
            {
                "session_a": session_packs[left_idx]["session_id"],
                "session_b": session_packs[right_idx]["session_id"],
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


GENERIC_TITLES = {"", "chat", "conversation", "untitled", "untitled session"}
TITLE_NOISE_PREFIXES = (
    "can you ",
    "could you ",
    "help me ",
    "where did ",
    "they would ",
    "after discussing ",
    "we still have ",
    "please ",
)


def _clean_title(title: str) -> str:
    """Collapse markdown and whitespace before deciding whether a title is usable."""
    cleaned = re.sub(r"!?(?:\[([^\]]+)\])\([^)]*\)", r"\1", title)
    cleaned = re.sub(r"https?://\S+", "", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" -:|")
    return cleaned


def _is_generic_title(title: str) -> bool:
    normalized = title.strip().lower()
    return normalized in GENERIC_TITLES or normalized.startswith("session ")


def _is_noisy_title(title: str) -> bool:
    normalized = title.strip().lower()
    return (
        len(title) > 100
        or "github.com" in normalized
        or "pull request" in normalized
        or "jira ticket" in normalized
        or normalized.startswith(TITLE_NOISE_PREFIXES)
    )


def _display_topic(topic: str) -> str:
    words = topic.replace("_", " ").split()
    acronym_words = {
        "ai": "AI",
        "api": "API",
        "aws": "AWS",
        "ci": "CI",
        "db": "DB",
        "ml": "ML",
        "sql": "SQL",
    }
    return " ".join(acronym_words.get(word.lower(), word.title()) for word in words)


def _normalize_repository(repository: str) -> str:
    return repository.strip().rstrip("/").removesuffix(".git")


def _repository_name(repository: str) -> str:
    return repository.rstrip("/").removesuffix(".git").rsplit("/", 1)[-1]


def _is_descriptive_artifact(artifact: str) -> bool:
    normalized = artifact.strip().lower()
    stem = Path(normalized).name
    if not stem or stem.startswith(".") or "..." in stem:
        return False
    if re.fullmatch(r"\d{1,3}\.[a-z0-9]+", stem):
        return False
    if re.match(r"^\d{6,8}[_-]", stem) or re.match(r"^\d{2}_\d{2}_\d{2}", stem):
        return False
    if re.fullmatch(r"[0-9a-f]{8,}([_-][0-9a-f-]+)?\.[a-z0-9]+", stem):
        return False
    return stem not in {
        "readme.md",
        "requirements.txt",
        "config.py",
        "config.yaml",
        "__init__.py",
    }


KNOWLEDGE_TYPE_LABELS = {
    "ROOT_CAUSE": "Root cause",
    "BUG_FIX": "Bug fix",
    "DESIGN": "Design decision",
    "IMPLEMENTATION": "Implementation",
    "DEPLOYMENT": "Deployment",
    "PERFORMANCE": "Performance",
    "REFACTORING": "Refactoring",
    "TESTING": "Testing",
    "VALIDATION": "Validation",
}


def _knowledge_types(decision_types: list[str]) -> list[str]:
    labels = [
        KNOWLEDGE_TYPE_LABELS.get(
            decision_type, decision_type.replace("_", " ").title()
        )
        for decision_type in decision_types
        if decision_type
    ]
    return list(dict.fromkeys(labels))


def _knowledge_slice(
    session_id: str,
    pack: dict,
    evidence: dict,
    artifacts: list[str],
) -> dict:
    metadata = pack.get("metadata") or {}
    decision_types = evidence.get("decision_types") or []
    excerpts = [
        excerpt.strip()
        for excerpt in evidence.get("representative_excerpts") or []
        if isinstance(excerpt, str) and excerpt.strip()
    ]
    return {
        "session_id": session_id,
        "session_title": metadata.get("title") or session_id,
        "turn_range": evidence.get("turn_range"),
        "evidence_count": int(evidence.get("evidence_count") or 0),
        "importance": int(evidence.get("importance") or 0),
        "knowledge_types": _knowledge_types(decision_types),
        "decision_types": decision_types,
        "statements": excerpts[:3],
        "key_artifacts": artifacts[:8],
    }


def _generated_project_name(
    theme_counter: Counter, artifact_counter: Counter, fallback_title: str | None
) -> str:
    topics = [
        name
        for name, _ in sorted(theme_counter.items(), key=lambda kv: (-kv[1], kv[0]))[:2]
    ]
    topic_name = " & ".join(_display_topic(topic) for topic in topics)
    artifact = next(
        (
            name
            for name, _ in sorted(
                artifact_counter.items(), key=lambda kv: (-kv[1], kv[0])
            )
            if _is_descriptive_artifact(name)
        ),
        None,
    )

    if topic_name and artifact:
        return f"{topic_name}: {artifact}"
    if topic_name:
        return topic_name
    if artifact:
        return artifact
    return fallback_title or "Untitled project"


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

        for evidence in pack.get("evidence_packs") or []:
            topic = evidence.get("topic")
            if topic and topic != "general":
                theme_counter[topic] += 1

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

    title = _clean_title(heaviest_session[2] or "")
    if title and not _is_generic_title(title) and not _is_noisy_title(title):
        return title

    generated = _generated_project_name(theme_counter, artifact_counter, title)
    return generated if generated else f"project_{component[0]}"


def _project_summary(component: list[str], pack_lookup: dict[str, dict]) -> dict:
    topic_counter: Counter = Counter()
    topic_sessions: dict[str, set[str]] = defaultdict(set)
    topic_artifacts: dict[str, Counter] = defaultdict(Counter)
    topic_slices: dict[str, list[dict]] = defaultdict(list)
    excerpts: list[str] = []
    dates: list[str] = []
    request_count = 0
    decision_count = 0
    artifact_counter: Counter = Counter()
    repository_refs: dict[str, dict] = {}

    for session_id in component:
        pack = pack_lookup[session_id]
        metadata = pack.get("metadata") or {}
        request_count += int(metadata.get("request_count") or 0)
        repository = metadata.get("repository")
        if isinstance(repository, str) and repository.strip():
            normalized_repository = _normalize_repository(repository)
            # `owner/repo` and its full URL are the same repository.
            identity = "/".join(normalized_repository.split("/")[-2:]).lower()
            ref = repository_refs.setdefault(
                identity,
                {
                    "url": normalized_repository,
                    "name": _repository_name(normalized_repository),
                    "branches": set(),
                    "session_count": 0,
                },
            )
            if "://" in normalized_repository and "://" not in ref["url"]:
                ref["url"] = normalized_repository
            ref["session_count"] += 1
            branch = metadata.get("branch")
            if isinstance(branch, str) and branch.strip():
                ref["branches"].add(branch)
        for date_key in ("creation_date", "last_message_date"):
            date = metadata.get(date_key)
            if date:
                dates.append(str(date))

        for evidence in pack.get("evidence_packs") or []:
            topic = evidence.get("topic")
            if topic and topic != "general":
                topic_counter[topic] += int(evidence.get("evidence_count") or 0)
                topic_sessions[topic].add(session_id)
                descriptive_artifacts = [
                    artifact
                    for artifact in pack.get("artifacts") or []
                    if isinstance(artifact, str) and _is_descriptive_artifact(artifact)
                ]
                topic_slices[topic].append(
                    _knowledge_slice(session_id, pack, evidence, descriptive_artifacts)
                )
                for artifact in pack.get("artifacts") or []:
                    if isinstance(artifact, str) and _is_descriptive_artifact(artifact):
                        topic_artifacts[topic][artifact] += 1
            decision_count += int(evidence.get("evidence_count") or 0)
            for excerpt in evidence.get("representative_excerpts") or []:
                if excerpt and excerpt not in excerpts:
                    excerpts.append(excerpt)
                if len(excerpts) >= 3:
                    break
        for artifact in pack.get("artifacts") or []:
            if isinstance(artifact, str) and _is_descriptive_artifact(artifact):
                artifact_counter[artifact] += 1

    top_topics = [
        topic
        for topic, _ in sorted(topic_counter.items(), key=lambda kv: (-kv[1], kv[0]))[
            :3
        ]
    ]
    theme_details = [
        {
            "topic": topic,
            "name": _display_topic(topic),
            "evidence_count": topic_counter[topic],
            "session_count": len(topic_sessions[topic]),
            "key_artifacts": [
                artifact
                for artifact, _ in sorted(
                    topic_artifacts[topic].items(), key=lambda kv: (-kv[1], kv[0])
                )[:5]
            ],
            "knowledge_slices": topic_slices[topic],
        }
        for topic in sorted(
            topic_counter, key=lambda name: (-topic_counter[name], name)
        )
    ]
    topic_text = ", ".join(_display_topic(topic) for topic in top_topics)
    summary = (
        f"A knowledge cluster covering {topic_text or 'mixed technical work'} "
        f"across {len(component)} session{'s' if len(component) != 1 else ''}, "
        f"with {decision_count:,} extracted evidence items."
    )
    key_artifacts = [
        artifact
        for artifact, _ in sorted(
            artifact_counter.items(), key=lambda kv: (-kv[1], kv[0])
        )[:3]
    ]
    description = summary
    if key_artifacts:
        description += f" Key artifacts include {', '.join(key_artifacts)}."
    if excerpts:
        description += f" Evidence example: {excerpts[0][:240]}"

    return {
        "summary": summary,
        "description": description,
        "repositories": [
            {
                **ref,
                "branches": sorted(ref["branches"]),
            }
            for ref in repository_refs.values()
        ],
        "top_topics": top_topics,
        "theme_details": theme_details,
        "decision_count": decision_count,
        "request_count": request_count,
        "date_range": {
            "first": min(dates) if dates else None,
            "last": max(dates) if dates else None,
        },
        "representative_excerpts": excerpts,
        "confidence": round(
            min(1.0, 0.45 + (len(component) / 20) + (decision_count / 500)), 2
        ),
    }


def build_topic_groups(session_packs: list[dict]) -> list[dict]:
    """Build overlapping topic memberships; a session may occur in many groups."""
    groups: dict[str, dict] = defaultdict(
        lambda: {"sessions": {}, "evidence_count": 0, "excerpts": []}
    )

    for pack in session_packs:
        session_id = pack["session_id"]
        metadata = pack.get("metadata") or {}
        for evidence in pack.get("evidence_packs") or []:
            topic = evidence.get("topic")
            if not topic or topic == "general":
                continue
            group = groups[topic]
            group["sessions"][session_id] = {
                "session_id": session_id,
                "title": metadata.get("title") or session_id,
                "turn_range": evidence.get("turn_range"),
                "evidence_count": int(evidence.get("evidence_count") or 0),
            }
            group["evidence_count"] += int(evidence.get("evidence_count") or 0)
            for excerpt in evidence.get("representative_excerpts") or []:
                if excerpt and excerpt not in group["excerpts"]:
                    group["excerpts"].append(excerpt)
                if len(group["excerpts"]) >= 3:
                    break

    return [
        {
            "topic_id": topic,
            "topic_name": _display_topic(topic),
            "summary": (
                f"Sessions with extracted evidence about {_display_topic(topic)}. "
                f"A session may appear in multiple topic groups."
            ),
            "session_count": len(group["sessions"]),
            "sessions": list(group["sessions"].values()),
            "evidence_count": group["evidence_count"],
            "representative_excerpts": group["excerpts"],
        }
        for topic, group in sorted(groups.items())
    ]


def build_project_objects(
    session_packs: list[dict],
    components: list[list[str]],
    links: list[dict] | None = None,
) -> list[dict]:
    pack_lookup = {pack["session_id"]: pack for pack in session_packs}

    projects: list[dict] = []
    links = links or []

    def source_outputs(session_id: str) -> list[dict]:
        candidates = [
            ("session_pack", Path("outputs/session_packs") / f"{session_id}.json"),
            ("normalized_session", Path("normalized/copilot") / f"{session_id}.json"),
        ]
        for path in sorted(REPORT_DIR.glob(f"{session_id}_*")):
            candidates.append(("report", path.relative_to(pack_root)))
        return [
            {
                "kind": kind,
                "path": path.as_posix(),
                "url": path.as_posix(),
            }
            for kind, path in candidates
            if (pack_root / path).exists()
        ]

    pack_root = Path(__file__).resolve().parent.parent

    for idx, component in enumerate(components, start=1):
        themes: set[str] = set()
        artifacts: set[str] = set()
        artifact_refs: dict[str, dict] = {}

        for session_id in component:
            pack = pack_lookup[session_id]
            for theme in pack.get("themes") or []:
                if isinstance(theme, str) and theme:
                    themes.add(theme)
            for artifact in pack.get("artifacts") or []:
                if isinstance(artifact, str) and artifact:
                    artifacts.add(artifact)
            for ref in pack.get("artifact_refs") or []:
                name = ref.get("name")
                if not name:
                    continue
                existing = artifact_refs.get(name)
                if existing is None or (
                    existing.get("link_type") in {"unresolved", "stale_local_path"}
                    and ref.get("link_type") in {"local_file", "workspace_file"}
                ):
                    artifact_refs[name] = ref

        project_name = _pick_project_name(component, pack_lookup)
        metadata = _project_summary(component, pack_lookup)
        component_ids = set(component)
        component_links = [
            link
            for link in links
            if link["session_a"] in component_ids and link["session_b"] in component_ids
        ]
        similarities = [float(link["similarity"]) for link in component_links]
        quality = {
            "cluster_type": "singleton" if len(component) == 1 else "connected_cluster",
            "link_count": len(component_links),
            "similarity_min": min(similarities) if similarities else None,
            "similarity_avg": round(sum(similarities) / len(similarities), 4)
            if similarities
            else None,
            "similarity_max": max(similarities) if similarities else None,
            "review_note": (
                "No other analyzed session met the similarity threshold."
                if len(component) == 1
                else "Connected by deterministic signal overlap; inspect source evidence before treating this as a confirmed project."
            ),
        }

        projects.append(
            {
                "project_id": f"P{idx:03d}",
                "project_name": project_name,
                "session_count": len(component),
                "sessions": component,
                "themes": sorted(themes),
                "artifacts": sorted(artifacts),
                "artifact_refs": [
                    artifact_refs[name] for name in sorted(artifact_refs)
                ],
                "quality": quality,
                "source_outputs": [
                    output
                    for session_id in component
                    for output in source_outputs(session_id)
                ],
                **metadata,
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
        save_json(TOPIC_GROUPS_FILE, [])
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
    projects = build_project_objects(session_packs, connected_components(graph), links)
    topic_groups = build_topic_groups(session_packs)

    summary = {
        "session_pack_count": len(session_packs),
        "link_count": len(links),
        "project_count": len(projects),
        "topic_group_count": len(topic_groups),
        "similarity_threshold": SIMILARITY_THRESHOLD,
        "similarity_weights": SIMILARITY_WEIGHTS,
        "max_signal_session_share": MAX_SIGNAL_SESSION_SHARE,
    }

    save_json(SESSION_LINKS_FILE, links)
    save_json(PROJECTS_FILE, projects)
    save_json(TOPIC_GROUPS_FILE, topic_groups)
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
