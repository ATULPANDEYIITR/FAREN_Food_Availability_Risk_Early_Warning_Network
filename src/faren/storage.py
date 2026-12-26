"""Small, durable SQLite repository for observations."""

from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any


class SQLiteStore:
    """SQLite-backed storage using short-lived connections and parameterised SQL."""

    def __init__(self, database_path: Path | str) -> None:
        self.database_path = Path(database_path)
        self._initialise_lock = threading.Lock()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.database_path, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 10000")
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def initialise(self) -> None:
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        with self._initialise_lock, self._connect() as connection:
            connection.execute("PRAGMA journal_mode = WAL")
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS observations (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    region TEXT NOT NULL,
                    market TEXT NOT NULL,
                    commodity TEXT NOT NULL,
                    observed_at TEXT NOT NULL,
                    stock_days REAL NOT NULL CHECK(stock_days BETWEEN 0 AND 365),
                    price_change_pct REAL NOT NULL CHECK(price_change_pct BETWEEN -100 AND 1000),
                    lead_time_days REAL NOT NULL CHECK(lead_time_days BETWEEN 0 AND 365),
                    supply_coverage_pct REAL NOT NULL CHECK(supply_coverage_pct BETWEEN 0 AND 100),
                    demand_pressure_pct REAL NOT NULL CHECK(demand_pressure_pct BETWEEN -100 AND 500),
                    source_name TEXT NOT NULL,
                    source_type TEXT NOT NULL CHECK(source_type IN ('operator', 'synthetic')),
                    created_at TEXT NOT NULL
                )
                """
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_observations_observed_at ON observations(observed_at DESC)"
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_observations_region_commodity ON observations(region, commodity)"
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_observations_region_commodity_latest "
                "ON observations(region, commodity, observed_at DESC, id DESC)"
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
                    password_hash TEXT NOT NULL,
                    role TEXT NOT NULL CHECK(role IN ('admin', 'operator', 'viewer')),
                    is_active INTEGER NOT NULL DEFAULT 1 CHECK(is_active IN (0, 1)),
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    last_login_at TEXT
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS sessions (
                    token_hash TEXT PRIMARY KEY,
                    csrf_hash TEXT NOT NULL,
                    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    created_at TEXT NOT NULL,
                    expires_at TEXT NOT NULL
                )
                """
            )
            connection.execute("CREATE INDEX IF NOT EXISTS idx_sessions_user_expires ON sessions(user_id, expires_at)")
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS audit_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    actor_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                    action TEXT NOT NULL,
                    subject TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )
            connection.execute("CREATE INDEX IF NOT EXISTS idx_audit_events_created ON audit_events(created_at DESC, id DESC)")
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS auth_login_attempts (
                    principal_hash TEXT PRIMARY KEY,
                    window_started_at TEXT NOT NULL,
                    attempts INTEGER NOT NULL,
                    locked_until TEXT
                )
                """
            )
            connection.execute("PRAGMA user_version = 2")

    @staticmethod
    def _where_clause(*, region: str | None = None, commodity: str | None = None, q: str | None = None) -> tuple[str, list[Any]]:
        clauses: list[str] = []
        parameters: list[Any] = []
        if region:
            clauses.append("region = ?")
            parameters.append(region)
        if commodity:
            clauses.append("commodity = ?")
            parameters.append(commodity)
        term = (q or "").strip()
        if term:
            clauses.append("(instr(lower(region), lower(?)) > 0 OR instr(lower(market), lower(?)) > 0 OR instr(lower(commodity), lower(?)) > 0 OR instr(lower(source_name), lower(?)) > 0)")
            parameters.extend([term] * 4)
        return (" AND ".join(clauses) if clauses else "1 = 1"), parameters

    def count(self, *, region: str | None = None, commodity: str | None = None, q: str | None = None) -> int:
        where, parameters = self._where_clause(region=region, commodity=commodity, q=q)
        with self._connect() as connection:
            row = connection.execute(f"SELECT COUNT(*) AS total FROM observations WHERE {where}", parameters).fetchone()
            return int(row["total"])

    def source_counts(
        self,
        *,
        region: str | None = None,
        commodity: str | None = None,
        q: str | None = None,
    ) -> dict[str, int]:
        """Return exact provenance totals for the selected records."""
        where, parameters = self._where_clause(region=region, commodity=commodity, q=q)
        with self._connect() as connection:
            rows = connection.execute(
                f"SELECT source_type, COUNT(*) AS total FROM observations WHERE {where} GROUP BY source_type",
                parameters,
            ).fetchall()
        return {str(row["source_type"]): int(row["total"]) for row in rows}

    def options(self) -> dict[str, list[str]]:
        """Return distinct filter values directly from SQLite."""
        with self._connect() as connection:
            regions = connection.execute("SELECT DISTINCT region FROM observations ORDER BY region").fetchall()
            commodities = connection.execute("SELECT DISTINCT commodity FROM observations ORDER BY commodity").fetchall()
        return {"regions": [str(row["region"]) for row in regions], "commodities": [str(row["commodity"]) for row in commodities]}

    def seed_demo_data(self) -> int:
        """Insert clearly labelled synthetic examples only into an empty database."""
        now = datetime.now(timezone.utc)
        demo_rows = [
            ("North Zone", "Aster Wholesale Hub", "Rice", 8, 13.5, 12, 72, 24),
            ("North Zone", "Aster Wholesale Hub", "Wheat", 21, 2.5, 6, 94, 8),
            ("West Zone", "Cedar Regional Depot", "Edible oil", 5, 22.0, 17, 58, 48),
            ("West Zone", "Cedar Regional Depot", "Pulses", 14, 8.0, 10, 81, 20),
            ("Central Zone", "Juniper Market Centre", "Onions", 3, 31.0, 24, 42, 78),
            ("Central Zone", "Juniper Market Centre", "Rice", 18, 4.0, 8, 88, 12),
            ("South Zone", "Maple Distribution Point", "Tomatoes", 11, 16.0, 13, 67, 32),
            ("East Zone", "Willow Supply Exchange", "Wheat", 26, -1.5, 5, 96, 4),
            ("East Zone", "Willow Supply Exchange", "Pulses", 7, 18.0, 16, 63, 41),
        ]
        records = []
        for index, row in enumerate(demo_rows):
            region, market, commodity, stock, price, lead, coverage, demand = row
            observed_at = (now - timedelta(hours=index * 8)).isoformat(timespec="seconds")
            records.append(
                (
                    region, market, commodity, observed_at, stock, price, lead,
                    coverage, demand, "FAREN synthetic demonstration dataset", "synthetic",
                    now.isoformat(timespec="seconds"),
                )
            )
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            existing = connection.execute("SELECT COUNT(*) AS total FROM observations").fetchone()
            if int(existing["total"]) > 0:
                return 0
            connection.executemany(
                """
                INSERT INTO observations (
                    region, market, commodity, observed_at, stock_days,
                    price_change_pct, lead_time_days, supply_coverage_pct,
                    demand_pressure_pct, source_name, source_type, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                records,
            )
        return len(records)

    def create(self, observation: dict[str, Any]) -> dict[str, Any]:
        observed_at = observation["observed_at"]
        if isinstance(observed_at, datetime):
            observed_at = observed_at.astimezone(timezone.utc).isoformat(timespec="seconds")
        created_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        values = (
            observation["region"], observation["market"], observation["commodity"],
            observed_at, observation["stock_days"], observation["price_change_pct"],
            observation["lead_time_days"], observation["supply_coverage_pct"],
            observation["demand_pressure_pct"], observation["source_name"],
            "operator", created_at,
        )
        with self._connect() as connection:
            cursor = connection.execute(
                """
                INSERT INTO observations (
                    region, market, commodity, observed_at, stock_days,
                    price_change_pct, lead_time_days, supply_coverage_pct,
                    demand_pressure_pct, source_name, source_type, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                values,
            )
            identifier = int(cursor.lastrowid)
            row = connection.execute("SELECT * FROM observations WHERE id = ?", (identifier,)).fetchone()
        if row is None:
            raise RuntimeError("The observation was saved but could not be read back")
        return dict(row)

    def list(self, *, region: str | None = None, commodity: str | None = None, q: str | None = None, limit: int = 500, offset: int = 0) -> list[dict[str, Any]]:
        """Return a stable page of observations with optional exact and text filters."""
        if not 1 <= limit <= 10_000:
            raise ValueError("limit must be between 1 and 10000")
        if offset < 0:
            raise ValueError("offset cannot be negative")
        where, parameters = self._where_clause(region=region, commodity=commodity, q=q)
        parameters.extend([limit, offset])
        query = "SELECT * FROM observations WHERE " + where + " ORDER BY observed_at DESC, id DESC LIMIT ? OFFSET ?"
        with self._connect() as connection:
            rows = connection.execute(query, parameters).fetchall()
        return [dict(row) for row in rows]


    @staticmethod
    def _public_user(row: sqlite3.Row | dict[str, Any] | None) -> dict[str, Any] | None:
        if row is None:
            return None
        return {"id": int(row["id"]), "username": str(row["username"]), "role": str(row["role"]),
                "active": bool(row["is_active"]), "created_at": str(row["created_at"]),
                "updated_at": str(row["updated_at"]), "last_login_at": row["last_login_at"]}

    def count_users(self) -> int:
        with self._connect() as connection:
            row = connection.execute("SELECT COUNT(*) AS total FROM users").fetchone()
        return int(row["total"])

    def count_active_admins(self) -> int:
        with self._connect() as connection:
            row = connection.execute("SELECT COUNT(*) AS total FROM users WHERE role='admin' AND is_active=1").fetchone()
        return int(row["total"])

    def create_user(self, username: str, password_hash: str, role: str, now: str) -> dict[str, Any]:
        with self._connect() as connection:
            cursor = connection.execute(
                "INSERT INTO users(username,password_hash,role,is_active,created_at,updated_at) VALUES(?,?,?,1,?,?)",
                (username, password_hash, role, now, now),
            )
            row = connection.execute("SELECT * FROM users WHERE id=?", (cursor.lastrowid,)).fetchone()
        result = self._public_user(row)
        if result is None:
            raise RuntimeError("User was created but could not be read back")
        return result

    def get_user_by_username(self, username: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute("SELECT * FROM users WHERE username=? COLLATE NOCASE", (username,)).fetchone()
        return dict(row) if row is not None else None

    def get_user(self, user_id: int) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
        return self._public_user(row)

    def list_users(self, limit: int = 200) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute("SELECT * FROM users ORDER BY username COLLATE NOCASE LIMIT ?", (limit,)).fetchall()
        return [self._public_user(row) for row in rows if row is not None]

    def set_user_active(self, user_id: int, active: bool, now: str) -> dict[str, Any] | None:
        """Update account status atomically and preserve one active administrator."""
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            current = connection.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
            if current is None:
                return None
            if not active and bool(current["is_active"]) and str(current["role"]) == "admin":
                admins = connection.execute(
                    "SELECT COUNT(*) AS total FROM users WHERE role='admin' AND is_active=1"
                ).fetchone()
                if int(admins["total"]) <= 1:
                    raise ValueError("The last active administrator cannot be deactivated.")
            connection.execute(
                "UPDATE users SET is_active=?, updated_at=? WHERE id=?",
                (int(active), now, user_id),
            )
            if not active:
                connection.execute("DELETE FROM sessions WHERE user_id=?", (user_id,))
            row = connection.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
        return self._public_user(row)

    def update_user_last_login(self, user_id: int, now: str) -> None:
        with self._connect() as connection:
            connection.execute("UPDATE users SET last_login_at=?, updated_at=? WHERE id=?", (now, now, user_id))

    def create_session(self, token_hash: str, csrf_hash: str, user_id: int, created_at: str, expires_at: str) -> None:
        with self._connect() as connection:
            connection.execute(
                "INSERT INTO sessions(token_hash,csrf_hash,user_id,created_at,expires_at) VALUES(?,?,?,?,?)",
                (token_hash, csrf_hash, user_id, created_at, expires_at),
            )

    def get_session(self, token_hash: str, now: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT s.token_hash,s.csrf_hash,s.expires_at,u.id,u.username,u.role,u.is_active,
                       u.created_at,u.updated_at,u.last_login_at
                FROM sessions s JOIN users u ON u.id=s.user_id
                WHERE s.token_hash=? AND s.expires_at>? AND u.is_active=1
                """, (token_hash, now),
            ).fetchone()
        if row is None:
            return None
        return {"token_hash": str(row["token_hash"]), "csrf_hash": str(row["csrf_hash"]),
                "expires_at": str(row["expires_at"]), "user": self._public_user(row)}

    def delete_session(self, token_hash: str) -> None:
        with self._connect() as connection:
            connection.execute("DELETE FROM sessions WHERE token_hash=?", (token_hash,))

    def cleanup_expired_sessions(self, now: str) -> int:
        with self._connect() as connection:
            cursor = connection.execute("DELETE FROM sessions WHERE expires_at<=?", (now,))
            return int(cursor.rowcount)

    def add_audit_event(self, actor_user_id: int | None, action: str, subject: str, created_at: str) -> int:
        with self._connect() as connection:
            cursor = connection.execute(
                "INSERT INTO audit_events(actor_user_id,action,subject,created_at) VALUES(?,?,?,?)",
                (actor_user_id, action, subject[:160], created_at),
            )
            return int(cursor.lastrowid)

    def list_audit_events(self, limit: int = 100, offset: int = 0) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT e.id,e.action,e.subject,e.created_at,u.username AS actor_username
                FROM audit_events e LEFT JOIN users u ON u.id=e.actor_user_id
                ORDER BY e.created_at DESC,e.id DESC LIMIT ? OFFSET ?
                """, (limit, offset),
            ).fetchall()
        return [dict(row) for row in rows]

    def is_login_locked(self, principal_hash: str, now: str) -> bool:
        with self._connect() as connection:
            row = connection.execute("SELECT locked_until FROM auth_login_attempts WHERE principal_hash=?", (principal_hash,)).fetchone()
        return bool(row and row["locked_until"] and str(row["locked_until"]) > now)

    def record_login_failure(
        self, principal_hash: str, now: str, max_attempts: int = 5,
        window_minutes: int = 15, lock_minutes: int = 10,
    ) -> bool:
        current = datetime.fromisoformat(now)
        with self._connect() as connection:
            row = connection.execute(
                "SELECT window_started_at,attempts FROM auth_login_attempts WHERE principal_hash=?",
                (principal_hash,),
            ).fetchone()
            if row is None or current - datetime.fromisoformat(str(row["window_started_at"])) > timedelta(minutes=window_minutes):
                started, attempts = now, 1
            else:
                started, attempts = str(row["window_started_at"]), int(row["attempts"]) + 1
            locked_until = (current + timedelta(minutes=lock_minutes)).isoformat(timespec="seconds") if attempts >= max_attempts else None
            connection.execute(
                """
                INSERT INTO auth_login_attempts(principal_hash,window_started_at,attempts,locked_until)
                VALUES(?,?,?,?)
                ON CONFLICT(principal_hash) DO UPDATE SET
                  window_started_at=excluded.window_started_at, attempts=excluded.attempts, locked_until=excluded.locked_until
                """, (principal_hash, started, attempts, locked_until),
            )
        return locked_until is not None

    def clear_login_failures(self, principal_hash: str) -> None:
        with self._connect() as connection:
            connection.execute("DELETE FROM auth_login_attempts WHERE principal_hash=?", (principal_hash,))

    def backup_to(self, destination: Path | str) -> Path:
        """Create a consistent online SQLite backup, including committed WAL data."""
        target_path = Path(destination).expanduser()
        if target_path.resolve() == self.database_path.resolve():
            raise ValueError("Backup destination must differ from the live database")
        target_path.parent.mkdir(parents=True, exist_ok=True)
        if target_path.exists():
            raise FileExistsError(f"Backup destination already exists: {target_path}")
        try:
            with self._connect() as source, sqlite3.connect(target_path) as target:
                source.backup(target)
                integrity = target.execute("PRAGMA integrity_check").fetchone()
                if integrity is None or integrity[0] != "ok":
                    raise sqlite3.DatabaseError("SQLite backup integrity check failed")
        except Exception:
            target_path.unlink(missing_ok=True)
            raise
        return target_path


    def update_user_password(self, user_id: int, password_hash: str, now: str) -> None:
        with self._connect() as connection:
            connection.execute(
                "UPDATE users SET password_hash = ?, updated_at = ? WHERE id = ?",
                (password_hash, now, user_id),
            )

    def revoke_user_sessions(self, user_id: int) -> int:
        with self._connect() as connection:
            cursor = connection.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
            return int(cursor.rowcount)
