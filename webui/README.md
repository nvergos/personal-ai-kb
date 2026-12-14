# Web UI

A single self-contained static page (`index.html`) for browsing the
knowledge base produced by the pipeline: the complete catalog, candidate
project clusters, repositories, overlapping topic views, knowledge slices,
artifact provenance, source outputs, and session packs.

No build step, no framework, no dependencies — just vanilla HTML/CSS/JS
that fetches the pipeline's own JSON outputs at runtime:

- `outputs/project_graph/projects.json`
- `outputs/project_graph/topic_groups.json`
- `catalog/outputs/catalog_overview.json`
- `outputs/session_packs/<session_id>.json`
- `normalized/analysis_scope.json`

## Running it

The quickest path is to refresh and serve in one step from the repo root:

```bash
python run_pipeline.py --include-high-value --serve
```

This always binds to `127.0.0.1`. Alternatively, serve an existing build:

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

The real-data view opens on an executive overview showing all cataloged
sessions, the analyzed subset, pending high-value sessions, linked projects,
and overlapping topic groups. `All catalog sessions` shows the complete
inventory. `Topic Views` shows how one analyzed session can contribute to
multiple topics with evidence turn ranges.

The overview's analyzed count comes from the latest normalization summary,
not just the catalog classification. A default run shows 25 analyzed project
sessions; a run with `python run_pipeline.py --include-high-value` shows the
expanded 35-session scope.

The UI uses the latest generated scope and outputs. If you change analysis
mode, rerun the pipeline so the catalog, normalized sessions, packs, linker,
and search index are regenerated consistently.

Projects are presented as **Candidate Project Clusters**, not confirmed
business projects. Each project exposes cluster-quality metrics such as link
count and similarity range, plus a review note. The `Pipeline source outputs`
section links to the generated session packs, normalized sessions, and reports
behind the UI summary, so the browser is a navigation layer over the richer
pipeline rather than a replacement for it.

The synthetic mode is intentionally separate from real mode. It reads only
`webui/demo-data/`, displays a synthetic banner, and never falls back to
ignored local outputs. The committed demo files use fictional names and
`example.invalid` URLs only.

## Artifact provenance and presence

Project artifact references come from the chat/session data, not from a
fresh scan of today's repositories. A chat may contain a filename or an old
absolute path that has since moved, been deleted, or only existed on another
host.

The pipeline checks each recorded path with `Path.exists()` when the session
pack is built. The UI distinguishes three cases:

- **Live local file**: an exact recorded path exists now, so the UI renders a
	local `file://` link.
- **Recorded path missing**: the session recorded an exact path, but it no
	longer exists; the UI shows the stale path state and does not render a dead
	link.
- **Mentioned, path unresolved**: the chat mentioned only a filename and no
	exact path was recorded; the UI does not guess a location.

The pipeline never fabricates a repository URL. Re-run the pipeline after
moving or restoring files to refresh presence status.

Projects also show repository context near the project title when the source
session recorded it: repository name, clickable repository URL, contributing
session count, and observed branches. Multiple repositories can appear in one
project. Missing repository metadata is shown explicitly; filenames are not
used to guess a repository.

Within each project, `What this project knows` provides a third level below
the project and theme headings. It shows evidence-backed knowledge slices with
source session, turn range, evidence volume, knowledge type, and representative
statements. The labels (`Root cause`, `Deployment`, `Implementation`, `Testing`,
and so on) are deterministic mappings from extracted decision types; they are
not semantic conclusions generated by an LLM.

### Presence-check lift

The basic presence check is already implemented and is inexpensive: it is a
local filesystem metadata lookup for each exact recorded path during session
pack generation. For the current library, this is much cheaper than the
extraction stages and adds no new dependency or network access.

A stronger future check would add repository-aware resolution: inspect the
recorded repository and branch, derive a repo-relative path when available,
and validate it against a local checkout or a remote Git provider. That is a
separate feature because it requires checkout discovery or credentials and
must handle renamed files, branches, permissions, and remote hosts safely.
