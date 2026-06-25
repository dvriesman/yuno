"""CR2 — Routing Simulation Engine.

Apply a hypothetical routing configuration to historical transactions and
estimate what auth rate and approved volume *would* have been, then compare to
what actually happened.

Counterfactual model
--------------------
We never observe how a transaction would have fared on a processor it wasn't
sent to. So we model the approval probability of routing a transaction in
segment ``S = (country, payment_method)`` to processor ``X`` as the historical
auth rate of ``X`` in ``S`` (the same rate the analyzer computes). For a
fallback chain ``[p1, p2, ...]`` the combined approval probability is::

    P = p1 + (1-p1)*p2 + (1-p1)*(1-p2)*p3 + ...

Segments where the target processor has no history are flagged ``cold_start``
and fall back to the segment's blended auth rate, so the result is still a
number — but the caller is told how many transactions relied on that guess.
"""

from __future__ import annotations

from typing import Any

import pandas as pd

from routing_analyzer.rates import auth_rate_by


class RoutingSimulator:
    """Simulate a routing config against a clean historical transaction frame."""

    def __init__(self, df: pd.DataFrame, count_pending: bool = False):
        self.df = df
        self.count_pending = count_pending

        # Per (country, payment_method, processor) historical auth rate — the
        # probability model. Reuses the shared primitive so sim == analyzer.
        rt = auth_rate_by(
            df, "country", "payment_method", "processor", count_pending=count_pending
        )
        self._rate: dict[tuple[str, str, str], float] = {
            (r["country"], r["payment_method"], r["processor"]): float(r["auth_rate"])
            for _, r in rt.iterrows()
        }

        # Segment-blended fallback rate for cold-start (proc-unseen) cases.
        seg = auth_rate_by(
            df, "country", "payment_method", count_pending=count_pending
        )
        self._seg_rate: dict[tuple[str, str], float] = {
            (r["country"], r["payment_method"]): float(r["auth_rate"])
            for _, r in seg.iterrows()
        }
        self._overall_rate = float(
            auth_rate_by(df, count_pending=count_pending).iloc[0]["auth_rate"]
        )

    # --- routing assignment -------------------------------------------------

    @staticmethod
    def _rule_matches(rule: dict[str, Any], txn: pd.Series) -> bool:
        cond = rule["if"]
        for key, val in cond.items():
            if key == "amount_lt":
                if not (txn["amount"] < val):
                    return False
            elif key == "amount_gte":
                if not (txn["amount"] >= val):
                    return False
            else:  # country / payment_method / processor — exact, case-insensitive
                if str(txn[key]).strip().lower() != str(val).strip().lower():
                    return False
        return True

    def _route_for(self, txn: pd.Series, config: dict[str, Any]) -> list[str]:
        """Return the processor chain [primary, *fallback] for a transaction."""
        for rule in config["rules"]:
            if self._rule_matches(rule, txn):
                return [rule["route_to"], *rule.get("fallback", [])]
        if config.get("default_processor"):
            return [config["default_processor"]]
        # No rule matched and no default: keep the transaction on its actual processor.
        return [txn["processor"]]

    def assign_routes(self, config: dict[str, Any]) -> pd.Series:
        """Series of processor chains (lists), aligned to ``self.df``."""
        return self.df.apply(lambda txn: self._route_for(txn, config), axis=1)

    # --- probability of approval -------------------------------------------

    def _chain_probability(
        self, country: str, method: str, chain: list[str]
    ) -> tuple[float, bool]:
        """Combined approval prob over a fallback chain; (prob, cold_start)."""
        fail = 1.0
        cold = False
        for proc in chain:
            p = self._rate.get((country, method, proc))
            if p is None:
                # No history for this processor in this segment.
                p = self._seg_rate.get((country, method), self._overall_rate)
                cold = True
            fail *= 1.0 - p
        return 1.0 - fail, cold

    # --- estimate -----------------------------------------------------------

    def estimate(self, config: dict[str, Any]) -> dict[str, Any]:
        """Expected auth rate / approved count / approved volume under ``config``."""
        chains = self.assign_routes(config)

        probs: list[float] = []
        cold_flags: list[bool] = []
        for (idx, txn), chain in zip(self.df.iterrows(), chains):
            p, cold = self._chain_probability(
                txn["country"], txn["payment_method"], chain
            )
            probs.append(p)
            cold_flags.append(cold)

        prob = pd.Series(probs, index=self.df.index)
        cold = pd.Series(cold_flags, index=self.df.index)

        attempts = int(len(self.df))
        expected_approvals = float(prob.sum())
        expected_volume = float((prob * self.df["amount"]).sum())

        return {
            "attempts": attempts,
            "expected_approvals": round(expected_approvals, 2),
            "simulated_auth_rate": round(expected_approvals / attempts, 4)
            if attempts
            else 0.0,
            "expected_approved_volume": round(expected_volume, 2),
            "cold_start_transactions": int(cold.sum()),
            "_prob": prob,  # retained for per-segment compare; not serialized
            "_routes": chains,
        }

    # --- compare actual vs simulated ---------------------------------------

    def compare(self, config: dict[str, Any]) -> dict[str, Any]:
        """Before/after: actual historical performance vs simulated config."""
        sim = self.estimate(config)
        prob = sim.pop("_prob")
        routes = sim.pop("_routes")

        # Actual (historical) aggregates.
        df = self.df.copy()
        df["is_approved"] = df["status"].eq("approved")
        if self.count_pending:
            actual_counted = df
        else:
            actual_counted = df[df["status"] != "pending"]
        actual_attempts = int(len(actual_counted))
        actual_approvals = int(actual_counted["is_approved"].sum())
        actual_rate = (actual_approvals / actual_attempts) if actual_attempts else 0.0
        actual_volume = float(df.loc[df["is_approved"], "amount"].sum())

        actual = {
            "attempts": actual_attempts,
            "approvals": actual_approvals,
            "auth_rate": round(actual_rate, 4),
            "approved_volume": round(actual_volume, 2),
        }

        delta = {
            "auth_rate_change": round(sim["simulated_auth_rate"] - actual["auth_rate"], 4),
            "approved_count_change": round(
                sim["expected_approvals"] - actual["approvals"], 2
            ),
            "approved_volume_change": round(
                sim["expected_approved_volume"] - actual["approved_volume"], 2
            ),
        }

        return {
            "config_name": config.get("name", "unnamed config"),
            "actual": actual,
            "simulated": sim,
            "delta": delta,
            "verdict": _verdict(delta["auth_rate_change"]),
            "per_segment": self._per_segment_compare(prob),
            "caveats": self._caveats(sim["cold_start_transactions"], sim["attempts"]),
        }

    # --- helpers ------------------------------------------------------------

    def _per_segment_compare(self, prob: pd.Series) -> list[dict[str, Any]]:
        """Actual vs simulated auth rate per country x payment_method."""
        df = self.df.copy()
        df["is_approved"] = df["status"].eq("approved")
        df["sim_prob"] = prob

        rows: list[dict[str, Any]] = []
        for (country, method), grp in df.groupby(["country", "payment_method"]):
            if self.count_pending:
                counted = grp
            else:
                counted = grp[grp["status"] != "pending"]
            n = len(counted)
            actual_rate = (counted["is_approved"].sum() / n) if n else 0.0
            sim_rate = float(grp["sim_prob"].mean())
            rows.append(
                {
                    "country": country,
                    "payment_method": method,
                    "attempts": int(len(grp)),
                    "actual_auth_rate": round(float(actual_rate), 4),
                    "simulated_auth_rate": round(sim_rate, 4),
                    "auth_rate_change": round(sim_rate - float(actual_rate), 4),
                }
            )
        rows.sort(key=lambda r: r["auth_rate_change"])  # worst first, to surface risk
        return rows

    @staticmethod
    def _caveats(cold_start: int, attempts: int) -> list[str]:
        caveats: list[str] = []
        if cold_start:
            pct = 100.0 * cold_start / attempts if attempts else 0.0
            caveats.append(
                f"{cold_start} of {attempts} transactions ({pct:.1f}%) were routed to a "
                "processor with no history in their segment; their approval probability "
                "was estimated from the segment's blended rate (cold start)."
            )
        caveats.append(
            "Simulated rates are expected values from historical processor performance, "
            "not a guarantee; they assume past auth rates hold for re-routed volume."
        )
        return caveats


def _verdict(auth_rate_change: float) -> str:
    if auth_rate_change > 0.0005:
        return "improvement"
    if auth_rate_change < -0.0005:
        return "degradation"
    return "neutral"
