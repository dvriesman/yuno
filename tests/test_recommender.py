"""Stretch Goal 1 — recommendation engine tests."""

from __future__ import annotations

import pytest

from routing_analyzer.recommender import RoutingRecommender
from routing_analyzer.schema import validate_config
from tests.conftest import build_df, make_txn


def _two_segment_df():
    """Two segments, each with a clear best processor (>= min_sample).

    Nigeria/Card:        PanAfrica 9/10 (0.90) beats Flare Pay 6/10 (0.60)
    Kenya/Mobile Money:  Kola Pay 10/10 (1.00) beats Processor A 7/10 (0.70)
    """
    r = []
    r += [make_txn("Nigeria", "Card", "PanAfrica Gateway", 100, "approved")] * 9
    r += [make_txn("Nigeria", "Card", "PanAfrica Gateway", 100, "declined")] * 1
    r += [make_txn("Nigeria", "Card", "Flare Pay", 100, "approved")] * 6
    r += [make_txn("Nigeria", "Card", "Flare Pay", 100, "declined")] * 4
    r += [make_txn("Kenya", "Mobile Money", "Kola Pay", 50, "approved")] * 10
    r += [make_txn("Kenya", "Mobile Money", "Processor A", 50, "approved")] * 7
    r += [make_txn("Kenya", "Mobile Money", "Processor A", 50, "declined")] * 3
    return build_df(r)


def test_build_config_picks_best_per_segment():
    rec = RoutingRecommender(_two_segment_df())
    config, rationale = rec.build_config(min_sample=5)

    routes = {
        (ru["if"]["country"], ru["if"]["payment_method"]): ru["route_to"]
        for ru in config["rules"]
    }
    assert routes[("Nigeria", "Card")] == "PanAfrica Gateway"
    assert routes[("Kenya", "Mobile Money")] == "Kola Pay"

    # config it produces is valid input to the simulator/validate_config
    cleaned, errs = validate_config(config)
    assert not errs
    assert len(cleaned["rules"]) == 2
    assert len(rationale) == 2


def test_fallback_is_next_eligible_processor():
    rec = RoutingRecommender(_two_segment_df())
    config, _ = rec.build_config(min_sample=5, include_fallback=True)
    ng = next(r for r in config["rules"] if r["if"]["country"] == "Nigeria")
    assert ng["route_to"] == "PanAfrica Gateway"
    assert ng["fallback"] == ["Flare Pay"]  # the only other eligible processor


def test_include_fallback_false_omits_fallback():
    rec = RoutingRecommender(_two_segment_df())
    config, _ = rec.build_config(min_sample=5, include_fallback=False)
    assert all("fallback" not in r for r in config["rules"])


def test_recommend_quantifies_improvement():
    rec = RoutingRecommender(_two_segment_df())
    out = rec.recommend(min_sample=5, include_fallback=False)
    imp = out["expected_improvement"]
    # Recommending the best processor everywhere can only help or stay flat.
    assert imp["delta"]["auth_rate_change"] >= 0
    assert imp["verdict"] in {"improvement", "neutral"}
    assert imp["simulated"]["simulated_auth_rate"] >= imp["actual"]["auth_rate"]


def test_low_confidence_segments_surfaced():
    rec = RoutingRecommender(_two_segment_df())
    # absurd floor -> nothing eligible -> every segment low-confidence
    out = rec.recommend(min_sample=100000)
    assert len(out["low_confidence_segments"]) == 2
