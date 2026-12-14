
# Linkers

## Purpose

The linker layer combines individual session packs into deterministic candidate
project clusters and overlapping topic views.

The extraction layer answers:

> What happened in this session?

The linker layer answers:

> Which analyzed sessions share enough evidence signals to review together?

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
Candidate Clusters and Topic Groups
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
    topic_groups.json
    linker_summary.json
```

---

## Linking Strategy

Sessions are linked by a weighted, IDF-weighted Jaccard similarity over
four signal sets extracted from each session pack:

| Signal     | Weight |
|------------|--------|
| artifacts  | 0.50   |
| functions  | 0.20   |
| classes    | 0.15   |
| repository | 0.15   |

Only *distinctive* values count: a value must appear in at least two
sessions and in no more than `MAX_SIGNAL_SESSION_SHARE` (15%) of them.
Ubiquitous names such as `README.md`, `__init__.py`, `get`, or `Path`
would otherwise chain unrelated work into one giant cluster. Rarer shared
values weigh more (IDF). Themes are intentionally not a linking signal:
they come from a small fixed taxonomy and long sessions touch most of it,
so they remain descriptive metadata on projects and topic groups only.

Candidate pairs come from an inverted index of distinctive values, so
sessions that share none are never compared. Pairs scoring at or above
`SIMILARITY_THRESHOLD` (see `linkers/config.py`) become an edge in the
session graph.

---

## Project Construction

Every selected session is seeded as a node in the graph, so isolated sessions
still become their own single-session candidate cluster rather than being
dropped. Sessions connected by at least one edge above threshold form a
connected component, and each component becomes a candidate project cluster.

Example:

```text
Candidate Cluster A
    Session 1
    Session 2
    Session 3

Candidate Cluster B
    Session 4
    Session 5
```

Project-cluster names and summaries are deterministic. The linker prefers the title
of the highest-activity session when it is meaningful, then combines the
strongest extracted topics or artifacts. Each project also includes a short
summary, date range, request count, evidence count, and confidence score.

`topic_groups.json` is a complementary overlapping view. It groups sessions
by extracted evidence topic and keeps the evidence turn range. A single
session may therefore appear in several topic groups, even though the
connected-component projects above remain disjoint.

This distinction matters: connected components are navigation aids, not proof
that the sessions represent one business project. The generated `quality`
object exposes the cluster type, link count, similarity range, and a review
note so consumers can judge the grouping.

Projects also include `artifact_refs`. Provenance states are explicit:

- `local_file`: exact recorded path exists now and is linkable
- `stale_local_path`: exact recorded path was present in the chat data but is
    missing now
- `unresolved`: only a filename mention was available, with no exact path

The linker preserves these states from the session pack and never invents a
path or repository URL. The presence check occurs during session-pack
generation, before project aggregation.

Projects also include `repositories`: normalized repository URLs, readable
repository names, the number of contributing sessions, and observed branches.
One project may reference several repositories. Repository metadata is
available when the source session store recorded it; legacy chat files may
have no repository field, in which case the project reports no repository
context rather than guessing from filenames.

Each theme also contains `knowledge_slices`. A slice is the next level below
the theme: it identifies the source session and turn range, evidence count,
importance, deterministic knowledge types such as `Root cause`, `Deployment`,
`Implementation`, or `Validation`, representative extracted statements, and
key artifacts. These are evidence-backed reductions of the conversation, not
new prose claims or LLM-generated explanations.

Each project object also includes `quality` and `source_outputs`. `quality`
records whether the object is a singleton or connected cluster, link count,
minimum/average/maximum similarity, and a review note. These metrics make the
deterministic grouping boundary visible instead of implying that every
connected component is a confirmed business project. `source_outputs` links
back to the session pack, normalized session, and generated reports that
support the cluster.

---

## Future Enhancements

Possible future enhancements include:

- embeddings / semantic similarity instead of (or alongside) Jaccard
- temporal weighting (recent sessions link more strongly)
- project evolution tracking across time
- knowledge graph generation for downstream retrieval
