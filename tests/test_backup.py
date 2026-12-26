import sys

from faren.backup import run
from faren.storage import SQLiteStore


def test_backup_cli_defaults_to_persistent_database_directory(monkeypatch, tmp_path):
    data_directory = tmp_path / "app-data"
    data_directory.mkdir()
    database = data_directory / "faren.sqlite3"
    SQLiteStore(database).initialise()

    monkeypatch.setenv("FAREN_DB_PATH", str(database))
    monkeypatch.delenv("FAREN_AUTH_ENABLED", raising=False)
    monkeypatch.delenv("FAREN_BOOTSTRAP_ADMIN_USERNAME", raising=False)
    monkeypatch.delenv("FAREN_BOOTSTRAP_ADMIN_PASSWORD", raising=False)
    monkeypatch.setattr(sys, "argv", ["faren-backup"])

    run()

    backups = list((data_directory / "backups").glob("faren-*.sqlite3"))
    assert len(backups) == 1
    assert SQLiteStore(backups[0]).count() == 0
