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


def test_observation_api_paginates_and_searches_across_fields(tmp_path):
    client = make_client(tmp_path, demo_data=False)
    for index in range(3):
        payload = valid_payload() | {"market": f"Aster Hub {index}"}
        assert client.post("/api/v1/observations", json=payload).status_code == 201

    first = client.get("/api/v1/observations?q=aster&limit=2&offset=0").json()
    second = client.get("/api/v1/observations?q=ASTER&limit=2&offset=2").json()
    assert first["count"] == 2
    assert first["total_count"] == 3
    assert first["has_more"] is True
    assert second["count"] == 1
    assert second["total_count"] == 3
    assert second["has_more"] is False
    assert first["items"][0]["id"] > first["items"][1]["id"]


def test_health_provenance_counts_are_exact_and_options_are_distinct(tmp_path):
    client = make_client(tmp_path)
    health = client.get("/api/v1/health").json()
    options = client.get("/api/v1/options").json()
    assert health["source_counts"] == {"synthetic": 9}
    assert health["observation_count"] == 9
    assert options["regions"] == sorted(set(options["regions"]))
    assert options["commodities"] == sorted(set(options["commodities"]))


def test_validation_error_does_not_echo_submitted_values(tmp_path):
    client = make_client(tmp_path, demo_data=False)
    response = client.post("/api/v1/observations", json=valid_payload() | {"stock_days": -1})
    assert response.status_code == 422
    assert all("input" not in error for error in response.json()["errors"])
    assert all("ctx" not in error for error in response.json()["errors"])


def test_summary_and_trend_filters_accept_search_terms(tmp_path):
    client = make_client(tmp_path, demo_data=False)
    client.post("/api/v1/observations", json=valid_payload())
    summary = client.get("/api/v1/summary?q=aster").json()
    trends = client.get("/api/v1/analytics/trends?q=aster").json()
    assert summary["observation_count"] == 1
    assert summary["analyzed_observation_count"] == 1
    assert summary["analysis_truncated"] is False
    assert trends["total_observation_count"] == 1
    assert trends["analysis_truncated"] is False


def test_dashboard_includes_search_and_pagination_controls(tmp_path):
    client = make_client(tmp_path)
    page = client.get("/").text
    script = client.get("/assets/app.js").text
    assert 'id="observation-search"' in page
    assert 'id="previous-page"' in page
    assert 'id="next-page"' in page
    assert "observations.total_count" in script


def test_summary_provenance_mode_respects_current_search_filter(tmp_path):
    client = make_client(tmp_path, demo_data=True)
    client.post("/api/v1/observations", json=valid_payload())
    filtered = client.get("/api/v1/summary?q=Local%20operations%20desk").json()
    unfiltered = client.get("/api/v1/summary").json()
    assert filtered["data_mode"] == "operator-submitted"
    assert unfiltered["data_mode"] == "mixed"


def test_dashboard_asset_allowlist_returns_correct_media_types_and_rejects_unknown_files(tmp_path):
    client = make_client(tmp_path)
    script = client.get("/assets/app.js")
    stylesheet = client.get("/assets/app.css")
    rejected = client.get("/assets/secret.txt")
    assert script.status_code == 200
    assert "javascript" in script.headers["content-type"]
    assert "function localDateTimeValue(date = new Date())" in script.text
    assert stylesheet.status_code == 200
    assert "text/css" in stylesheet.headers["content-type"]
    assert rejected.status_code == 404


def make_auth_client(tmp_path):
    settings = Settings(
        database_path=tmp_path / "auth.sqlite3", demo_data_enabled=False,
        auth_enabled=True, bootstrap_admin_username="initial-admin",
        bootstrap_admin_password="Unique_Secret_987654321", cookie_secure=False, session_hours=8,
    )
    return TestClient(create_app(settings=settings))


def login(client, username="initial-admin", password="Unique_Secret_987654321"):
    return client.post("/api/v1/auth/login", json={"username": username, "password": password})


def test_authentication_requires_login_and_uses_http_only_session_cookie(tmp_path):
    client = make_auth_client(tmp_path)
    assert client.get("/api/v1/auth/me").json()["authenticated"] is False
    assert client.get("/api/v1/observations").status_code == 401
    response = login(client)
    assert response.status_code == 200
    assert response.json()["user"]["role"] == "admin"
    assert "httponly" in response.headers["set-cookie"].lower()
    assert client.get("/api/v1/auth/me").json()["authenticated"] is True
    assert client.get("/api/v1/observations").status_code == 200


def test_csrf_is_required_for_mutations_and_logout_revokes_session(tmp_path):
    client = make_auth_client(tmp_path)
    login(client)
    csrf = client.cookies.get("faren_csrf")
    assert client.post("/api/v1/observations", json=valid_payload()).status_code == 403
    created = client.post("/api/v1/observations", json=valid_payload(), headers={"X-CSRF-Token": csrf})
    assert created.status_code == 201
    assert client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": csrf}).status_code == 200
    assert client.get("/api/v1/observations").status_code == 401


def test_viewer_can_read_but_cannot_create_observations(tmp_path):
    client = make_auth_client(tmp_path)
    login(client)
    csrf = client.cookies.get("faren_csrf")
    created = client.post(
        "/api/v1/auth/users",
        json={"username": "read.only", "password": "Another_Unique_987654", "role": "viewer"},
        headers={"X-CSRF-Token": csrf},
    )
    assert created.status_code == 201
    client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": csrf})
    assert login(client, "read.only", "Another_Unique_987654").status_code == 200
    viewer_csrf = client.cookies.get("faren_csrf")
    assert client.get("/api/v1/summary").status_code == 200
    assert client.post("/api/v1/observations", json=valid_payload(), headers={"X-CSRF-Token": viewer_csrf}).status_code == 403
    assert client.get("/api/v1/auth/users").status_code == 403


def test_admin_cannot_deactivate_the_last_active_administrator(tmp_path):
    client = make_auth_client(tmp_path)
    login(client)
    csrf = client.cookies.get("faren_csrf")
    user = client.get("/api/v1/auth/users").json()["items"][0]
    response = client.patch(
        f"/api/v1/auth/users/{user['id']}/status", json={"active": False},
        headers={"X-CSRF-Token": csrf},
    )
    assert response.status_code == 409
    assert "last active administrator" in response.json()["detail"]


def test_login_failures_are_rate_limited(tmp_path):
    client = make_auth_client(tmp_path)
    for _ in range(5):
        response = login(client, password="incorrect-password")
    assert response.status_code == 429
    assert login(client, password="Unique_Secret_987654321").status_code == 429


def make_auth_client(tmp_path):
    settings = Settings(
        database_path=tmp_path / "auth.sqlite3", demo_data_enabled=False,
        auth_enabled=True, bootstrap_admin_username="initial-admin",
        bootstrap_admin_password="Unique_Secret_987654321", cookie_secure=False, session_hours=8,
    )
    return TestClient(create_app(settings=settings))


def login(client, username="initial-admin", password="Unique_Secret_987654321"):
    return client.post("/api/v1/auth/login", json={"username": username, "password": password})


def test_authentication_requires_login_and_uses_http_only_session_cookie(tmp_path):
    client = make_auth_client(tmp_path)
    assert client.get("/api/v1/auth/me").json()["authenticated"] is False
    assert client.get("/api/v1/observations").status_code == 401
    response = login(client)
    assert response.status_code == 200
    assert response.json()["user"]["role"] == "admin"
    assert "httponly" in response.headers["set-cookie"].lower()
    assert client.get("/api/v1/auth/me").json()["authenticated"] is True
    assert client.get("/api/v1/observations").status_code == 200


def test_csrf_is_required_for_mutations_and_logout_revokes_session(tmp_path):
    client = make_auth_client(tmp_path)
    login(client)
    csrf = client.cookies.get("faren_csrf")
    assert client.post("/api/v1/observations", json=valid_payload()).status_code == 403
    created = client.post("/api/v1/observations", json=valid_payload(), headers={"X-CSRF-Token": csrf})
    assert created.status_code == 201
    assert client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": csrf}).status_code == 200
    assert client.get("/api/v1/observations").status_code == 401


def test_viewer_can_read_but_cannot_create_observations(tmp_path):
    client = make_auth_client(tmp_path)
    login(client)
    csrf = client.cookies.get("faren_csrf")
    created = client.post(
        "/api/v1/auth/users",
        json={"username": "read.only", "password": "Another_Unique_987654", "role": "viewer"},
        headers={"X-CSRF-Token": csrf},
    )
    assert created.status_code == 201
    client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": csrf})
    assert login(client, "read.only", "Another_Unique_987654").status_code == 200
    viewer_csrf = client.cookies.get("faren_csrf")
    assert client.get("/api/v1/summary").status_code == 200
    assert client.post("/api/v1/observations", json=valid_payload(), headers={"X-CSRF-Token": viewer_csrf}).status_code == 403
    assert client.get("/api/v1/auth/users").status_code == 403


def test_admin_cannot_deactivate_the_last_active_administrator(tmp_path):
    client = make_auth_client(tmp_path)
    login(client)
    csrf = client.cookies.get("faren_csrf")
    user = client.get("/api/v1/auth/users").json()["items"][0]
    response = client.patch(
        f"/api/v1/auth/users/{user['id']}/status", json={"active": False},
        headers={"X-CSRF-Token": csrf},
    )
    assert response.status_code == 409
    assert "last active administrator" in response.json()["detail"]


def test_login_failures_are_rate_limited(tmp_path):
    client = make_auth_client(tmp_path)
    for _ in range(5):
        response = login(client, password="incorrect-password")
    assert response.status_code == 429
    assert login(client, password="Unique_Secret_987654321").status_code == 429


def test_dashboard_contains_login_password_and_administration_controls(tmp_path):
    client = make_client(tmp_path)
    page = client.get("/").text
    script = client.get("/assets/app.js").text
    assert 'id="login-dialog"' in page
    assert 'id="password-dialog"' in page
    assert 'id="admin-password-dialog"' in page
    assert 'id="administration"' in page
    assert 'id="auth-action"' in page
    assert "X-CSRF-Token" in script
    assert 'request("/auth/password"' in script
    assert '"/auth/users/" + state.resetPasswordUserId + "/password"' in script
    assert "loadAdministration" in script


def test_user_can_change_password_and_old_sessions_are_revoked(tmp_path):
    client = make_auth_client(tmp_path)
    login(client)
    csrf = client.cookies.get("faren_csrf")
    response = client.post(
        "/api/v1/auth/password",
        json={"current_password": "Unique_Secret_987654321", "new_password": "New_Unique_Secret_1234567"},
        headers={"X-CSRF-Token": csrf},
    )
    assert response.status_code == 200
    assert response.json()["authenticated"] is False
    assert client.get("/api/v1/observations").status_code == 401
    assert login(client).status_code == 401
    assert login(client, password="New_Unique_Secret_1234567").status_code == 200


def test_admin_can_reset_another_users_password_and_revoke_sessions(tmp_path):
    client = make_auth_client(tmp_path)
    login(client)
    csrf = client.cookies.get("faren_csrf")
    created = client.post(
        "/api/v1/auth/users",
        json={"username": "field.operator", "password": "Old_Account_Password_123", "role": "operator"},
        headers={"X-CSRF-Token": csrf},
    )
    user_id = created.json()["id"]
    response = client.post(
        f"/api/v1/auth/users/{user_id}/password",
        json={"new_password": "Reset_Account_Password_456"},
        headers={"X-CSRF-Token": csrf},
    )
    assert response.status_code == 200
    client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": csrf})
    assert login(client, "field.operator", "Old_Account_Password_123").status_code == 401
    assert login(client, "field.operator", "Reset_Account_Password_456").status_code == 200


def test_password_change_and_reset_reject_common_or_padded_passwords(tmp_path):
    client = make_auth_client(tmp_path)
    login(client)
    csrf = client.cookies.get("faren_csrf")
    common = client.post(
        "/api/v1/auth/password",
        json={"current_password": "Unique_Secret_987654321", "new_password": "password12345"},
        headers={"X-CSRF-Token": csrf},
    )
    padded = client.post(
        "/api/v1/auth/password",
        json={"current_password": "Unique_Secret_987654321", "new_password": " A_unique_password_123 "},
        headers={"X-CSRF-Token": csrf},
    )
    assert common.status_code == 422
    assert padded.status_code == 422


def test_authentication_enabled_without_bootstrap_account_fails_closed(tmp_path):
    settings = Settings(
        database_path=tmp_path / "empty-auth.sqlite3",
        demo_data_enabled=False,
        auth_enabled=True,
        bootstrap_admin_username=None,
        bootstrap_admin_password=None,
    )
    import pytest
    with pytest.raises(RuntimeError, match="authentication is enabled"):
        create_app(settings=settings)


def test_login_unknown_and_wrong_password_use_same_generic_error(tmp_path):
    client = make_auth_client(tmp_path)
    known = login(client, password="incorrect-password")
    unknown = login(client, username="missing-user", password="incorrect-password")
    assert known.status_code == unknown.status_code == 401
    assert known.json()["detail"] == unknown.json()["detail"] == "Invalid username or password."
