# Contributing

Thanks for considering a contribution.

## Development setup

Use Python 3.10 or newer:

```bash
python -m venv .venv
source .venv/bin/activate  # Windows PowerShell: .venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt
```

Run the checks before opening a pull request:

```bash
python -m unittest discover -s tests -v
ruff check .
ruff format --check .
```

For a local UI check, serve the repository root and open the privacy-safe
synthetic route:

```bash
python -m http.server 8000 --bind 127.0.0.1
```

Open <http://127.0.0.1:8000/webui/?demo=1>. Never use real catalog,
normalized, report, output, inventory, remote-cache, or screenshot data as a
fixture or commit it to the repository.

Do not commit real chat data, inventories, normalized sessions, reports,
remote-host configuration, database files, or generated knowledge-base
outputs. The existing `.gitignore` is intentionally strict about those paths.

When changing support for a Copilot storage schema, include a synthetic fixture
or construct the fixture in a temporary directory. Never add a real session as
a regression fixture.

When changing provenance or path resolution, test both POSIX and Windows-style
paths. CI runs the test suite on Windows and Ubuntu across Python 3.10 and
3.13.
