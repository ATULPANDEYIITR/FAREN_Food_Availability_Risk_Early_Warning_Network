"""Environment-backed application settings."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def _as_bool(value: str | None, default: bool, variable: str) -> bool:
    if value is None:
        return default
    normalized = value.strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    raise ValueError(f"{variable} must be one of: true, false, 1, 0, yes, no, on, off")


@dataclass(frozen=True, slots=True)
class Settings:
    host: str = "127.0.0.1"
    port: int = 8000
    database_path: Path = Path("data/faren.sqlite3")
    demo_data_enabled: bool = True
    log_level: str = "info"
    max_request_bytes: int = 1_048_576
    auth_enabled: bool = False
    bootstrap_admin_username: str | None = None
    bootstrap_admin_password: str | None = None
    cookie_secure: bool = False
    session_hours: int = 8
    cases_database_url: str | None = None

    @classmethod
    def from_env(cls) -> "Settings":
        try:
            port = int(os.getenv("FAREN_PORT", "8000"))
            max_request_bytes = int(os.getenv("FAREN_MAX_REQUEST_BYTES", "1048576"))
            session_hours = int(os.getenv("FAREN_SESSION_HOURS", "8"))
        except ValueError as exc:
            raise ValueError("FAREN_PORT, FAREN_MAX_REQUEST_BYTES and FAREN_SESSION_HOURS must be integers") from exc
        if not 1 <= port <= 65535:
            raise ValueError("FAREN_PORT must be between 1 and 65535")
        if not 1024 <= max_request_bytes <= 10_485_760:
            raise ValueError("FAREN_MAX_REQUEST_BYTES must be between 1024 and 10485760")
        if not 1 <= session_hours <= 24:
            raise ValueError("FAREN_SESSION_HOURS must be between 1 and 24")

        log_level = os.getenv("FAREN_LOG_LEVEL", "info").strip().lower()
        if log_level not in {"critical", "error", "warning", "info", "debug", "trace"}:
            raise ValueError("FAREN_LOG_LEVEL must be critical, error, warning, info, debug or trace")
        database_path = os.getenv("FAREN_DB_PATH", "data/faren.sqlite3").strip()
        if not database_path:
            raise ValueError("FAREN_DB_PATH cannot be blank")

        auth_enabled = _as_bool(os.getenv("FAREN_AUTH_ENABLED"), False, "FAREN_AUTH_ENABLED")
        cases_database_url = os.getenv("FAREN_CASES_DATABASE_URL", "").strip() or None
        if cases_database_url and not cases_database_url.startswith(("postgresql://", "postgres://")):
            raise ValueError("FAREN_CASES_DATABASE_URL must be a PostgreSQL connection URL")
        cookie_secure = _as_bool(os.getenv("FAREN_COOKIE_SECURE"), auth_enabled, "FAREN_COOKIE_SECURE")
        username = os.getenv("FAREN_BOOTSTRAP_ADMIN_USERNAME", "").strip() or None
        password = os.getenv("FAREN_BOOTSTRAP_ADMIN_PASSWORD") or None
        if bool(username) != bool(password):
            raise ValueError("Set both FAREN_BOOTSTRAP_ADMIN_USERNAME and FAREN_BOOTSTRAP_ADMIN_PASSWORD, or neither")
        if password and (len(password) < 16 or len(password) > 128):
            raise ValueError("FAREN_BOOTSTRAP_ADMIN_PASSWORD must contain between 16 and 128 characters")
        if password and password.strip() != password:
            raise ValueError("FAREN_BOOTSTRAP_ADMIN_PASSWORD cannot begin or end with whitespace")
        if password and (
            any(marker in password.lower() for marker in ("change_me", "replace_with", "example_password"))
            or password.casefold() in {
                "password12345", "password123456", "passwordpassword",
                "changeme12345", "admin12345678", "123456789012", "1234567890123456",
            }
        ):
            raise ValueError("FAREN_BOOTSTRAP_ADMIN_PASSWORD must be replaced with a unique secret")

        return cls(
            host=os.getenv("FAREN_HOST", "127.0.0.1").strip() or "127.0.0.1",
            port=port,
            database_path=Path(database_path).expanduser(),
            demo_data_enabled=_as_bool(os.getenv("FAREN_DEMO_DATA"), True, "FAREN_DEMO_DATA"),
            log_level=log_level,
            max_request_bytes=max_request_bytes,
            auth_enabled=auth_enabled,
            bootstrap_admin_username=username,
            bootstrap_admin_password=password,
            cookie_secure=cookie_secure,
            session_hours=session_hours,
            cases_database_url=cases_database_url,
        )
