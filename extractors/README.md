
Extractors

Purpose:
Convert normalized sessions into structured project knowledge.

Pipeline:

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

Output:

outputs/session_packs/*.json
