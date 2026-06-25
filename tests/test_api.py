"""API tests for /analyze and /simulate."""

from __future__ import annotations

import json
import os

import pytest

from routing_analyzer.app import create_app
from tests.conftest import make_txn

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture
def client():
    app = create_app()
    app.testing = True
    return app.test_client()


@pytest.fixture
def sample_payload():
    with open(os.path.join(HERE, "sample_transactions.json"), encoding="utf-8") as f:
        return json.load(f)


@pytest.fixture
def example_config():
    with open(
        os.path.join(HERE, "configs", "example_config.json"), encoding="utf-8"
    ) as f:
        return json.load(f)


def test_health(client):
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.get_json()["status"] == "ok"


def test_analyze_happy_path(client, sample_payload):
    resp = client.post("/analyze", json=sample_payload)
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["summary"]["total_transactions"] == len(sample_payload["transactions"])
    assert 0.75 <= body["summary"]["overall_auth_rate"] <= 0.90
    assert body["missed_opportunity"]["total_recovered_revenue"] >= 0
    assert body["best_processor_per_segment"]


def test_analyze_min_sample_param_changes_confidence(client, sample_payload):
    low = client.post("/analyze", json={**sample_payload, "min_sample": 1}).get_json()
    high = client.post(
        "/analyze", json={**sample_payload, "min_sample": 100000}
    ).get_json()
    low_flags = sum(s["low_confidence"] for s in low["best_processor_per_segment"])
    high_flags = sum(s["low_confidence"] for s in high["best_processor_per_segment"])
    assert high_flags > low_flags  # an absurd floor flags more segments


def test_analyze_rejects_missing_fields(client):
    bad = {"transactions": [{"country": "Nigeria"}]}  # missing most fields
    resp = client.post("/analyze", json=bad)
    assert resp.status_code == 400
    assert "details" in resp.get_json()


def test_analyze_reports_warnings_for_partial_bad_rows(client):
    payload = {
        "transactions": [
            make_txn("Nigeria", "Card", "Processor A", 100, "approved"),
            {"country": "Ghana"},  # bad row -> warning, not fatal
        ]
    }
    resp = client.post("/analyze", json=payload)
    assert resp.status_code == 200
    assert resp.get_json()["warnings"]


def test_simulate_happy_path(client, sample_payload, example_config):
    resp = client.post(
        "/simulate",
        json={"transactions": sample_payload["transactions"], "routing_config": example_config},
    )
    assert resp.status_code == 200
    body = resp.get_json()
    assert {"actual", "simulated", "delta", "verdict", "per_segment"} <= set(body)
    assert body["verdict"] in {"improvement", "degradation", "neutral"}


def test_simulate_rejects_bad_config(client, sample_payload):
    resp = client.post(
        "/simulate",
        json={"transactions": sample_payload["transactions"], "routing_config": {"rules": []}},
    )
    assert resp.status_code == 400


def test_simulate_rejects_no_transactions(client, example_config):
    resp = client.post(
        "/simulate", json={"transactions": [], "routing_config": example_config}
    )
    assert resp.status_code == 400
