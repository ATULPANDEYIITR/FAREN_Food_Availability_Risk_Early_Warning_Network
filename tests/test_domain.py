from faren.domain import RISK_WEIGHTS, assess_risk


def observation(**overrides):
    values = {"stock_days": 30, "price_change_pct": 0, "lead_time_days": 0, "supply_coverage_pct": 100, "demand_pressure_pct": 0}
    values.update(overrides)
    return values


def test_weights_sum_to_one():
    assert sum(RISK_WEIGHTS.values()) == 1.0


def test_baseline_inputs_produce_low_risk():
    result = assess_risk(observation())
    assert result["risk_score"] == 0
    assert result["risk_level"] == "Low"
    assert result["recommendations"]


def test_maximum_pressure_produces_critical_risk():
    result = assess_risk(observation(stock_days=0, price_change_pct=30, lead_time_days=21, supply_coverage_pct=0, demand_pressure_pct=100))
    assert result["risk_score"] == 100
    assert result["risk_level"] == "Critical"
    assert all(part["score"] == 100 for part in result["risk_components"].values())


def test_price_decrease_does_not_increase_shortage_risk():
    result = assess_risk(observation(price_change_pct=-18))
    assert result["risk_components"]["price_shock"]["score"] == 0


def test_each_component_is_bounded_and_explained():
    result = assess_risk(observation(stock_days=2, price_change_pct=55, lead_time_days=45, supply_coverage_pct=35, demand_pressure_pct=150))
    assert 0 <= result["risk_score"] <= 100
    assert set(result["risk_components"]) == set(RISK_WEIGHTS)
    assert all(0 <= item["score"] <= 100 for item in result["risk_components"].values())
    assert all(item["weight"] == RISK_WEIGHTS[name] for name, item in result["risk_components"].items())


def test_severity_thresholds_are_stable():
    cases = [
        (observation(stock_days=21), "Low"),
        (observation(stock_days=0), "Moderate"),
        (observation(stock_days=0, supply_coverage_pct=0), "High"),
        (observation(stock_days=0, supply_coverage_pct=0, price_change_pct=30), "Critical"),
    ]
    for values, expected in cases:
        assert assess_risk(values)["risk_level"] == expected
