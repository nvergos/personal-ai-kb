
# Linkers

## Purpose

The linker layer combines individual session packs into larger project-level structures.

The extraction layer answers:

> What happened in this session?

The linker layer answers:

> Which sessions belong to the same project?

---

## Pipeline Position

```text
Discovery
    ↓
Catalog
    ↓
Normalize
    ↓
Extractors
    ↓
Session Packs
    ↓
Linkers
    ↓
Project Graph
    ↓
Knowledge Base
```

---

## Inputs

```text
outputs/session_packs/*.json
```

Each session pack represents a single normalized and extracted conversation.

---

## Outputs

```text
outputs/project_graph/
    session_links.json
    projects.json
    linker_summary.json
```

---

## Linking Strategy

Sessions are linked using a weighted Jaccard similarity over four signal
sets extracted from each session pack:

| Signal    | Weight |
|-----------|--------|
| themes    | 0.35   |
| artifacts | 0.30   |
| functions | 0.20   |
| classes   | 0.15   |

Before computing similarity, an O(1) blocking check requires that two
sessions share at least one signal value across any of the four sets -
this avoids an O(N²) similarity computation over completely unrelated
sessions. Pairs scoring at or above `SIMILARITY_THRESHOLD` (see
`linkers/config.py`) become an edge in the session graph.

---

## Project Construction

Every session is seeded as a node in the graph, so isolated sessions
still become their own single-session "project" rather than being
dropped. Sessions connected by at least one edge above threshold form a
connected component, and each component becomes a project.

Example:

```text
Project A
    Session 1
    Session 2
    Session 3

Project B
    Session 4
    Session 5
```

Project names are chosen by priority: the most common non-generic theme
across the component, then the most common artifact, then the title of
the highest-activity session, then a `project_<id>` fallback.

---

## Future Enhancements

Possible future enhancements include:

- embeddings / semantic similarity instead of (or alongside) Jaccard
- temporal weighting (recent sessions link more strongly)
- project evolution tracking across time
- knowledge graph generation for downstream retrieval
