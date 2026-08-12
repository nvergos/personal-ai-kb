# search/

Full-text search over the knowledge base, backed by SQLite FTS5.

Indexes three kinds of content:

| kind       | source                                    | what's indexed                          |
|------------|--------------------------------------------|------------------------------------------|
| `turn`     | `normalized/copilot/*.json`               | raw user/assistant message text per turn |
| `evidence` | `outputs/session_packs/*.json`            | curated decision-evidence excerpts       |
| `project`  | `outputs/project_graph/projects.json`     | cluster name, themes, repositories, artifacts |

## Building the index

```bash
cd search
python build_search_index.py
```

Writes `outputs/kb_search_index.db`. Safe to re-run any time — it's
dropped and rebuilt from scratch each time (the KB is small enough
that this is fast, and it avoids incremental-index bugs). `run_pipeline.py`
runs this automatically as the last stage.

## Searching

```bash
cd search
python search_kb.py "cache invalidation"
python search_kb.py "API design" --kind evidence
python search_kb.py "azure functions" --any --limit 20
```

- By default the query is matched as a single phrase.
- `--any` matches any individual word instead (broader recall).
- `--kind {turn,evidence,project}` restricts results to one content type.
- `--rebuild` rebuilds the index before searching (use after re-running
  the pipeline if you didn't go through `run_pipeline.py`).

If the index doesn't exist yet, `search_kb.py` builds it automatically
before the first query.

The index follows `normalized/analysis_scope.json` when that file exists, so
turn and evidence search matches the latest default or `--include-high-value`
run. The index is local and ignored by Git because it contains conversation
content.
