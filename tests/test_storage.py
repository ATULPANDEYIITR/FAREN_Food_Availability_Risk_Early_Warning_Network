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
