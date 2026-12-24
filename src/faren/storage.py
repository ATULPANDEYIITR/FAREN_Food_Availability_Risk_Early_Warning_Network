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

    def count(self) -> int:
        with self._connect() as connection:
            row = connection.execute("SELECT COUNT(*) AS total FROM observations").fetchone()
            return int(row["total"])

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

    def list(
        self,
        *,
        region: str | None = None,
        commodity: str | None = None,
        limit: int = 500,
    ) -> list[dict[str, Any]]:
        clauses = ["1 = 1"]
        parameters: list[Any] = []
        if region:
            clauses.append("region = ?")
            parameters.append(region)
        if commodity:
            clauses.append("commodity = ?")
            parameters.append(commodity)
        parameters.append(limit)
        query = (
            "SELECT * FROM observations WHERE " + " AND ".join(clauses)
            + " ORDER BY observed_at DESC, id DESC LIMIT ?"
        )
        with self._connect() as connection:
            rows = connection.execute(query, parameters).fetchall()
        return [dict(row) for row in rows]
