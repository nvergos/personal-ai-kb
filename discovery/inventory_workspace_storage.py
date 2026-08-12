"""
inventory_workspace_storage.py

Inventory VS Code workspace database files.

Purpose:
    Identify all workspaceStorage databases
    used by VS Code and GitHub Copilot.

Output:
    inventories/workspace_storage_inventory.csv
"""

from __future__ import annotations

import pandas as pd
from config import WORKSPACE_STORAGE, WORKSPACE_STORAGE_INVENTORY


def main() -> None:
    rows = []

    for db in WORKSPACE_STORAGE.rglob("*.vscdb"):
        size_bytes = db.stat().st_size
        rows.append(
            {
                "workspace_id": db.parent.name,
                "database_path": str(db),
                "size_bytes": size_bytes,
                "size_mb": round(size_bytes / 1024 / 1024, 2),
            }
        )

    df = pd.DataFrame(rows)
    df.to_csv(WORKSPACE_STORAGE_INVENTORY, index=False)

    print(f"Found {len(df):,} workspace databases.")
    print(f"Inventory written to: {WORKSPACE_STORAGE_INVENTORY}")


if __name__ == "__main__":
    main()
