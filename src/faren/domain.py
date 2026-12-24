"""Explainable, deterministic food-availability risk scoring.

The score is a triage signal, not a forecast or a substitute for local
expert judgement. Component weights and thresholds are intentionally
visible so users can review and challenge the model.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

RISK_WEIGHTS: dict[str, float] = {
    "inventory": 0.30,
    "price_shock": 0.20,
    "lead_time": 0.15,
    "supplier_coverage": 0.25,
    "demand_pressure": 0.10,
}

RISK_THRESHOLDS: tuple[tuple[float, str], ...] = (
    (70.0, "Critical"),
    (50.0, "High"),
    (30.0, "Moderate"),
    (0.0, "Low"),
)


def _clamp(value: float, lower: float = 0.0, upper: float = 100.0) -> float:
    return max(lower, min(upper, value))


def _recommendations(components: Mapping[str, float]) -> list[str]:
    recommendations: list[str] = []
    if components["inventory"] >= 50:
        recommendations.append("Confirm usable stock and prioritise replenishment for this commodity.")
    if components["supplier_coverage"] >= 40:
        recommendations.append("Contact suppliers to verify fulfilment capacity and alternative routes.")
    if components["price_shock"] >= 40:
        recommendations.append("Validate the observed price movement against a second independent source.")
    if components["lead_time"] >= 45:
        recommendations.append("Review inbound shipment schedules and identify faster substitution options.")
    if components["demand_pressure"] >= 45:
        recommendations.append("Check demand assumptions and coordinate allocation with downstream buyers.")
    if not recommendations:
        recommendations.append("Continue routine monitoring and refresh the observation at the next reporting interval.")
    return recommendations[:5]


def assess_risk(observation: Mapping[str, Any]) -> dict[str, Any]:
    """Return a weighted 0-100 risk score with component-level explainability.

    Inputs are expected to have been validated by the API schema or storage
    layer. Defensive numeric conversion is retained for direct callers.
    """
    stock_days = float(observation["stock_days"])
    price_change = float(observation["price_change_pct"])
    lead_time = float(observation["lead_time_days"])
    supply_coverage = float(observation["supply_coverage_pct"])
    demand_pressure = float(observation["demand_pressure_pct"])

    components = {
        "inventory": _clamp((30.0 - stock_days) / 30.0 * 100.0),
        "price_shock": _clamp(max(0.0, price_change) / 30.0 * 100.0),
        "lead_time": _clamp(lead_time / 21.0 * 100.0),
        "supplier_coverage": _clamp(100.0 - supply_coverage),
        "demand_pressure": _clamp(max(0.0, demand_pressure) / 100.0 * 100.0),
    }
    score = round(sum(components[name] * weight for name, weight in RISK_WEIGHTS.items()), 1)
    level = next(label for threshold, label in RISK_THRESHOLDS if score >= threshold)
    breakdown = {
        name: {
            "score": round(component_score, 1),
            "weight": RISK_WEIGHTS[name],
            "contribution": round(component_score * RISK_WEIGHTS[name], 1),
        }
        for name, component_score in components.items()
    }
    return {
        "risk_score": score,
        "risk_level": level,
        "risk_components": breakdown,
        "recommendations": _recommendations(components),
    }



SCENARIO_BOUNDS: dict[str, tuple[float, float]] = {
    "stock_days": (0.0, 365.0),
    "price_change_pct": (-100.0, 1000.0),
    "lead_time_days": (0.0, 365.0),
    "supply_coverage_pct": (0.0, 100.0),
    "demand_pressure_pct": (-100.0, 500.0),
}

SCENARIO_FIELDS: dict[str, str] = {
    "stock_days_delta": "stock_days",
    "price_change_delta_pct": "price_change_pct",
    "lead_time_delta_days": "lead_time_days",
    "supply_coverage_delta_pct": "supply_coverage_pct",
    "demand_pressure_delta_pct": "demand_pressure_pct",
}


def assess_scenario(
    baseline: Mapping[str, Any],
    adjustments: Mapping[str, Any],
) -> dict[str, Any]:
    """Assess a bounded what-if scenario without persisting or forecasting it."""
    baseline_values = {field: float(baseline[field]) for field in SCENARIO_BOUNDS}
    scenario_values = dict(baseline_values)
    applied_adjustments: dict[str, float] = {}
    clipped_fields: list[str] = []
    for adjustment_field, target_field in SCENARIO_FIELDS.items():
        requested_delta = float(adjustments.get(adjustment_field, 0.0))
        lower, upper = SCENARIO_BOUNDS[target_field]
        requested_value = baseline_values[target_field] + requested_delta
        adjusted_value = _clamp(requested_value, lower, upper)
        scenario_values[target_field] = adjusted_value
        applied_adjustments[target_field] = round(adjusted_value - baseline_values[target_field], 2)
        if adjusted_value != requested_value:
            clipped_fields.append(target_field)

    baseline_assessment = assess_risk(baseline_values)
    scenario_assessment = assess_risk(scenario_values)
    component_changes = {
        key: round(
            scenario_assessment["risk_components"][key]["contribution"]
            - baseline_assessment["risk_components"][key]["contribution"],
            1,
        )
        for key in baseline_assessment["risk_components"]
    }
    return {
        "persisted": False,
        "baseline": {
            "risk_score": baseline_assessment["risk_score"],
            "risk_level": baseline_assessment["risk_level"],
            "risk_components": baseline_assessment["risk_components"],
        },
        "scenario": {
            "values": scenario_values,
            "risk_score": scenario_assessment["risk_score"],
            "risk_level": scenario_assessment["risk_level"],
            "risk_components": scenario_assessment["risk_components"],
            "recommendations": scenario_assessment["recommendations"],
        },
        "risk_score_change": round(
            scenario_assessment["risk_score"] - baseline_assessment["risk_score"], 1
        ),
        "risk_level_changed": baseline_assessment["risk_level"] != scenario_assessment["risk_level"],
        "component_contribution_changes": component_changes,
        "applied_adjustments": applied_adjustments,
        "clipped_fields": clipped_fields,
        "interpretation": "Deterministic what-if calculation using the configured heuristic weights; it is not a forecast.",
    }
