from datetime import datetime, timezone

from faren.schemas import ObservationCreate
from faren.storage import SQLiteStore


def sample_payload():
    return ObservationCreate(
        region="North Zone", market="Aster Hub", commodity="Rice",
        observed_at=datetime(2026, 12, 24, 8, 0, tzinfo=timezone.utc),
        stock_days=12, price_change_pct=8.5, lead_time_days=9,
        supply_coverage_pct=82, demand_pressure_pct=12,
        source_name="Local operations desk",
    )


def test_store_round_trips_operator_observation(tmp_path):
    store = SQLiteStore(tmp_path / "faren.sqlite3")
    store.initialise()
    created = store.create(sample_payload().model_dump())
    assert created["id"] == 1
    assert created["source_type"] == "operator"
    assert created["commodity"] == "Rice"
    assert store.list(region="North Zone")[0]["market"] == "Aster Hub"


def test_demo_seed_is_idempotent_and_explicitly_synthetic(tmp_path):
    store = SQLiteStore(tmp_path / "faren.sqlite3")
    store.initialise()
    assert store.seed_demo_data() == 9
    assert store.seed_demo_data() == 0
    assert store.count() == 9
    assert {row["source_type"] for row in store.list(limit=20)} == {"synthetic"}
    assert all("synthetic" in row["source_name"].lower() for row in store.list(limit=20))


def test_seed_does_not_mix_demo_rows_into_existing_operator_database(tmp_path):
    store = SQLiteStore(tmp_path / "faren.sqlite3")
    store.initialise()
    store.create(sample_payload().model_dump())
    assert store.seed_demo_data() == 0
    assert store.count() == 1


def test_filtered_count_search_and_offset_pagination_are_consistent(tmp_path):
    store = SQLiteStore(tmp_path / "paged.sqlite3")
    store.initialise()
    for index in range(3):
        payload = sample_payload().model_dump()
        payload["market"] = f"Aster Hub {index}"
        payload["source_name"] = "Regional operations desk"
        store.create(payload)

    first_page = store.list(q="aster", limit=2, offset=0)
    second_page = store.list(q="aster", limit=2, offset=2)
    assert len(first_page) == 2
    assert len(second_page) == 1
    assert store.count(q="ASTER") == 3
    assert store.count(region="South Zone") == 0
    assert first_page[0]["id"] > first_page[1]["id"]


def test_source_counts_and_distinct_options_are_exact(tmp_path):
    store = SQLiteStore(tmp_path / "aggregates.sqlite3")
    store.initialise()
    store.seed_demo_data()
    assert store.source_counts() == {"synthetic": 9}
    options = store.options()
    assert options["regions"] == sorted(options["regions"])
    assert "North Zone" in options["regions"]
    assert "Rice" in options["commodities"]


def test_internal_analytics_page_size_is_bounded_at_ten_thousand(tmp_path):
    store = SQLiteStore(tmp_path / "limit.sqlite3")
    store.initialise()
    assert store.list(limit=10_000) == []
    try:
        store.list(limit=10_001)
        assert False, "Expected internal page limit validation"
    except ValueError as exc:
        assert "10000" in str(exc)


def test_user_sessions_audit_lockout_and_sqlite_backup(tmp_path):
    store = SQLiteStore(tmp_path / "source.sqlite3")
    store.initialise()
    user = store.create_user("operator.one", "scrypt$opaque", "operator", "2026-12-26T10:00:00+00:00")
    assert store.count_users() == 1
    assert store.get_user_by_username("OPERATOR.ONE")["id"] == user["id"]
    store.create_session("token-hash", "csrf-hash", user["id"], "2026-12-26T10:00:00+00:00", "2026-12-26T18:00:00+00:00")
    session = store.get_session("token-hash", "2026-12-26T11:00:00+00:00")
    assert session["user"]["username"] == "operator.one"
    store.add_audit_event(user["id"], "test_event", "sample", "2026-12-26T10:00:00+00:00")
    assert store.list_audit_events()[0]["action"] == "test_event"
    principal = "principal-digest"
    assert not store.record_login_failure(principal, "2026-12-26T10:00:00+00:00", max_attempts=2)
    assert store.record_login_failure(principal, "2026-12-26T10:01:00+00:00", max_attempts=2)
    assert store.is_login_locked(principal, "2026-12-26T10:02:00+00:00")
    store.set_user_active(user["id"], False, "2026-12-26T10:03:00+00:00")
    assert store.get_session("token-hash", "2026-12-26T10:03:00+00:00") is None
    backup_path = store.backup_to(tmp_path / "backups" / "faren.sqlite3")
    backup = SQLiteStore(backup_path)
    assert backup.count_users() == 1
    assert backup.list_audit_events()[0]["action"] == "test_event"


def test_backup_refuses_to_overwrite_source_or_existing_destination(tmp_path):
    import pytest
    store = SQLiteStore(tmp_path / "source.sqlite3")
    store.initialise()
    with pytest.raises(ValueError, match="differ"):
        store.backup_to(store.database_path)
    target = tmp_path / "existing.sqlite3"
    target.write_bytes(b"existing")
    with pytest.raises(FileExistsError):
        store.backup_to(target)


def test_last_active_administrator_cannot_be_disabled_in_storage(tmp_path):
    import pytest
    store = SQLiteStore(tmp_path / "last-admin.sqlite3")
    store.initialise()
    admin = store.create_user("primary-admin", "not-used-in-this-test", "admin", "2026-12-26T10:00:00+00:00")
    with pytest.raises(ValueError, match="last active administrator"):
        store.set_user_active(admin["id"], False, "2026-12-26T10:01:00+00:00")
    assert store.count_active_admins() == 1
