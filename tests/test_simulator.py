"""CR2 simulator tests — counterfactual probability math & before/after."""

from __future__ import annotations

import pytest

from routing_analyzer.schema import validate_config
from routing_analyzer.simulator import RoutingSimulator
from tests.conftest import build_df, make_txn


def _seg_df():
    """Nigeria/Card with two processors of known historical rates.

    Flare Pay: 6 approved / 10  -> 0.60
    PanAfrica: 9 approved / 10  -> 0.90
    """
    records = []
    records += [make_txn("Nigeria", "Card", "Flare Pay", 100, "approved")] * 6
    records += [make_txn("Nigeria", "Card", "Flare Pay", 100, "declined")] * 4
    records += [make_txn("Nigeria", "Card", "PanAfrica Gateway", 100, "approved")] * 9
    records += [make_txn("Nigeria", "Card", "PanAfrica Gateway", 100, "declined")] * 1
    return build_df(records)


def test_first_match_wins_and_rate_lookup():
    df = _seg_df()
    sim = RoutingSimulator(df)
    # Route everything to PanAfrica (hist rate 0.90).
    config, errs = validate_config(
        {
            "name": "all to panafrica",
            "rules": [
                {"if": {"country": "Nigeria", "payment_method": "Card"},
                 "route_to": "PanAfrica Gateway"}
            ],
        }
    )
    assert not errs
    est = sim.estimate(config)
    # 20 txns each at p=0.90 -> 18 expected approvals.
    assert est["expected_approvals"] == pytest.approx(18.0)
    assert est["simulated_auth_rate"] == pytest.approx(0.90)
    assert est["cold_start_transactions"] == 0


def test_fallback_chain_probability():
    df = _seg_df()
    sim = RoutingSimulator(df)
    # primary Flare Pay (0.60) fallback PanAfrica (0.90):
    # combined = 0.60 + 0.40*0.90 = 0.96
    config, _ = validate_config(
        {
            "name": "flare then panafrica",
            "rules": [
                {"if": {"country": "Nigeria", "payment_method": "Card"},
                 "route_to": "Flare Pay", "fallback": ["PanAfrica Gateway"]}
            ],
        }
    )
    est = sim.estimate(config)
    assert est["simulated_auth_rate"] == pytest.approx(0.96)


def test_cold_start_flagged_and_uses_segment_rate():
    df = _seg_df()  # segment blended rate = 15/20 = 0.75
    sim = RoutingSimulator(df)
    config, _ = validate_config(
        {
            "name": "unknown processor",
            "rules": [
                {"if": {"country": "Nigeria", "payment_method": "Card"},
                 "route_to": "Brand New Processor"}
            ],
        }
    )
    est = sim.estimate(config)
    assert est["cold_start_transactions"] == 20
    # falls back to the 0.75 segment blended rate
    assert est["simulated_auth_rate"] == pytest.approx(0.75)


def test_compare_reports_improvement():
    df = _seg_df()  # actual blended = 0.75
    sim = RoutingSimulator(df)
    config, _ = validate_config(
        {
            "name": "route to best",
            "rules": [
                {"if": {"country": "Nigeria", "payment_method": "Card"},
                 "route_to": "PanAfrica Gateway"}
            ],
        }
    )
    cmp = sim.compare(config)
    assert cmp["actual"]["auth_rate"] == pytest.approx(0.75)
    assert cmp["simulated"]["simulated_auth_rate"] == pytest.approx(0.90)
    assert cmp["delta"]["auth_rate_change"] == pytest.approx(0.15)
    assert cmp["verdict"] == "improvement"
    assert cmp["delta"]["approved_count_change"] == pytest.approx(3.0)  # 18 - 15


def test_compare_reports_degradation():
    df = _seg_df()
    sim = RoutingSimulator(df)
    config, _ = validate_config(
        {
            "name": "route to worse",
            "rules": [
                {"if": {"country": "Nigeria", "payment_method": "Card"},
                 "route_to": "Flare Pay"}
            ],
        }
    )
    cmp = sim.compare(config)
    assert cmp["verdict"] == "degradation"
    assert cmp["delta"]["auth_rate_change"] < 0


def test_unmatched_transactions_keep_actual_processor():
    df = _seg_df()
    sim = RoutingSimulator(df)
    # Rule targets a different segment; nothing matches, no default -> unchanged.
    config, _ = validate_config(
        {
            "name": "noop",
            "rules": [
                {"if": {"country": "Ghana", "payment_method": "Card"},
                 "route_to": "PanAfrica Gateway"}
            ],
            "default_processor": None,
        }
    )
    cmp = sim.compare(config)
    # simulated should equal actual since every txn stays on its real processor
    assert cmp["delta"]["auth_rate_change"] == pytest.approx(0.0, abs=1e-9)
