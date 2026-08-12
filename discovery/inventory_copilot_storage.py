"""
inventory_copilot_storage.py

Inventory GitHub Copilot local storage locations.

Purpose:
    Discover GitHub Copilot storage folders and collect
    basic inventory statistics for downstream analysis.

Output:
    inventories/copilot_storage_inventory.csv
"""

from __future__ import annotations

import pandas as pd
from config import (
    COPILOT_STORAGE,
    COPILOT_STORAGE_INVENTORY,
    COPILOT_SUBFOLDERS,
)


def main() -> None:
    rows = []

    for folder in COPILOT_SUBFOLDERS:
        path = COPILOT_STORAGE / folder

        exists = path.exists()

        file_count = 0
        size_bytes = 0

        if exists:
            files = [f for f in path.rglob("*") if f.is_file()]
            file_count = len(files)
            size_bytes = sum(f.stat().st_size for f in files)

        rows.append(
            {
                "folder": folder,
                "exists": exists,
                "path": str(path),
                "file_count": file_count,
                "size_bytes": size_bytes,
            }
        )

    df = pd.DataFrame(rows)
    df.to_csv(COPILOT_STORAGE_INVENTORY, index=False)

    print(f"Inventory written to: {COPILOT_STORAGE_INVENTORY}")


if __name__ == "__main__":
    main()
