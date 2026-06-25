"""Stretch Goal 1 — Routing Recommendation Engine.

Automatically derive an *optimal* routing configuration from historical data and
quantify what adopting it would be expected to achieve.

It composes the two existing capabilities rather than reinventing them:

1. :class:`~routing_analyzer.analyzer.RoutingAnalyzer` ranks processors within
   each ``country x payment_method`` segment (with the same min-sample guardrail),
   so the recommendation is "route each segment to its best eligible processor".
2. The generated config is a normal routing config — so we run it straight
   through :class:`~routing_analyzer.simulator.RoutingSimulator` to quantify the
   expected improvement (auth rate, approved count, approved volume) vs. the
   actual historical routing.

Because the output is the same schema the simulator and ``/simulate`` accept, a
recommendation can be inspected, hand-edited, and re-simulated before adoption.
"""

from __future__ import annotations

from typing import Any

import pandas as pd

from routing_analyzer.analyzer import DEFAULT_MIN_SAMPLE, RoutingAnalyzer
from routing_analyzer.simulator import RoutingSimulator


class RoutingRecommender:
    """Generate and evaluate an optimal routing config from historical data."""

    def __init__(self, df: pd.DataFrame, count_pending: bool = False):
        self.df = df
        self.count_pending = count_pending
        self.analyzer = RoutingAnalyzer(df, count_pending=count_pending)

    def build_config(
        self,
        min_sample: int = DEFAULT_MIN_SAMPLE,
        include_fallback: bool = True,
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        """Build a routing config plus a per-segment rationale list.

        For each ``country x payment_method`` segment the best eligible processor
        becomes the primary route. When ``include_fallback`` is set, the next
        eligible processor (if any) is added as a fallback for resilience.
        """
        best = self.analyzer.best_processor_per_segment(min_sample=min_sample)

        rules: list[dict[str, Any]] = []
        rationale: list[dict[str, Any]] = []
        for seg in best:
            primary = seg["best_processor"]

            # next eligible processor in the ranking becomes the fallback
            fallback: list[str] = []
            if include_fallback:
                for proc in seg["ranking"]:
                    if (
                        proc["processor"] != primary
                        and proc["attempts"] >= min_sample
                    ):
                        fallback.append(proc["processor"])
                        break

            rule = {
                "if": {
                    "country": seg["country"],
                    "payment_method": seg["payment_method"],
                },
                "route_to": primary,
            }
            if fallback:
                rule["fallback"] = fallback
            rules.append(rule)

            rationale.append(
                {
                    "country": seg["country"],
                    "payment_method": seg["payment_method"],
                    "recommended_processor": primary,
                    "fallback": fallback,
                    "recommended_auth_rate": seg["best_auth_rate"],
                    "based_on_attempts": seg["best_processor_attempts"],
                    "low_confidence": seg["low_confidence"],
                }
            )

        config = {
            "name": f"Auto-recommended (min_sample={min_sample})",
            "rules": rules,
            "default_processor": None,
        }
        return config, rationale

    def recommend(
        self,
        min_sample: int = DEFAULT_MIN_SAMPLE,
        include_fallback: bool = True,
    ) -> dict[str, Any]:
        """Full recommendation: the config, per-segment rationale, and the
        expected improvement from adopting it (via the simulator)."""
        config, rationale = self.build_config(
            min_sample=min_sample, include_fallback=include_fallback
        )
        comparison = RoutingSimulator(
            self.df, count_pending=self.count_pending
        ).compare(config)

        low_conf = [r for r in rationale if r["low_confidence"]]
        return {
            "recommended_config": config,
            "recommendations": rationale,
            "expected_improvement": {
                "actual": comparison["actual"],
                "simulated": comparison["simulated"],
                "delta": comparison["delta"],
                "verdict": comparison["verdict"],
                "per_segment": comparison["per_segment"],
            },
            "caveats": comparison["caveats"],
            "low_confidence_segments": [
                {
                    "country": r["country"],
                    "payment_method": r["payment_method"],
                    "based_on_attempts": r["based_on_attempts"],
                }
                for r in low_conf
            ],
        }
