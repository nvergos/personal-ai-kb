
# Extractors

## Purpose

Convert normalized Copilot sessions into deterministic, evidence-preserving
knowledge packs. This stage does not call an LLM and does not attempt to write
a definitive project narrative.

## Pipeline

```text
extract_entities
    ↓
detect_workstreams
    ↓
detect_entity_shifts
    ↓
extract_decisions
    ↓
cluster_decisions
    ↓
extract_project_facts
    ↓
build_session_pack
```

## Inputs and outputs

Input:

```text
normalized/copilot/<session_id>.json
```

Per-session intermediate outputs are written under `reports/`:

- Entity inventories
- Workstream and turn-window analysis
- Entity-shift analysis
- Decisions and decision clusters
- Project-facts/evidence packs

The final contract is:

```text
outputs/session_packs/<session_id>.json
```

Session packs include themes, artifacts, workstreams, decision clusters,
evidence excerpts, knowledge-slice inputs, provenance-aware artifact
references, and warnings for incomplete upstream artifacts.

## Running

The recommended entrypoint runs all extractor stages for the selected scope:

```bash
python run_pipeline.py
```

For a single session during debugging:

```bash
cd extractors
python extract_entities.py <session_id>
```

The batch orchestrator continues across sessions and records failures in
`outputs/extraction_summary.json`.

## Interpretation

Entities and decisions are heuristic reductions tuned primarily for
English-language software-engineering conversations. Evidence excerpts retain
the source material so downstream users can inspect the basis for a cluster or
knowledge slice.
