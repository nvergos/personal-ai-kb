# Web UI

A single self-contained static page (`index.html`) for browsing the
knowledge base produced by the pipeline: projects, their sessions, and
each session's extracted pack (themes, decision clusters, evidence
excerpts).

No build step, no framework, no dependencies — just vanilla HTML/CSS/JS
that fetches the pipeline's own JSON outputs at runtime:

- `outputs/project_graph/projects.json`
- `outputs/session_packs/<session_id>.json`

## Running it

Browsers block `fetch()` against `file://` URLs, so you need to serve
the repo root over plain HTTP. From the repo root:

```bash
python -m http.server 8000 --bind 127.0.0.1
```

Then open <http://localhost:8000/webui/> in your browser.

Nothing is uploaded anywhere — this is a local static file server serving
files already on your disk. Keep the explicit `--bind 127.0.0.1`: without it,
Python may expose your generated chat data to other machines on your network.

## Synthetic demo

To preview the UI without running the pipeline or exposing any real chat data,
open:

<http://localhost:8000/webui/?demo=1>

Demo mode reads only the fictional, hand-authored files in `demo-data/`. It
does not fall back to `outputs/`, and the UI displays a prominent synthetic-data
banner. These fixtures and screenshots made from them are safe to publish.

## Requirements

Run the pipeline at least once first (see the top-level README or
`python run_pipeline.py`) so `outputs/project_graph/projects.json` and
`outputs/session_packs/*.json` exist.
