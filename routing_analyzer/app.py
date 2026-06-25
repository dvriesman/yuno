"""Flask REST API exposing the analyzer (CR1) and simulator (CR2).

Endpoints
---------
* ``GET  /health``   — liveness check.
* ``POST /analyze``  — body ``{transactions, min_sample?, count_pending?}``
                       -> CR1 report.
* ``POST /simulate`` — body ``{transactions, routing_config, count_pending?}``
                       -> CR2 before/after comparison.
* ``POST /recommend`` — body ``{transactions, min_sample?, count_pending?,
                       include_fallback?}`` -> Stretch Goal 1: an auto-generated
                       optimal routing config + expected improvement.

Bad input yields ``400`` with the collected validation errors.
"""

from __future__ import annotations

from typing import Any

from flask import Flask, jsonify, request

from routing_analyzer.analyzer import DEFAULT_MIN_SAMPLE, RoutingAnalyzer
from routing_analyzer.recommender import RoutingRecommender
from routing_analyzer.schema import validate_config, validate_transactions
from routing_analyzer.simulator import RoutingSimulator


def create_app() -> Flask:
    """Application factory so tests can build an app without a live server."""
    app = Flask(__name__)

    @app.get("/health")
    def health() -> Any:
        return jsonify({"status": "ok"})

    @app.post("/analyze")
    def analyze() -> Any:
        body = request.get_json(silent=True) or {}
        df, errors = validate_transactions(body.get("transactions"))
        if df.empty:
            return jsonify({"error": "no valid transactions", "details": errors}), 400

        min_sample = _int_param(body.get("min_sample"), DEFAULT_MIN_SAMPLE)
        count_pending = bool(body.get("count_pending", False))

        report = RoutingAnalyzer(df, count_pending=count_pending).analyze(
            min_sample=min_sample
        )
        if errors:
            report["warnings"] = errors
        return jsonify(report)

    @app.post("/simulate")
    def simulate() -> Any:
        body = request.get_json(silent=True) or {}
        df, tx_errors = validate_transactions(body.get("transactions"))
        if df.empty:
            return jsonify({"error": "no valid transactions", "details": tx_errors}), 400

        config, cfg_errors = validate_config(body.get("routing_config"))
        if cfg_errors and not config.get("rules") and not config.get("default_processor"):
            return jsonify(
                {"error": "invalid routing_config", "details": cfg_errors}
            ), 400

        count_pending = bool(body.get("count_pending", False))
        result = RoutingSimulator(df, count_pending=count_pending).compare(config)

        warnings = tx_errors + cfg_errors
        if warnings:
            result["warnings"] = warnings
        return jsonify(result)

    @app.post("/recommend")
    def recommend() -> Any:
        body = request.get_json(silent=True) or {}
        df, errors = validate_transactions(body.get("transactions"))
        if df.empty:
            return jsonify({"error": "no valid transactions", "details": errors}), 400

        min_sample = _int_param(body.get("min_sample"), DEFAULT_MIN_SAMPLE)
        count_pending = bool(body.get("count_pending", False))
        include_fallback = bool(body.get("include_fallback", True))

        result = RoutingRecommender(df, count_pending=count_pending).recommend(
            min_sample=min_sample, include_fallback=include_fallback
        )
        if errors:
            result["warnings"] = errors
        return jsonify(result)

    return app


def _int_param(value: Any, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


# Module-level app for `flask --app routing_analyzer.app run`.
app = create_app()


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=True)
