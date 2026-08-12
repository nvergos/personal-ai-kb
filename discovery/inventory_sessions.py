"""
inventory_sessions.py

Inventory GitHub Copilot session metadata.

Purpose:
    Extract session-level metadata from
    session-store.db.

The database is opened read-only to avoid contending with
a live VS Code process that may hold a write lock.

Output:
    inventories/session_inventory.csv
"""

from __future__ import annotations

import sqlite3

import pandas as pd
from config import COPILOT_SESSION_STORE, SESSION_INVENTORY

QUERY = """
SELECT
    id,
    created_at,
    updated_at,
    repository,
    cwd,
    summary,
    agent_name
FROM sessions
ORDER BY created_at DESC
"""


def _open_readonly(db_path) -> sqlite3.Connection:
    # Use a `file:` URI with mode=ro so we never take a write lock.
    uri = f"{db_path.resolve().as_uri()}?mode=ro"
    return sqlite3.connect(uri, uri=True)


def main() -> None:
    if not COPILOT_SESSION_STORE.exists():
        pd.DataFrame(
            columns=[
                "id",
                "created_at",
                "updated_at",
                "repository",
                "cwd",
                "summary",
                "agent_name",
            ]
        ).to_csv(SESSION_INVENTORY, index=False)
        print(f"Session store not found: {COPILOT_SESSION_STORE}")
        print(f"Empty inventory written to: {SESSION_INVENTORY}")
        return

    with _open_readonly(COPILOT_SESSION_STORE) as conn:
        df = pd.read_sql(QUERY, conn)

    df.to_csv(SESSION_INVENTORY, index=False)
    print(f"Sessions inventoried: {len(df):,}")
    print(f"Inventory written to: {SESSION_INVENTORY}")


if __name__ == "__main__":
    main()
