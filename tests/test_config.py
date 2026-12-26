import pytest

from faren.config import Settings


def test_configuration_defaults(monkeypatch, tmp_path):
    for variable in ("FAREN_PORT", "FAREN_DEMO_DATA", "FAREN_AUTH_ENABLED", "FAREN_BOOTSTRAP_ADMIN_USERNAME", "FAREN_BOOTSTRAP_ADMIN_PASSWORD", "FAREN_COOKIE_SECURE", "FAREN_SESSION_HOURS", "FAREN_MAX_REQUEST_BYTES"):
        monkeypatch.delenv(variable, raising=False)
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


def test_authentication_and_session_settings_are_validated(monkeypatch, tmp_path):
    monkeypatch.setenv("FAREN_DB_PATH", str(tmp_path / "auth.sqlite3"))
    monkeypatch.setenv("FAREN_AUTH_ENABLED", "true")
    monkeypatch.setenv("FAREN_BOOTSTRAP_ADMIN_USERNAME", "initial-admin")
    monkeypatch.setenv("FAREN_BOOTSTRAP_ADMIN_PASSWORD", "Unique_Secret_987654321")
    monkeypatch.setenv("FAREN_COOKIE_SECURE", "true")
    monkeypatch.setenv("FAREN_SESSION_HOURS", "6")
    settings = Settings.from_env()
    assert settings.auth_enabled is True
    assert settings.bootstrap_admin_username == "initial-admin"
    assert settings.cookie_secure is True
    assert settings.session_hours == 6


def test_authentication_bootstrap_credentials_must_be_supplied_together(monkeypatch):
    monkeypatch.setenv("FAREN_BOOTSTRAP_ADMIN_USERNAME", "initial-admin")
    monkeypatch.delenv("FAREN_BOOTSTRAP_ADMIN_PASSWORD", raising=False)
    with pytest.raises(ValueError, match="Set both"):
        Settings.from_env()


def test_request_and_session_limits_are_bounded(monkeypatch):
    monkeypatch.setenv("FAREN_MAX_REQUEST_BYTES", "512")
    with pytest.raises(ValueError, match="FAREN_MAX_REQUEST_BYTES"):
        Settings.from_env()


def test_authentication_and_session_settings_are_validated(monkeypatch, tmp_path):
    monkeypatch.setenv("FAREN_DB_PATH", str(tmp_path / "auth.sqlite3"))
    monkeypatch.setenv("FAREN_AUTH_ENABLED", "true")
    monkeypatch.setenv("FAREN_BOOTSTRAP_ADMIN_USERNAME", "initial-admin")
    monkeypatch.setenv("FAREN_BOOTSTRAP_ADMIN_PASSWORD", "Unique_Secret_987654321")
    monkeypatch.setenv("FAREN_COOKIE_SECURE", "true")
    monkeypatch.setenv("FAREN_SESSION_HOURS", "6")
    settings = Settings.from_env()
    assert settings.auth_enabled is True
    assert settings.bootstrap_admin_username == "initial-admin"
    assert settings.cookie_secure is True
    assert settings.session_hours == 6


def test_authentication_bootstrap_credentials_must_be_supplied_together(monkeypatch):
    monkeypatch.setenv("FAREN_BOOTSTRAP_ADMIN_USERNAME", "initial-admin")
    monkeypatch.delenv("FAREN_BOOTSTRAP_ADMIN_PASSWORD", raising=False)
    with pytest.raises(ValueError, match="Set both"):
        Settings.from_env()


def test_request_and_session_limits_are_bounded(monkeypatch):
    monkeypatch.setenv("FAREN_MAX_REQUEST_BYTES", "512")
    with pytest.raises(ValueError, match="FAREN_MAX_REQUEST_BYTES"):
        Settings.from_env()


def test_bootstrap_password_rejects_common_and_padded_values(monkeypatch):
    monkeypatch.setenv("FAREN_AUTH_ENABLED", "true")
    monkeypatch.setenv("FAREN_BOOTSTRAP_ADMIN_USERNAME", "initial-admin")
    monkeypatch.setenv("FAREN_BOOTSTRAP_ADMIN_PASSWORD", "passwordpassword")
    with pytest.raises(ValueError, match="unique secret"):
        Settings.from_env()
    monkeypatch.setenv("FAREN_BOOTSTRAP_ADMIN_PASSWORD", " Unique_Secret_987654321 ")
    with pytest.raises(ValueError, match="whitespace"):
        Settings.from_env()
