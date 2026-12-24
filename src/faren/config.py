"""Environment-backed application settings."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def _as_bool(value: str | None, default: bool) -> bool:
    if value is None:
        return default
    normalized = value.strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    raise ValueError("FAREN_DEMO_DATA must be one of: true, false, 1, 0, yes, no, on, off")


@dataclass(frozen=True, slots=True)
class Settings:
    host: str = "127.0.0.1"
    port: int = 8000
    database_path: Path = Path("data/faren.sqlite3")
    demo_data_enabled: bool = True
    log_level: str = "info"
    max_request_bytes: int = 1_048_576

    @classmethod
    def from_env(cls) -> "Settings":
        try:
            port = int(os.getenv("FAREN_PORT", "8000"))
        except ValueError as exc:
            raise ValueError("FAREN_PORT must be an integer") from exc
        if not 1 <= port <= 65535:
            raise ValueError("FAREN_PORT must be between 1 and 65535")

        log_level = os.getenv("FAREN_LOG_LEVEL", "info").strip().lower()
        if log_level not in {"critical", "error", "warning", "info", "debug", "trace"}:
            raise ValueError("FAREN_LOG_LEVEL must be critical, error, warning, info, debug or trace")
        database_path = os.getenv("FAREN_DB_PATH", "data/faren.sqlite3").strip()
        if not database_path:
            raise ValueError("FAREN_DB_PATH cannot be blank")

        return cls(
            host=os.getenv("FAREN_HOST", "127.0.0.1").strip() or "127.0.0.1",
            port=port,
            database_path=Path(database_path).expanduser(),
            demo_data_enabled=_as_bool(os.getenv("FAREN_DEMO_DATA"), True),
            log_level=log_level,
        )
