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
