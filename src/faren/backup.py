"""Create and verify an online SQLite backup of the configured FAREN database."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
from pathlib import Path

from .config import Settings
from .storage import SQLiteStore


def run() -> None:
    parser = argparse.ArgumentParser(description="Create a consistent FAREN SQLite backup.")
    parser.add_argument(
        "--destination",
        type=Path,
        help="New backup file path. Defaults to backups/faren-UTC_TIMESTAMP.sqlite3.",
    )
    args = parser.parse_args()
    settings = Settings.from_env()
    if not settings.database_path.is_file():
        parser.error("Configured database does not exist: " + str(settings.database_path))
    destination = args.destination or settings.database_path.parent / "backups" / (
        "faren-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + ".sqlite3"
    )
    path = SQLiteStore(settings.database_path).backup_to(destination)
    print("Backup created and integrity-checked: " + str(path))


if __name__ == "__main__":
    run()
