from fastapi.testclient import TestClient

from faren.api import create_app
from faren.config import Settings


def make_client(tmp_path, demo_data=True):
    settings = Settings(database_path=tmp_path / "test.sqlite3", demo_data_enabled=demo_data)
    return TestClient(create_app(settings=settings))


def valid_payload():
    return {
        "region": "North Zone", "market": "Aster Hub", "commodity": "Rice",
        "observed_at": "2026-12-24T08:00:00+05:30", "stock_days": 12,
        "price_change_pct": 8.5, "lead_time_days": 9,
        "supply_coverage_pct": 82, "demand_pressure_pct": 12,
        "source_name": "Local operations desk",
    }


def test_health_and_demo_provenance(tmp_path):
    response = make_client(tmp_path).get("/api/v1/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    assert response.json()["data_mode"] == "synthetic-demo"
    assert response.json()["observation_count"] == 9


def test_summary_and_observation_listing(tmp_path):
    client = make_client(tmp_path)
    summary = client.get("/api/v1/summary")
    observations = client.get("/api/v1/observations?region=North%20Zone")
    assert summary.status_code == 200
    assert summary.json()["observation_count"] == 9
    assert summary.json()["active_alert_count"] >= 1
    assert observations.status_code == 200
    assert all(item["region"] == "North Zone" for item in observations.json()["items"])


def test_operator_observation_is_saved_and_scored(tmp_path):
    client = make_client(tmp_path, demo_data=False)
    response = client.post("/api/v1/observations", json=valid_payload())
    assert response.status_code == 201
    item = response.json()
    assert item["source_type"] == "operator"
    assert item["risk_level"] in {"Low", "Moderate", "High", "Critical"}
    assert 0 <= item["risk_score"] <= 100
    assert client.get("/api/v1/health").json()["data_mode"] == "operator-submitted"


def test_invalid_measurements_are_rejected(tmp_path):
    client = make_client(tmp_path, demo_data=False)
    payload = valid_payload() | {"stock_days": -1}
    response = client.post("/api/v1/observations", json=payload)
    assert response.status_code == 422
    assert response.json()["detail"] == "Request validation failed."
    assert client.get("/api/v1/health").json()["observation_count"] == 0


def test_unknown_fields_are_rejected(tmp_path):
    client = make_client(tmp_path, demo_data=False)
    payload = valid_payload() | {"admin": True}
    assert client.post("/api/v1/observations", json=payload).status_code == 422


def test_security_headers_and_frontend_are_served(tmp_path):
    client = make_client(tmp_path)
    response = client.get("/")
    assert response.status_code == 200
    assert "FAREN" in response.text
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert "Content-Security-Policy" in response.headers


def test_request_body_limit_is_enforced(tmp_path):
    client = make_client(tmp_path, demo_data=False)
    response = client.post("/api/v1/observations", content=b"{}", headers={"Content-Length": str(1_048_577), "Content-Type": "application/json"})
    assert response.status_code == 413



def test_dashboard_assets_are_served_and_work_with_strict_csp(tmp_path):
    client = make_client(tmp_path)
    page = client.get("/")
    script = client.get("/assets/app.js")
    stylesheet = client.get("/assets/app.css")

    assert page.status_code == script.status_code == stylesheet.status_code == 200
    assert 'style=' not in page.text
    assert 'function localDateTimeValue(date = new Date())' in script.text
    assert 'style.width' not in script.text
    assert '.chart-progress' in stylesheet.text


def test_scenario_assessment_is_explainable_and_not_persisted(tmp_path):
    client = make_client(tmp_path, demo_data=False)
    response = client.post(
        "/api/v1/scenarios/assess",
        json={
            "baseline": valid_payload(),
            "adjustments": {
                "stock_days_delta": -10,
                "supply_coverage_delta_pct": -15,
                "lead_time_delta_days": 2,
            },
        },
    )
    assert response.status_code == 200
    result = response.json()
    assert result["persisted"] is False
    assert result["risk_score_change"] > 0
    assert result["scenario"]["risk_score"] > result["baseline"]["risk_score"]
    assert "inventory" in result["component_contribution_changes"]
    assert client.get("/api/v1/health").json()["observation_count"] == 0


def test_scenario_adjustments_are_bounded(tmp_path):
    client = make_client(tmp_path, demo_data=False)
    response = client.post(
        "/api/v1/scenarios/assess",
        json={
            "baseline": valid_payload(),
            "adjustments": {"stock_days_delta": 999},
        },
    )
    assert response.status_code == 422


def test_historical_trends_support_daily_and_weekly_buckets(tmp_path):
    from datetime import datetime, timedelta, timezone

    client = make_client(tmp_path, demo_data=False)
    base = datetime.now(timezone.utc)
    for offset in range(3):
        payload = valid_payload() | {
            "observed_at": (base - timedelta(days=offset)).isoformat(),
            "stock_days": 20 - offset,
        }
        assert client.post("/api/v1/observations", json=payload).status_code == 201

    daily = client.get("/api/v1/analytics/trends?days=14&bucket=day").json()
    weekly = client.get("/api/v1/analytics/trends?days=14&bucket=week").json()
    assert daily["observation_count"] == 3
    assert daily["bucket"] == "day"
    assert len(daily["items"]) == 3
    assert weekly["bucket"] == "week"
    assert sum(item["observation_count"] for item in weekly["items"]) == 3
    assert "no future values" in daily["interpretation"]


def test_anomaly_endpoint_flags_adverse_deviation_after_minimum_history(tmp_path):
    from datetime import datetime, timedelta, timezone

    client = make_client(tmp_path, demo_data=False)
    now = datetime.now(timezone.utc)
    stock_series = [20, 21, 19, 20, 21, 2]
    for index, stock_days in enumerate(stock_series):
        payload = valid_payload() | {
            "observed_at": (now - timedelta(days=len(stock_series) - index)).isoformat(),
            "stock_days": stock_days,
        }
        assert client.post("/api/v1/observations", json=payload).status_code == 201

    result = client.get("/api/v1/analytics/anomalies").json()
    assert result["anomaly_count"] >= 1
    assert result["items"][0]["metric"] == "stock_days"
    assert result["items"][0]["review_status"] == "requires_corroboration"
    assert result["items"][0]["baseline_observations"] == 5


def test_anomaly_endpoint_reports_insufficient_history(tmp_path):
    client = make_client(tmp_path, demo_data=False)
    assert client.post("/api/v1/observations", json=valid_payload()).status_code == 201
    result = client.get("/api/v1/analytics/anomalies").json()
    assert result["anomaly_count"] == 0
    assert result["insufficient_history_count"] == 1


def test_empty_database_reports_empty_data_mode(tmp_path):
    response = make_client(tmp_path, demo_data=False).get("/api/v1/health")
    assert response.status_code == 200
    assert response.json()["observation_count"] == 0
    assert response.json()["data_mode"] == "empty"


def test_advanced_dashboard_panels_are_present(tmp_path):
    client = make_client(tmp_path)
    page = client.get("/")
    script = client.get("/assets/app.js")
    assert 'id="analytics"' in page.text
    assert 'id="history-chart"' in page.text
    assert 'id="anomaly-list"' in page.text
    assert 'id="scenario-form"' in page.text
    assert "async function submitScenario(event)" in script.text
    assert "No observations yet. Record the first locally verified supply signal." in script.text
    assert "item.source_type === \"synthetic\"" in script.text
    assert "/analytics/trends" in script.text
