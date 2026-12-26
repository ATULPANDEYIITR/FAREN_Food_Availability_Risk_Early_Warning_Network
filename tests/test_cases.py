"""PostgreSQL-backed investigation case and API permission tests."""

from __future__ import annotations

import os
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from faren.api import create_app
from faren.cases import ConcurrentCaseUpdate, PostgresCaseStore
from faren.config import Settings


POSTGRES_URL = os.getenv("FAREN_TEST_POSTGRES_URL")
pytestmark = pytest.mark.skipif(not POSTGRES_URL, reason="FAREN_TEST_POSTGRES_URL is not configured")


def case_payload(suffix: str = "unit") -> dict:
    return {
        "title": f"Rice availability review {suffix}",
        "description": "Review a reported decline in stock coverage and confirm the source evidence.",
        "region": "North Zone",
        "market": "Aster Wholesale Hub",
        "commodity": "Rice",
        "severity": "high",
        "due_date": None,
        "linked_observation_id": None,
    }


def test_postgres_case_lifecycle_records_events_and_rejects_stale_updates():
    store = PostgresCaseStore(POSTGRES_URL)
    store.initialise()
    creator = "store_" + uuid4().hex[:12]
    created = store.create_case(case_payload(uuid4().hex[:6]), created_by=creator)
    assert created["case_number"].startswith("FAREN-")
    assert created["status"] == "open"
    assert created["version"] == 1

    updated = store.update_case(
        created["id"], {"status": "investigating", "severity": "critical"},
        actor=creator, expected_version=1,
    )
    assert updated["status"] == "investigating"
    assert updated["severity"] == "critical"
    assert updated["version"] == 2

    with pytest.raises(ConcurrentCaseUpdate):
        store.update_case(
            created["id"], {"status": "resolved"}, actor=creator, expected_version=1,
        )

    note = store.add_note(created["id"], "Supplier confirmation requested.", actor=creator)
    assert note["event_type"] == "note_added"
    assert store.get_case(created["id"])["version"] == 3
    events = store.list_events(created["id"])
    assert [event["event_type"] for event in events] == ["created", "status_changed", "note_added"]

    listing = store.list_cases(q=created["case_number"])
    assert listing["total_count"] == 1
    assert listing["items"][0]["id"] == created["id"]


def build_case_app(tmp_path):
    settings = Settings(
        database_path=tmp_path / "auth.sqlite3",
        demo_data_enabled=False,
        auth_enabled=True,
        bootstrap_admin_username="initial-admin",
        bootstrap_admin_password="Unique_Secret_987654321",
        cookie_secure=False,
        session_hours=8,
        cases_database_url=POSTGRES_URL,
    )
    return create_app(settings=settings)


def login(client: TestClient, username: str, password: str):
    return client.post("/api/v1/auth/login", json={"username": username, "password": password})


def test_case_access_is_enforced_by_named_user_role_and_assignment(tmp_path):
    app = build_case_app(tmp_path)
    admin = TestClient(app)
    assert login(admin, "initial-admin", "Unique_Secret_987654321").status_code == 200
    admin_csrf = admin.cookies.get("faren_csrf")

    operator_name = "op_" + uuid4().hex[:12]
    viewer_name = "vw_" + uuid4().hex[:12]
    for username, role in ((operator_name, "operator"), (viewer_name, "viewer")):
        response = admin.post(
            "/api/v1/auth/users",
            json={"username": username, "password": "Another_Unique_987654", "role": role},
            headers={"X-CSRF-Token": admin_csrf},
        )
        assert response.status_code == 201

    assigned = admin.post(
        "/api/v1/cases",
        json=case_payload(uuid4().hex[:6]) | {"assigned_to": operator_name},
        headers={"X-CSRF-Token": admin_csrf},
    )
    unassigned = admin.post(
        "/api/v1/cases",
        json=case_payload(uuid4().hex[:6]),
        headers={"X-CSRF-Token": admin_csrf},
    )
    assert assigned.status_code == 201
    assert unassigned.status_code == 201

    operator = TestClient(app)
    assert login(operator, operator_name, "Another_Unique_987654").status_code == 200
    workload = operator.get("/api/v1/cases").json()
    assert workload["total_count"] == 1
    assert workload["items"][0]["id"] == assigned.json()["id"]
    assert operator.get("/api/v1/cases/" + unassigned.json()["id"]).status_code == 404

    updated = operator.patch(
        "/api/v1/cases/" + assigned.json()["id"],
        json={"version": 1, "status": "investigating"},
        headers={"X-CSRF-Token": operator.cookies.get("faren_csrf")},
    )
    assert updated.status_code == 200
    assert updated.json()["status"] == "investigating"
    denied_assignment = operator.patch(
        "/api/v1/cases/" + assigned.json()["id"],
        json={"version": 2, "assigned_to": None},
        headers={"X-CSRF-Token": operator.cookies.get("faren_csrf")},
    )
    assert denied_assignment.status_code == 403

    viewer = TestClient(app)
    assert login(viewer, viewer_name, "Another_Unique_987654").status_code == 200
    assert viewer.get("/api/v1/cases/" + assigned.json()["id"]).status_code == 200
    denied_create = viewer.post(
        "/api/v1/cases",
        json=case_payload("viewer-denied"),
        headers={"X-CSRF-Token": viewer.cookies.get("faren_csrf")},
    )
    denied_note = viewer.post(
        "/api/v1/cases/" + assigned.json()["id"] + "/notes",
        json={"body": "Viewer must not add notes."},
        headers={"X-CSRF-Token": viewer.cookies.get("faren_csrf")},
    )
    assert denied_create.status_code == 403
    assert denied_note.status_code == 403
    health = admin.get("/api/v1/health").json()
    assert health["investigation_cases_enabled"] is True
    assert health["investigation_cases_database"] == "connected"
