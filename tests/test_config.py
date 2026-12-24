import pytest

from faren.config import Settings


def test_configuration_defaults(monkeypatch, tmp_path):
    monkeypatch.delenv("FAREN_PORT", raising=False)
    monkeypatch.delenv("FAREN_DEMO_DATA", raising=False)
    monkeypatch.setenv("FAREN_DB_PATH", str(tmp_path / "db.sqlite3"))
    settings = Settings.from_env()
    assert settings.port == 8000
    assert settings.demo_data_enabled is True
    assert settings.database_path == tmp_path / "db.sqlite3"


def test_invalid_port_is_rejected(monkeypatch):
    monkeypatch.setenv("FAREN_PORT", "70000")
    with pytest.raises(ValueError, match="FAREN_PORT"):
        Settings.from_env()


def test_invalid_demo_flag_is_rejected(monkeypatch):
    monkeypatch.setenv("FAREN_DEMO_DATA", "sometimes")
    with pytest.raises(ValueError, match="FAREN_DEMO_DATA"):
        Settings.from_env()
