from datetime import datetime, timedelta, timezone

from faren.analytics import build_trends, detect_anomalies


def row(observed_at, **overrides):
    values = {
        "id": 1,
        "region": "North",
        "market": "Central Hub",
        "commodity": "Rice",
        "observed_at": observed_at,
        "stock_days": 20,
        "price_change_pct": 0,
        "lead_time_days": 5,
        "supply_coverage_pct": 95,
        "demand_pressure_pct": 0,
    }
    values.update(overrides)
    return values


def test_trend_buckets_are_utc_and_exclude_future_rows():
    now = datetime(2026, 12, 24, 12, tzinfo=timezone.utc)
    rows = [
        row((now - timedelta(days=1)).isoformat(), id=1),
        row((now - timedelta(days=2)).isoformat(), id=2),
        row((now + timedelta(days=1)).isoformat(), id=3),
    ]
    daily = build_trends(rows, days=7, bucket="day", now=now)
    weekly = build_trends(rows, days=7, bucket="week", now=now)
    assert daily["observation_count"] == 2
    assert len(daily["items"]) == 2
    assert weekly["observation_count"] == 2
    assert len(weekly["items"]) == 1


def test_trend_rejects_invalid_window_and_bucket():
    try:
        build_trends([], days=0)
        assert False, "Expected invalid days to fail"
    except ValueError:
        pass
    try:
        build_trends([], bucket="month")
        assert False, "Expected invalid bucket to fail"
    except ValueError:
        pass


def test_mad_anomaly_detection_needs_history_and_flags_adverse_stock_drop():
    now = datetime(2026, 12, 24, 12, tzinfo=timezone.utc)
    series = []
    for index, stock_days in enumerate([20, 21, 19, 20, 21, 2]):
        series.append(row((now - timedelta(days=5-index)).isoformat(), id=index + 1, stock_days=stock_days))
    result = detect_anomalies(series)
    assert result["anomaly_count"] == 1
    anomaly = result["items"][0]
    assert anomaly["metric"] == "stock_days"
    assert anomaly["modified_z_score"] > 3.5
    assert anomaly["detection_method"] == "median_absolute_deviation"


def test_zero_variance_baseline_uses_materiality_guard():
    now = datetime(2026, 12, 24, 12, tzinfo=timezone.utc)
    series = [
        row((now - timedelta(days=5-index)).isoformat(), id=index + 1, stock_days=20)
        for index in range(5)
    ]
    series.append(row(now.isoformat(), id=6, stock_days=10))
    result = detect_anomalies(series)
    assert any(item["metric"] == "stock_days" for item in result["items"])
    assert any(item["detection_method"] == "zero_variance_materiality_guard" for item in result["items"])


def test_anomaly_detector_does_not_flag_small_variations():
    now = datetime(2026, 12, 24, 12, tzinfo=timezone.utc)
    series = [
        row((now - timedelta(days=5-index)).isoformat(), id=index + 1, stock_days=value)
        for index, value in enumerate([20, 21, 19, 20, 21, 20])
    ]
    result = detect_anomalies(series)
    assert result["anomaly_count"] == 0


def test_anomaly_detector_excludes_future_and_invalid_timestamps():
    now = datetime(2026, 12, 24, 12, tzinfo=timezone.utc)
    rows = [
        row((now - timedelta(days=5-index)).isoformat(), id=index + 1, stock_days=value)
        for index, value in enumerate([20, 21, 19, 20, 21, 2])
    ]
    rows.append(row((now + timedelta(days=1)).isoformat(), id=7, stock_days=0))
    rows.append(row("not-a-time", id=8, stock_days=0))
    result = detect_anomalies(rows, now=now)
    assert result["excluded_future_observations"] == 1
    assert result["excluded_invalid_timestamps"] == 1
    assert result["items"][0]["observation_id"] == 6


def test_anomaly_detector_keeps_sources_in_separate_baselines():
    now = datetime(2026, 12, 24, 12, tzinfo=timezone.utc)
    operator = [
        row((now - timedelta(days=5-index)).isoformat(), id=index + 1, stock_days=value, source_type="operator")
        for index, value in enumerate([20, 21, 19, 20, 21, 2])
    ]
    synthetic = [
        row((now - timedelta(days=5-index)).isoformat(), id=index + 101, stock_days=10, source_type="synthetic")
        for index in range(6)
    ]
    result = detect_anomalies(operator + synthetic, now=now)
    assert result["series_count"] == 2
    assert result["anomaly_count"] == 1
    assert result["items"][0]["source_type"] == "operator"
