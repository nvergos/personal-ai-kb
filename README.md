
# Personal AI KB

[![CI](https://github.com/nvergos/personal-ai-kb/actions/workflows/ci.yml/badge.svg)](https://github.com/nvergos/personal-ai-kb/actions/workflows/ci.yml)
![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
[![MIT License](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
![Platforms](https://img.shields.io/badge/Platforms-Windows%20%7C%20macOS%20%7C%20Linux-555)

Mine your own GitHub Copilot Chat history into a searchable, cross-session
knowledge base of decisions, entities, and candidate project clusters - including chats you
had while connected to a remote machine over SSH (VS Code Remote-SSH).
Works equally well for an individual developer's side projects or an
engineer's day-to-day work at a company.

## Vision

Transform months or years of AI-assisted conversations into a reusable
personal knowledge base.

> [!IMPORTANT]
> This project has been extensively tested with GitHub Copilot Chat only.
> Support for ChatGPT/Codex, Claude Code, Gemini CLI, or other assistants is
> not currently implemented. Expanding to those sources is non-trivial:
> providers use different and often undocumented storage formats, schemas can
> change between releases, and discovery paths vary across Windows, macOS,
> Linux, remote hosts, and application variants.

## Synthetic demo

The repository includes a safe, fictional dataset for previewing the Web UI.
It contains no real conversations, company names, repositories, hosts, or
credentials.

![Personal AI KB synthetic Web UI demo](docs/images/synthetic-webui-demo.jpg)

```bash
python -m http.server 8000 --bind 127.0.0.1
```

Then open <http://localhost:8000/webui/?demo=1>. The visible **Synthetic
demo** banner confirms that the UI is reading only committed fictional fixtures
from `webui/demo-data/`, never your ignored local pipeline outputs.

Implemented today:

- GitHub Copilot Chat in VS Code, per-workspace `chatSessions/*.jsonl` files
  (the current format: an append-only log VS Code replays into the full
  transcript) and legacy `chatSessions/*.json` files
- GitHub Copilot Chat's SQLite `session-store.db` index (VS Code
  `globalStorage`). Its sessions duplicate `.jsonl` transcripts, so the
  transcript is kept and enriched with the store's files touched, PR/issue
  references, and checkpoints
- GitHub Copilot CLI / agent sessions from `~/.copilot/session-store.db`
  (override the location with `COPILOT_HOME`)
- Sessions from VS Code Remote-SSH connections, attributed to the actual
  remote host automatically (see [catalog/README.md](catalog/README.md)
  for how - no SSH connection needed for this to work)
- Deterministic candidate-cluster linking, overlapping topic views, evidence-backed
  knowledge slices, repository context, artifact provenance, and a local FTS5 index

On the roadmap (not yet implemented):

- M365 Copilot
- Other chat/session sources (ChatGPT/Codex, Claude Code, Gemini CLI, etc.),
  using source-specific, versioned adapters rather than assuming their formats
  are interchangeable
- Source code / generated artifacts as a first-class input

## What this does not do

- It does not call any LLM API itself - extraction is deterministic
  (regex/heuristic based). Synthesis on top of the extracted evidence is
  up to you (e.g. feed a session pack or project summary to your
  assistant of choice).
- It does not modify, upload, or share your chat history anywhere. Every
  stage reads local files and writes local files.
- It does not require or use any credentials beyond your existing `ssh`
  setup for the (optional, usually unnecessary - see above) remote sync
  path.

---

## Peer quick start

Each person builds a knowledge base from **their own** Copilot Chat history
on **their own** machine. Do not share your generated outputs: they contain
raw chat excerpts, internal paths, and hostnames (see the privacy note
below). Share this repository instead.

One-time setup (Python 3.10+):

```powershell
# Windows PowerShell
git clone https://github.com/nvergos/personal-ai-kb.git
cd personal-ai-kb
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

```bash
# macOS / Linux
git clone https://github.com/nvergos/personal-ai-kb.git
cd personal-ai-kb
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

Refresh to the latest knowledge base and open it, from the repository root
with the virtual environment active:

```bash
git pull --ff-only
python run_pipeline.py --include-high-value --serve
```

This pulls the latest code, re-scans your local Copilot Chat storage,
incrementally re-processes new or changed sessions (including 10-29 turn
sessions), rebuilds the search index, and serves the browser UI at
<http://127.0.0.1:8000/webui/> until you press Ctrl+C. Re-run the same two
commands whenever you want an up-to-date view. Remote-SSH sessions are
captured automatically; add `--with-discovery` only if you also maintain a
`discovery/remote_hosts.yaml` - for example to pull Copilot CLI sessions you
ran directly on a VM (unreachable hosts are reported as warnings and do not
stop the refresh). The first run reads every chat transcript and can take a
few minutes; later runs reuse cached metadata for unchanged files.

---

## Setup

Requires Python 3.10 or newer.

```bash
python -m venv .venv
source .venv/bin/activate       # Windows PowerShell: .venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

## Pipeline

### Phase A – Discovery

Locate AI-generated artifacts on this machine: VS Code `chatSessions/*.jsonl`
and legacy `*.json` files, VS Code's `session-store.db`, and the Copilot CLI
`~/.copilot/session-store.db`. Optionally also
syncs data from SSH-reachable remote hosts - see
[discovery/README.md](discovery/README.md). Remote-SSH chats are already
captured locally and attributed automatically (see
[catalog/README.md](catalog/README.md)); remote sync is for Copilot CLI
sessions run on a VM or browser-based `code-server` setups.

Output:

- artifact inventories

---

### Phase B – Catalog

Identify sessions and conversations.

Output:

- session catalog

---

### Phase C – Extraction

Normalize all sessions into a common schema.

Output:

- normalized sessions

---

### Phase D – Distillation

Derive structured project knowledge.

Pipeline (all invoked in-process by `extractors/build_all_session_packs.py`):

1. `extractors/extract_entities.py`
2. `extractors/detect_workstreams.py`
3. `extractors/detect_entity_shifts.py`
4. `extractors/extract_decisions.py`
5. `extractors/cluster_decisions.py`
6. `extractors/extract_project_facts.py`
7. `extractors/build_session_pack.py`

Each script accepts a single positional `session_id` argument and
may be run standalone for per-session debugging.

Outputs:

- entities
- workstreams
- phase shifts
- decision clusters
- evidence packs
- session packs (`outputs/session_packs/<session>.json`) — the canonical
  contract consumed by the linker

---

### Phase E – Knowledge Base

Aggregate project packs across sessions.

Output:

- candidate project-cluster graph
- deterministic project titles and summaries
- repository and branch context for projects when recorded by the source
- evidence-backed knowledge slices under each project theme
- cluster-quality metrics and links to supporting pipeline outputs
- complete catalog overview (`catalog/outputs/catalog_overview.json`)
- overlapping topic memberships (`outputs/project_graph/topic_groups.json`)
- searchable KB
- timeline reconstruction
- architecture memory

---

## Design Principle

Deterministic extractors identify:

- entities
- phases
- decisions
- evidence

The current pipeline performs project linking, short project summaries, cluster
quality scoring, and evidence reduction deterministically. An LLM is optional
future work and is not a runtime dependency.

The extractors reduce token volume and preserve evidence.

An external assistant can interpret the evidence later, but the repository does
not call an LLM or claim that deterministic extraction is semantic understanding.

## Current limitations

- GitHub Copilot Chat is currently the only supported and extensively tested
  source. The roadmap items above require independent discovery and parsing
  adapters, synthetic cross-platform fixtures, schema-version detection, and
  graceful handling of provider updates.
- Copilot's on-disk formats are implementation details and can change between
  VS Code/Copilot releases. The project handles the legacy JSON format and the
  currently known SQLite schema, but future versions may require adapter work.
- Entity and decision extraction is heuristic and primarily tuned for
  English-language software-engineering conversations. It is evidence
  reduction, not semantic understanding.
- Cross-session linking uses lexical overlap and connected components. The UI
  labels these as candidate clusters because a connected component is not proof
  of a single business project.
  The linker also emits overlapping evidence-topic groups, so one analyzed
  session can contribute to multiple topic views with turn ranges. Generic
  filenames or themes can occasionally merge neighboring linked projects,
  while sessions with different vocabulary can remain separate.
- The default run sends only sessions with at least 30 requests into extraction.
  Use `--include-high-value` to include 10-29 turn sessions without changing
  the default. Sessions remain visible in the complete catalog either way.
- Generated data is not encrypted or access-controlled. Anyone who can read
  the output directories can read the underlying excerpts.

---

## Running the pipeline

### Single entrypoint (recommended)

```bash
python run_pipeline.py
```

Runs catalog → normalize → extractors → linkers → search in order,
stopping at the first failure (later stages depend on earlier ones'
output). Writes `outputs/run_pipeline_summary.json`.

Useful flags:

```bash
python run_pipeline.py --with-discovery   # also run discovery/ first (SSH scanning included)
python run_pipeline.py --only normalize   # run a single stage
python run_pipeline.py --force            # re-process every session, ignoring the incremental cache
python run_pipeline.py --include-high-value --force  # also analyze the 10-29 turn sessions
python run_pipeline.py --serve --port 8000  # after a successful run, browse at http://127.0.0.1:8000/webui/
```

`discovery/` is skipped by default — it's a diagnostic/inventory step
that nothing downstream depends on (`catalog/` scans the OS chat
storage locations directly). When included, a discovery failure (for
example an unreachable SSH host) is recorded as a warning in
`outputs/run_pipeline_summary.json`, and the remaining stages still run
with the sources that were available. Check
`inventories/remote_sessions_inventory.csv` for the per-host errors.

The default run analyzes only sessions classified as `project` (30 or more
turns). `--include-high-value` expands that run to include `high_value`
sessions (10-29 turns) without changing the catalog or default behavior.
The Web UI reads the normalization summary so its "sessions analyzed this
run" count reflects whichever mode was actually used.

### Incremental runs

`normalize` and `extractors` skip sessions that are already up to date
(same `request_count` as last time / session pack newer than its
normalized input), so re-running the pipeline after a few more chats
only (re)processes what actually changed. Pass `--force` to bypass this
and reprocess everything.

### Stage-by-stage (for debugging)

Each stage still has its own `main()` and can be run independently from
its own directory:

```bash
# 1. Discovery (optional, purely informational)
cd discovery && python build_source_inventory.py

# 2. Catalog: scan workspaceStorage, classify sessions, produce project_chats.csv
cd catalog && python build_catalog.py

# 3. Normalize: convert selected sessions into the canonical schema
cd normalize && python build_normalized_sessions.py

# 4. Extract: run all 7 extraction stages for every normalized session
cd extractors && python build_all_session_packs.py

# 5. Link: build candidate clusters and overlapping topic groups
cd linkers && python cross_session_project_linker.py

# 6. Search index: build the full-text index over turns/evidence/projects
cd search && python build_search_index.py
```

## Searching the knowledge base

```bash
cd search
python search_kb.py "cache invalidation"
python search_kb.py "API design" --kind evidence --limit 20
```

See [search/README.md](search/README.md) for details. The index
(`outputs/kb_search_index.db`) is built automatically by
`run_pipeline.py` and rebuilds fast, so there's no staleness to worry
about.

## Browsing the knowledge base

A small static page for browsing the complete catalog, linked projects,
overlapping topic views, and session packs lives in [webui/](webui/README.md):

```bash
python -m http.server 8000 --bind 127.0.0.1
# open http://localhost:8000/webui/
```

## Generated outputs and UI coverage

The Web UI is intentionally a navigation layer, not a replacement for the
generated evidence. Project pages link to session packs, normalized sessions,
and per-session reports. The main generated output families are:

- `catalog/outputs/`: complete session inventory and classification
- `normalized/`: canonical session records
- `reports/`: entities, workstreams, shifts, decisions, and project facts
- `outputs/session_packs/`: assembled per-session evidence contracts
- `outputs/project_graph/`: candidate clusters, links, topic groups, and summaries
- `outputs/kb_search_index.db`: local FTS5 search index

All of these directories are local/generated and ignored by Git. See the
component READMEs for the contract and limitations of each stage.

## Tests

A minimal fixture-based regression suite lives under `tests/`:

```bash
python -m unittest discover -s tests -v
```

## Privacy note

This tool reads your real conversation history, which may include
proprietary code, internal hostnames, or other sensitive content pasted
into a chat. `discovery/remote_cache/`, `catalog/outputs/`, `normalized/`,
`outputs/`, `reports/`, and `inventories/` are all generated locally and
are already listed in `.gitignore` - only the pipeline code itself is meant
to be published. `discovery/remote_hosts.yaml` (if you create one) typically
contains internal hostnames too, and is gitignored for the same reason; only
commit `discovery/remote_hosts.example.yaml`. Review anything under those
folders before ever loosening that exclusion.

The browser UI contains raw excerpts from your chats. Bind the development
server to `127.0.0.1` as shown above; Python's default HTTP-server binding can
otherwise make those files reachable from other machines on your network.
