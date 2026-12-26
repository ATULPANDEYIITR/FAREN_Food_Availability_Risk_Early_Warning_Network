"""PostgreSQL persistence for FAREN investigation cases and their event history."""

from __future__ import annotations

import json
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Iterator
from uuid import UUID, uuid4

import psycopg
from psycopg.rows import dict_row


class ConcurrentCaseUpdate(Exception):
    """Raised when a client attempts to overwrite a newer case version."""


class PostgresCaseStore:
    """Short-lived PostgreSQL connections for durable investigation case records."""

    def __init__(self, database_url: str, *, connect_timeout: int = 5) -> None:
        if not database_url or not database_url.startswith(("postgresql://", "postgres://")):
            raise ValueError("A PostgreSQL connection URL is required for investigation cases.")
        self.database_url = database_url
        self.connect_timeout = connect_timeout

    @contextmanager
    def _connect(self) -> Iterator[psycopg.Connection]:
        connection = psycopg.connect(
            self.database_url,
            connect_timeout=self.connect_timeout,
            row_factory=dict_row,
        )
        try:
            yield connection
            connection.commit()
        except BaseException:
            connection.rollback()
            raise
        finally:
            connection.close()

    def initialise(self) -> None:
        """Create the case schema idempotently; no user-supplied DDL is executed."""
        with self._connect() as connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS investigation_cases (
                    id UUID PRIMARY KEY,
                    case_number VARCHAR(32) NOT NULL UNIQUE,
                    title VARCHAR(160) NOT NULL,
                    description TEXT NOT NULL,
                    region VARCHAR(80) NOT NULL,
                    market VARCHAR(120) NOT NULL,
                    commodity VARCHAR(80) NOT NULL,
                    status VARCHAR(20) NOT NULL DEFAULT 'open'
                        CHECK (status IN ('open', 'investigating', 'monitoring', 'resolved', 'closed')),
                    severity VARCHAR(20) NOT NULL DEFAULT 'moderate'
                        CHECK (severity IN ('low', 'moderate', 'high', 'critical')),
                    due_date DATE,
                    linked_observation_id BIGINT,
                    created_by_username VARCHAR(50) NOT NULL,
                    assigned_to_username VARCHAR(50),
                    version INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1),
                    created_at TIMESTAMPTZ NOT NULL,
                    updated_at TIMESTAMPTZ NOT NULL,
                    closed_at TIMESTAMPTZ
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS investigation_case_events (
                    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                    case_id UUID NOT NULL REFERENCES investigation_cases(id) ON DELETE CASCADE,
                    actor_username VARCHAR(50) NOT NULL,
                    event_type VARCHAR(32) NOT NULL
                        CHECK (event_type IN ('created', 'updated', 'status_changed', 'assignment_changed', 'note_added')),
                    body TEXT NOT NULL,
                    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
                    created_at TIMESTAMPTZ NOT NULL
                )
                """
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_investigation_cases_status_updated "
                "ON investigation_cases(status, updated_at DESC)"
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_investigation_cases_region_commodity "
                "ON investigation_cases(region, commodity)"
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_investigation_cases_creator "
                "ON investigation_cases(created_by_username, updated_at DESC)"
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_investigation_cases_assignee "
                "ON investigation_cases(assigned_to_username, updated_at DESC)"
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_case_events_case_created "
                "ON investigation_case_events(case_id, created_at, id)"
            )

    def ping(self) -> bool:
        with self._connect() as connection:
            connection.execute("SELECT 1").fetchone()
        return True

    @staticmethod
    def _serialise(row: dict[str, Any] | None) -> dict[str, Any] | None:
        if row is None:
            return None
        item = dict(row)
        item["id"] = str(item["id"])
        for key in ("created_at", "updated_at", "closed_at"):
            if item.get(key) is not None:
                item[key] = item[key].isoformat()
        if item.get("due_date") is not None:
            item["due_date"] = item["due_date"].isoformat()
        return item

    @staticmethod
    def _append_event(
        connection: psycopg.Connection,
        case_id: UUID,
        actor: str,
        event_type: str,
        body: str,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        connection.execute(
            """
            INSERT INTO investigation_case_events
                (case_id, actor_username, event_type, body, metadata, created_at)
            VALUES (%s, %s, %s, %s, %s::jsonb, %s)
            """,
            (
                case_id, actor, event_type, body[:4000],
                json.dumps(metadata or {}, separators=(",", ":")),
                datetime.now(timezone.utc),
            ),
        )

    def create_case(
        self,
        payload: dict[str, Any],
        *,
        created_by: str,
        assigned_to: str | None = None,
    ) -> dict[str, Any]:
        case_id = uuid4()
        case_number = f"FAREN-{datetime.now(timezone.utc):%Y}-{case_id.hex[:8].upper()}"
        now = datetime.now(timezone.utc)
        with self._connect() as connection:
            row = connection.execute(
                """
                INSERT INTO investigation_cases (
                    id, case_number, title, description, region, market, commodity,
                    status, severity, due_date, linked_observation_id,
                    created_by_username, assigned_to_username, version, created_at, updated_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, 'open', %s, %s, %s, %s, %s, 1, %s, %s)
                RETURNING *
                """,
                (
                    case_id, case_number, payload["title"], payload["description"],
                    payload["region"], payload["market"], payload["commodity"],
                    payload["severity"], payload.get("due_date"),
                    payload.get("linked_observation_id"), created_by, assigned_to, now, now,
                ),
            ).fetchone()
            self._append_event(
                connection, case_id, created_by, "created",
                f"Case {case_number} created.",
                {"severity": payload["severity"], "assigned_to": assigned_to},
            )
        result = self._serialise(row)
        if result is None:
            raise RuntimeError("The investigation case was saved but could not be read back.")
        return result

    def get_case(self, case_id: UUID | str) -> dict[str, Any] | None:
        identifier = UUID(str(case_id))
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM investigation_cases WHERE id = %s",
                (identifier,),
            ).fetchone()
        return self._serialise(row)

    def list_cases(
        self,
        *,
        status: str | None = None,
        region: str | None = None,
        commodity: str | None = None,
        q: str | None = None,
        visible_to: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict[str, Any]:
        if not 1 <= limit <= 200 or offset < 0:
            raise ValueError("Invalid investigation case page.")
        clauses: list[str] = []
        parameters: list[Any] = []
        if status:
            clauses.append("status = %s")
            parameters.append(status)
        if region:
            clauses.append("region = %s")
            parameters.append(region)
        if commodity:
            clauses.append("commodity = %s")
            parameters.append(commodity)
        term = (q or "").strip()
        if term:
            clauses.append(
                "(case_number ILIKE %s OR title ILIKE %s OR description ILIKE %s "
                "OR region ILIKE %s OR market ILIKE %s OR commodity ILIKE %s)"
            )
            parameters.extend([f"%{term}%"] * 6)
        if visible_to:
            clauses.append("(created_by_username = %s OR assigned_to_username = %s)")
            parameters.extend([visible_to, visible_to])
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        with self._connect() as connection:
            total_row = connection.execute(
                "SELECT COUNT(*) AS total FROM investigation_cases" + where,
                parameters,
            ).fetchone()
            rows = connection.execute(
                "SELECT * FROM investigation_cases" + where
                + " ORDER BY updated_at DESC, created_at DESC LIMIT %s OFFSET %s",
                [*parameters, limit, offset],
            ).fetchall()
        return {
            "items": [self._serialise(row) for row in rows],
            "total_count": int(total_row["total"]),
            "limit": limit,
            "offset": offset,
            "has_more": offset + len(rows) < int(total_row["total"]),
        }

    def update_case(
        self,
        case_id: UUID | str,
        updates: dict[str, Any],
        *,
        actor: str,
        expected_version: int,
    ) -> dict[str, Any] | None:
        identifier = UUID(str(case_id))
        allowed_columns = {
            "title": "title",
            "description": "description",
            "region": "region",
            "market": "market",
            "commodity": "commodity",
            "severity": "severity",
            "status": "status",
            "due_date": "due_date",
            "linked_observation_id": "linked_observation_id",
            "assigned_to": "assigned_to_username",
        }
        fields = [(allowed_columns[key], value) for key, value in updates.items() if key in allowed_columns]
        if not fields:
            raise ValueError("At least one case field must be supplied.")
        with self._connect() as connection:
            current = connection.execute(
                "SELECT * FROM investigation_cases WHERE id = %s FOR UPDATE",
                (identifier,),
            ).fetchone()
            if current is None:
                return None
            if int(current["version"]) != expected_version:
                raise ConcurrentCaseUpdate("This case has changed since it was loaded. Refresh it and try again.")
            assignments = [f"{column} = %s" for column, _ in fields]
            values = [value for _, value in fields]
            if "status" in updates:
                assignments.append(
                    "closed_at = CASE WHEN %s IN ('resolved', 'closed') "
                    "THEN COALESCE(closed_at, %s) ELSE NULL END"
                )
                now = datetime.now(timezone.utc)
                values.extend([updates["status"], now])
            assignments.extend(["updated_at = %s", "version = version + 1"])
            values.extend([datetime.now(timezone.utc), identifier])
            row = connection.execute(
                "UPDATE investigation_cases SET " + ", ".join(assignments)
                + " WHERE id = %s RETURNING *",
                values,
            ).fetchone()
            if "status" in updates and updates["status"] != current["status"]:
                event_type = "status_changed"
                body = f"Status changed from {current['status']} to {updates['status']}."
            elif "assigned_to" in updates and updates["assigned_to"] != current["assigned_to_username"]:
                event_type = "assignment_changed"
                destination = updates["assigned_to"] or "unassigned"
                body = f"Case assignment changed to {destination}."
            else:
                event_type = "updated"
                body = "Case details updated."
            self._append_event(
                connection, identifier, actor, event_type, body,
                {"changed_fields": sorted(updates.keys())},
            )
        return self._serialise(row)

    def add_note(self, case_id: UUID | str, body: str, *, actor: str) -> dict[str, Any]:
        identifier = UUID(str(case_id))
        now = datetime.now(timezone.utc)
        with self._connect() as connection:
            exists = connection.execute(
                "SELECT id FROM investigation_cases WHERE id = %s FOR UPDATE",
                (identifier,),
            ).fetchone()
            if exists is None:
                raise KeyError("Investigation case not found.")
            row = connection.execute(
                """
                INSERT INTO investigation_case_events
                    (case_id, actor_username, event_type, body, metadata, created_at)
                VALUES (%s, %s, 'note_added', %s, '{}'::jsonb, %s)
                RETURNING id, case_id, actor_username, event_type, body, metadata, created_at
                """,
                (identifier, actor, body.strip(), now),
            ).fetchone()
            connection.execute(
                "UPDATE investigation_cases SET updated_at = %s, version = version + 1 WHERE id = %s",
                (now, identifier),
            )
        return self._serialise_event(row)

    def list_events(self, case_id: UUID | str, *, limit: int = 200) -> list[dict[str, Any]]:
        identifier = UUID(str(case_id))
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT id, case_id, actor_username, event_type, body, metadata, created_at
                FROM investigation_case_events
                WHERE case_id = %s
                ORDER BY created_at, id
                LIMIT %s
                """,
                (identifier, limit),
            ).fetchall()
        return [self._serialise_event(row) for row in rows]

    @staticmethod
    def _serialise_event(row: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": int(row["id"]),
            "case_id": str(row["case_id"]),
            "actor_username": str(row["actor_username"]),
            "event_type": str(row["event_type"]),
            "body": str(row["body"]),
            "metadata": row["metadata"] if isinstance(row["metadata"], dict) else {},
            "created_at": row["created_at"].isoformat(),
        }
