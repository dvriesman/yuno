"""CR1 analyzer tests — exact arithmetic on known fixtures."""

from __future__ import annotations

import pytest

from routing_analyzer.analyzer import RoutingAnalyzer
from routing_analyzer.rates import auth_rate_by
from tests.conftest import build_df, make_txn


def test_auth_rate_excludes_pending_by_default():
    df = build_df(
        [
            make_txn("Kenya", "Mobile Money", "Kola Pay", 10, "approved"),
            make_txn("Kenya", "Mobile Money", "Kola Pay", 10, "declined"),
            make_txn("Kenya", "Mobile Money", "Kola Pay", 10, "pending"),
        ]
    )
    # 1 approved / 2 non-pending = 0.5 ; pending excluded from denominator
    overall = auth_rate_by(df).iloc[0]
    assert overall["attempts"] == 2
    assert overall["auth_rate"] == pytest.approx(0.5)

    # counting pending: 1 / 3
    with_pending = auth_rate_by(df, count_pending=True).iloc[0]
    assert with_pending["attempts"] == 3
    assert with_pending["auth_rate"] == pytest.approx(1 / 3)


def test_segment_rates_exact(hand_built_df):
    rows = {
        r["processor"]: r
        for r in RoutingAnalyzer(hand_built_df)
        .segment_breakdown()["by_country_method_processor"]
    }
    assert rows["Processor A"]["auth_rate"] == pytest.approx(0.8)
    assert rows["Flare Pay"]["auth_rate"] == pytest.approx(0.5)
    assert rows["Tiny Co"]["auth_rate"] == pytest.approx(1.0)


def test_best_processor_respects_min_sample(hand_built_df):
    """Tiny Co has 100% but only 1 sample; with floor=5 it must NOT be crowned."""
    best = RoutingAnalyzer(hand_built_df).best_processor_per_segment(min_sample=5)
    assert len(best) == 1
    seg = best[0]
    assert seg["best_processor"] == "Processor A"  # 80% over 10, not Tiny Co's 100%/1
    assert seg["low_confidence"] is False


def test_best_processor_low_confidence_when_all_below_floor(hand_built_df):
    """With an impossibly high floor, nothing is eligible -> flagged low_confidence."""
    best = RoutingAnalyzer(hand_built_df).best_processor_per_segment(min_sample=1000)
    seg = best[0]
    assert seg["low_confidence"] is True
    # falls back to highest-volume processor (Processor A and Flare Pay tie at 10;
    # ranking is deterministic by auth_rate then attempts, so Processor A wins)
    assert seg["best_processor"] == "Processor A"


def test_missed_opportunity_revenue_math(hand_built_df):
    """Worked example: best=80%, blended actual over 21 non-pending attempts.

    Segment Nigeria/Card: approvals = 8+5+1 = 14, attempts = 21 -> actual 0.6667.
    Best eligible (floor 5) = Processor A @ 0.80. avg_amount = 100 (all 100).
    recovered = (0.80 - 14/21) * 21 * 100 = (0.1333..) * 2100 = 280.
    """
    mo = RoutingAnalyzer(hand_built_df).missed_opportunity(min_sample=5)
    seg = mo["segments"][0]
    assert seg["best_processor"] == "Processor A"
    assert seg["attempts"] == 21
    assert seg["avg_amount"] == pytest.approx(100.0)
    expected = (0.80 - 14 / 21) * 21 * 100
    assert seg["recovered_revenue"] == pytest.approx(expected, abs=0.5)
    assert mo["total_recovered_revenue"] == pytest.approx(expected, abs=0.5)


def test_analyze_report_shape(hand_built_df):
    report = RoutingAnalyzer(hand_built_df).analyze(min_sample=5)
    assert set(report) >= {
        "summary",
        "segment_breakdown",
        "best_processor_per_segment",
        "missed_opportunity",
    }
    assert report["summary"]["total_transactions"] == 21
    assert report["summary"]["status_counts"]["approved"] == 14
