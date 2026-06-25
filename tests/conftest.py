"""Shared test fixtures and helpers."""

from __future__ import annotations

import pandas as pd
import pytest

from routing_analyzer.schema import validate_transactions


def make_txn(country, method, processor, amount, status, timestamp="2026-04-01T12:00:00Z"):
    return {
        "country": country,
        "payment_method": method,
        "processor": processor,
        "amount": amount,
        "status": status,
        "timestamp": timestamp,
    }


def build_df(records) -> pd.DataFrame:
    df, errors = validate_transactions(records)
    assert not errors, f"unexpected validation errors: {errors}"
    return df


@pytest.fixture
def hand_built_df() -> pd.DataFrame:
    """A tiny, fully known dataset for exact-arithmetic assertions.

    Nigeria/Card:
      * Processor A: 8 approved, 2 declined  -> 80% over 10 attempts
      * Flare Pay:   5 approved, 5 declined  -> 50% over 10 attempts
      * Tiny Co:     1 approved, 0 declined  -> 100% over 1 attempt (below floor)
    """
    records = []
    records += [make_txn("Nigeria", "Card", "Processor A", 100, "approved")] * 8
    records += [make_txn("Nigeria", "Card", "Processor A", 100, "declined")] * 2
    records += [make_txn("Nigeria", "Card", "Flare Pay", 100, "approved")] * 5
    records += [make_txn("Nigeria", "Card", "Flare Pay", 100, "declined")] * 5
    records += [make_txn("Nigeria", "Card", "Tiny Co", 100, "approved")] * 1
    return build_df(records)
