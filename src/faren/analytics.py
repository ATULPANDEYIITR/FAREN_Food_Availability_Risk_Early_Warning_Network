"""Historical trend and robust anomaly analytics.

These functions describe observed records only. They do not forecast future
conditions. An anomaly is a review signal and must be independently checked.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from statistics import median
from typing import Any

from .domain import assess_risk


def _as_utc(value: Any) -> datetime:
    if isinstance(value, datetime):
        parsed = value
    else:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def build_trends(
    rows: list[dict[str, Any]],
    *,
    days: int = 30,
    bucket: str = "day",
    now: datetime | None = None,
) -> dict[str, Any]:
    """Aggregate recorded risk scores into UTC daily or weekly buckets."""
    if not 1 <= days <= 365:
        raise ValueError("days must be between 1 and 365")
    if bucket not in {"day", "week"}:
        raise ValueError("bucket must be 'day' or 'week'")
    current = _as_utc(now or datetime.now(timezone.utc))
    cutoff = current - timedelta(days=days)
    aggregates: dict[date, list[dict[str, Any]]] = defaultdict(list)
    excluded = 0
    for row in rows:
        try:
            observed_at = _as_utc(row["observed_at"])
        except (KeyError, TypeError, ValueError):
            excluded += 1
            continue
        if observed_at < cutoff or observed_at > current:
            continue
        bucket_day = observed_at.date()
        if bucket == "week":
            bucket_day -= timedelta(days=bucket_day.weekday())
        aggregates[bucket_day].append(row)

    items = []
    for period in sorted(aggregates):
        records = aggregates[period]
        assessments = [assess_risk(record) for record in records]
        scores = [assessment["risk_score"] for assessment in assessments]
        levels = [assessment["risk_level"] for assessment in assessments]
        items.append({
            "period": period.isoformat(),
            "observation_count": len(records),
            "average_risk": round(sum(scores) / len(scores), 1),
            "high_count": sum(level in {"High", "Critical"} for level in levels),
            "critical_count": levels.count("Critical"),
        })
    return {
        "days": days,
        "bucket": bucket,
        "timezone": "UTC",
        "observation_count": sum(item["observation_count"] for item in items),
        "excluded_invalid_timestamps": excluded,
        "items": items,
        "interpretation": "Historical observations only; no future values are predicted.",
    }


ANOMALY_METRICS: dict[str, dict[str, Any]] = {
    "stock_days": {"label": "Stock cover", "adverse_direction": "decrease", "minimum_change": 2.0},
    "price_change_pct": {"label": "Price movement", "adverse_direction": "increase", "minimum_change": 5.0},
    "lead_time_days": {"label": "Inbound lead time", "adverse_direction": "increase", "minimum_change": 2.0},
    "supply_coverage_pct": {"label": "Supplier coverage", "adverse_direction": "decrease", "minimum_change": 5.0},
    "demand_pressure_pct": {"label": "Demand pressure", "adverse_direction": "increase", "minimum_change": 10.0},
}


def detect_anomalies(
    rows: list[dict[str, Any]],
    *,
    baseline_window: int = 12,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Compare the latest source-specific observation with a robust baseline.

    At least five earlier observations are required for each region / market /
    commodity / source series. Future-dated and invalid timestamps are excluded.
    Median absolute deviation (MAD) is used for robust outlier screening.
    """
    if not 5 <= baseline_window <= 30:
        raise ValueError("baseline_window must be between 5 and 30")
    current_time = _as_utc(now or datetime.now(timezone.utc))
    groups: dict[tuple[str, str, str, str], list[tuple[datetime, dict[str, Any]]]] = defaultdict(list)
    excluded_invalid = 0
    excluded_future = 0
    for row in rows:
        try:
            observed_at = _as_utc(row["observed_at"])
        except (KeyError, TypeError, ValueError):
            excluded_invalid += 1
            continue
        if observed_at > current_time:
            excluded_future += 1
            continue
        key = (
            str(row.get("region", "")),
            str(row.get("market", "")),
            str(row.get("commodity", "")),
            str(row.get("source_type", "unknown")),
        )
        groups[key].append((observed_at, row))

    results: list[dict[str, Any]] = []
    insufficient = 0
    eligible = 0
    for (region, market, commodity, source_type), records in groups.items():
        records.sort(key=lambda pair: (pair[0], int(pair[1].get("id", 0))))
        if len(records) < 6:
            insufficient += 1
            continue
        eligible += 1
        latest_at, latest = records[-1]
        baseline_pairs = records[-(baseline_window + 1):-1]
        if len(baseline_pairs) < 5:
            insufficient += 1
            eligible -= 1
            continue
        for metric, definition in ANOMALY_METRICS.items():
            historical = [
                float(record[metric])
                for _, record in baseline_pairs
                if record.get(metric) is not None
            ]
            if len(historical) < 5 or latest.get(metric) is None:
                continue
            current_value = float(latest[metric])
            center = median(historical)
            mad = median([abs(value - center) for value in historical])
            direction = 1.0 if definition["adverse_direction"] == "increase" else -1.0
            adverse_change = (current_value - center) * direction
            materiality = float(definition["minimum_change"])
            if adverse_change < materiality:
                continue
            if mad > 1e-9:
                modified_z = 0.6745 * adverse_change / mad
                detected = modified_z >= 3.5
                detection_method = "median_absolute_deviation"
            else:
                modified_z = None
                detected = adverse_change >= materiality * 2.5
                detection_method = "zero_variance_materiality_guard"
            if not detected:
                continue
            results.append({
                "region": region,
                "market": market,
                "commodity": commodity,
                "source_type": source_type,
                "observation_id": latest.get("id"),
                "observed_at": latest_at.isoformat(timespec="seconds"),
                "metric": metric,
                "metric_label": definition["label"],
                "current_value": current_value,
                "baseline_median": round(center, 3),
                "adverse_change": round(adverse_change, 3),
                "modified_z_score": round(modified_z, 2) if modified_z is not None else None,
                "baseline_observations": len(historical),
                "detection_method": detection_method,
                "review_status": "requires_corroboration",
                "note": "Statistical deviation from this source-specific recent history; verify source and measurement before acting.",
            })
    results.sort(
        key=lambda item: (
            item["modified_z_score"] if item["modified_z_score"] is not None else item["adverse_change"],
            item["observed_at"],
        ),
        reverse=True,
    )
    return {
        "series_count": len(groups),
        "eligible_series_count": eligible,
        "insufficient_history_count": insufficient,
        "excluded_invalid_timestamps": excluded_invalid,
        "excluded_future_observations": excluded_future,
        "anomaly_count": len(results),
        "baseline_method": "source-specific median and median absolute deviation",
        "minimum_history": 5,
        "items": results[:100],
        "interpretation": "Anomalies are source-specific review signals, not proof of a supply disruption or future shortage.",
    }
