"""CR1 — Routing Performance Analyzer.

Ingests historical transactions and reports:

* authorization rates segmented by country, payment method, processor, and the
  combined ``country x payment_method x processor`` dimension;
* the best-performing processor for each ``country x payment_method`` segment
  (guarded by a minimum-sample floor so we don't crown noise); and
* a "missed opportunity" analysis: revenue that optimal routing could have
  recovered, per segment and in total.
"""

from __future__ import annotations

from typing import Any

import pandas as pd

from routing_analyzer.rates import auth_rate_by

DEFAULT_MIN_SAMPLE = 30


class RoutingAnalyzer:
    """Analyze historical routing performance over a clean transaction frame."""

    def __init__(self, df: pd.DataFrame, count_pending: bool = False):
        self.df = df
        self.count_pending = count_pending

    # --- segmentation -------------------------------------------------------

    def segment_breakdown(self) -> dict[str, list[dict[str, Any]]]:
        """Auth rates by each single dimension plus the combined dimension."""

        def table(*dims: str) -> list[dict[str, Any]]:
            t = auth_rate_by(self.df, *dims, count_pending=self.count_pending)
            t = t.sort_values("auth_rate", ascending=False)
            return _round_rates(t).to_dict("records")

        return {
            "by_country": table("country"),
            "by_payment_method": table("payment_method"),
            "by_processor": table("processor"),
            "by_country_method_processor": table(
                "country", "payment_method", "processor"
            ),
        }

    # --- best processor per segment ----------------------------------------

    def best_processor_per_segment(
        self, min_sample: int = DEFAULT_MIN_SAMPLE
    ) -> list[dict[str, Any]]:
        """For each country x payment_method, pick the best eligible processor.

        A processor is *eligible* only with >= ``min_sample`` attempts. If no
        processor clears the floor we still return a pick (highest volume) but
        flag ``low_confidence`` so callers don't over-trust thin segments.
        """
        combo = auth_rate_by(
            self.df, "country", "payment_method", "processor",
            count_pending=self.count_pending,
        )

        results: list[dict[str, Any]] = []
        for (country, method), grp in combo.groupby(["country", "payment_method"]):
            ranking = grp.sort_values(
                ["auth_rate", "attempts"], ascending=[False, False]
            )
            eligible = ranking[ranking["attempts"] >= min_sample]

            if not eligible.empty:
                winner = eligible.iloc[0]
                low_confidence = False
            else:
                # fall back to the highest-volume processor in the segment
                winner = ranking.sort_values("attempts", ascending=False).iloc[0]
                low_confidence = True

            results.append(
                {
                    "country": country,
                    "payment_method": method,
                    "best_processor": winner["processor"],
                    "best_auth_rate": round(float(winner["auth_rate"]), 4),
                    "best_processor_attempts": int(winner["attempts"]),
                    "low_confidence": low_confidence,
                    "ranking": _round_rates(ranking)[
                        ["processor", "attempts", "approvals", "auth_rate"]
                    ].to_dict("records"),
                }
            )
        results.sort(key=lambda r: (r["country"], r["payment_method"]))
        return results

    # --- missed opportunity -------------------------------------------------

    def missed_opportunity(
        self, min_sample: int = DEFAULT_MIN_SAMPLE
    ) -> dict[str, Any]:
        """Revenue recoverable by routing each segment to its best processor.

        For each country x payment_method segment::

            recovered = max(0, best_rate - actual_blended_rate)
                        * total_attempts * avg_amount

        where ``best_rate`` is the best *eligible* processor's rate and
        ``actual_blended_rate`` is the segment's real overall auth rate.
        """
        best_map = {
            (b["country"], b["payment_method"]): b
            for b in self.best_processor_per_segment(min_sample=min_sample)
        }

        # actual blended rate + economics per segment (independent of processor)
        seg = auth_rate_by(
            self.df, "country", "payment_method", count_pending=self.count_pending
        )
        # avg amount uses all transactions in the segment (denominator-agnostic)
        avg_amounts = (
            self.df.groupby(["country", "payment_method"])["amount"]
            .mean()
            .to_dict()
        )

        segments: list[dict[str, Any]] = []
        total_recovered = 0.0
        for _, row in seg.iterrows():
            key = (row["country"], row["payment_method"])
            best = best_map.get(key)
            if best is None:
                continue
            actual_rate = float(row["auth_rate"])
            best_rate = float(best["best_auth_rate"])
            attempts = int(row["attempts"])
            avg_amount = float(avg_amounts.get(key, 0.0))
            uplift = max(0.0, best_rate - actual_rate)
            recovered = uplift * attempts * avg_amount
            total_recovered += recovered
            segments.append(
                {
                    "country": key[0],
                    "payment_method": key[1],
                    "actual_auth_rate": round(actual_rate, 4),
                    "best_processor": best["best_processor"],
                    "best_auth_rate": round(best_rate, 4),
                    "auth_rate_uplift": round(uplift, 4),
                    "attempts": attempts,
                    "avg_amount": round(avg_amount, 2),
                    "recovered_revenue": round(recovered, 2),
                    "low_confidence": best["low_confidence"],
                }
            )

        opportunities = sorted(
            segments, key=lambda s: s["recovered_revenue"], reverse=True
        )
        return {
            "total_recovered_revenue": round(total_recovered, 2),
            "segments": segments,
            "biggest_opportunities": [
                s for s in opportunities if s["recovered_revenue"] > 0
            ],
        }

    # --- full report --------------------------------------------------------

    def analyze(self, min_sample: int = DEFAULT_MIN_SAMPLE) -> dict[str, Any]:
        """Assemble the complete CR1 report."""
        overall = auth_rate_by(self.df, count_pending=self.count_pending).iloc[0]
        status_counts = self.df["status"].value_counts().to_dict()
        return {
            "summary": {
                "total_transactions": int(len(self.df)),
                "status_counts": {k: int(v) for k, v in status_counts.items()},
                "overall_auth_rate": round(float(overall["auth_rate"]), 4),
                "countries": sorted(self.df["country"].unique().tolist()),
                "payment_methods": sorted(self.df["payment_method"].unique().tolist()),
                "processors": sorted(self.df["processor"].unique().tolist()),
                "min_sample": min_sample,
                "count_pending": self.count_pending,
            },
            "segment_breakdown": self.segment_breakdown(),
            "best_processor_per_segment": self.best_processor_per_segment(min_sample),
            "missed_opportunity": self.missed_opportunity(min_sample),
        }


def _round_rates(df: pd.DataFrame, ndigits: int = 4) -> pd.DataFrame:
    out = df.copy()
    if "auth_rate" in out.columns:
        out["auth_rate"] = out["auth_rate"].round(ndigits)
    return out
