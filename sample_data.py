"""Generate a realistic-but-synthetic Kubo Market transaction dataset.

Run directly to (re)write ``sample_transactions.json`` and ``configs/example_config.json``::

    python sample_data.py

The data is deterministic (seeded) so analyzer/simulator output is reproducible.
It is engineered to exhibit the patterns the challenge cares about:

* the documented card gap (South Africa ~92% vs Nigeria ~68% on the same processor);
* processors that shine in one segment and lag in another (e.g. Kola Pay is
  excellent for Mobile Money in Kenya, Flare Pay lags on Cards in Nigeria);
* "actual" routing that is often *sub-optimal*, so the analyzer finds missed
  opportunity and the simulator can show a real before/after improvement;
* method availability that varies by country (no Mobile Money in South Africa,
  Bank Transfer concentrated in South Africa + Nigeria);
* edge cases: sub-dollar and >$5k amounts, and timestamps across all hours.
"""

from __future__ import annotations

import json
import os
from typing import Any

import numpy as np

SEED = 20260625
N_TRANSACTIONS = 960
DAYS_SPAN = 60  # ~2 months

COUNTRIES = ["Nigeria", "Ghana", "Kenya", "South Africa", "Senegal", "Côte d'Ivoire"]
COUNTRY_WEIGHTS = [0.28, 0.14, 0.20, 0.18, 0.10, 0.10]

# Which payment methods exist in each country, and their relative mix.
METHOD_MIX: dict[str, dict[str, float]] = {
    "Nigeria": {"Card": 0.45, "Mobile Money": 0.40, "Bank Transfer": 0.15},
    "Ghana": {"Card": 0.35, "Mobile Money": 0.65},
    "Kenya": {"Card": 0.25, "Mobile Money": 0.75},
    "South Africa": {"Card": 0.70, "Bank Transfer": 0.30},  # no mobile money
    "Senegal": {"Card": 0.35, "Mobile Money": 0.65},
    "Côte d'Ivoire": {"Card": 0.30, "Mobile Money": 0.70},
}

# Per (country, method): {processor: (auth_rate, routing_weight)}.
#   auth_rate     = probability a non-pending txn on that processor is approved
#   routing_weight = how often that processor was *actually* used historically
# Note the deliberate mismatches: the most-used processor is frequently NOT the
# best one, which is exactly the "missed opportunity" the analyzer surfaces.
PROFILE: dict[tuple[str, str], dict[str, tuple[float, float]]] = {
    # --- Cards: the headline NG (~68%) vs ZA (~92%) gap on shared processors ---
    ("Nigeria", "Card"): {
        "Flare Pay": (0.66, 0.50),          # heavily used, but weakest
        "PanAfrica Gateway": (0.74, 0.30),  # better, under-used
        "Processor A": (0.71, 0.20),
    },
    ("South Africa", "Card"): {
        "PanAfrica Gateway": (0.92, 0.55),
        "Processor A": (0.90, 0.30),
        "Flare Pay": (0.86, 0.15),
    },
    ("Ghana", "Card"): {
        "Flare Pay": (0.79, 0.45),
        "PanAfrica Gateway": (0.83, 0.35),
        "Processor A": (0.80, 0.20),
    },
    ("Kenya", "Card"): {
        "Processor A": (0.81, 0.50),
        "PanAfrica Gateway": (0.84, 0.30),
        "Flare Pay": (0.77, 0.20),
    },
    ("Senegal", "Card"): {
        "Flare Pay": (0.74, 0.55),
        "PanAfrica Gateway": (0.80, 0.45),
    },
    ("Côte d'Ivoire", "Card"): {
        "Flare Pay": (0.73, 0.50),
        "PanAfrica Gateway": (0.79, 0.50),
    },
    # --- Mobile Money: Kola Pay specializes; weak where it's a generalist ------
    ("Nigeria", "Mobile Money"): {
        "Kola Pay": (0.88, 0.45),
        "Flare Pay": (0.83, 0.35),
        "Processor A": (0.80, 0.20),
    },
    ("Ghana", "Mobile Money"): {
        "Kola Pay": (0.90, 0.50),
        "Flare Pay": (0.84, 0.50),  # over-used relative to its rate
    },
    ("Kenya", "Mobile Money"): {
        "Kola Pay": (0.94, 0.40),           # best, but under-used
        "Processor A": (0.85, 0.45),        # most used, worse
        "Flare Pay": (0.82, 0.15),
    },
    ("Senegal", "Mobile Money"): {
        "Kola Pay": (0.89, 0.55),
        "Flare Pay": (0.83, 0.45),
    },
    ("Côte d'Ivoire", "Mobile Money"): {
        "Kola Pay": (0.90, 0.50),
        "Flare Pay": (0.82, 0.50),
    },
    # --- Bank Transfer: ZA EFT strong; NG bank transfers weaker/async ----------
    ("South Africa", "Bank Transfer"): {
        "PanAfrica Gateway": (0.95, 0.60),
        "Processor A": (0.91, 0.40),
    },
    ("Nigeria", "Bank Transfer"): {
        "PanAfrica Gateway": (0.85, 0.50),
        "Processor A": (0.82, 0.50),
    },
}

# Probability a transaction is left "pending" (async settlement), by method.
PENDING_PROB = {"Card": 0.02, "Mobile Money": 0.03, "Bank Transfer": 0.10}


def _weighted_choice(rng: np.random.Generator, mapping: dict[str, float]) -> str:
    keys = list(mapping)
    weights = np.array([mapping[k] for k in keys], dtype=float)
    weights /= weights.sum()
    return str(rng.choice(keys, p=weights))


def _amount(rng: np.random.Generator, method: str) -> float:
    """Realistic amounts with deliberate small/large edge cases."""
    roll = rng.random()
    if roll < 0.04:
        return round(float(rng.uniform(0.20, 1.0)), 2)        # sub-dollar edge case
    if roll > 0.97:
        return round(float(rng.uniform(5_000, 15_000)), 2)    # very large edge case
    base = {"Card": 60.0, "Mobile Money": 25.0, "Bank Transfer": 400.0}[method]
    return round(float(rng.lognormal(mean=np.log(base), sigma=0.7)), 2)


def generate(n: int = N_TRANSACTIONS) -> list[dict[str, Any]]:
    rng = np.random.default_rng(SEED)
    start = np.datetime64("2026-04-01T00:00:00")
    txns: list[dict[str, Any]] = []

    for _ in range(n):
        country = _weighted_choice(rng, dict(zip(COUNTRIES, COUNTRY_WEIGHTS)))
        method = _weighted_choice(rng, METHOD_MIX[country])
        profile = PROFILE[(country, method)]
        processor = _weighted_choice(rng, {p: w for p, (_, w) in profile.items()})
        auth_rate = profile[processor][0]

        # status: pending first, else approved/declined by auth_rate
        if rng.random() < PENDING_PROB[method]:
            status = "pending"
        elif rng.random() < auth_rate:
            status = "approved"
        else:
            status = "declined"

        offset_seconds = int(rng.integers(0, DAYS_SPAN * 24 * 3600))
        ts = start + np.timedelta64(offset_seconds, "s")

        txns.append(
            {
                "country": country,
                "payment_method": method,
                "processor": processor,
                "amount": _amount(rng, method),
                "status": status,
                "timestamp": np.datetime_as_string(ts, unit="s") + "Z",
            }
        )

    return txns


EXAMPLE_CONFIG = {
    "name": "Optimize NG cards + KE mobile money",
    "rules": [
        # NG cards: move off the weak default (Flare Pay) to PanAfrica Gateway.
        {
            "if": {"country": "Nigeria", "payment_method": "Card"},
            "route_to": "PanAfrica Gateway",
            "fallback": ["Processor A"],
        },
        # KE mobile money: route to the specialist Kola Pay, fall back to Processor A.
        {
            "if": {"country": "Kenya", "payment_method": "Mobile Money"},
            "route_to": "Kola Pay",
            "fallback": ["Processor A"],
        },
        # Ghana mobile money: prefer Kola Pay.
        {
            "if": {"country": "Ghana", "payment_method": "Mobile Money"},
            "route_to": "Kola Pay",
        },
    ],
    "default_processor": None,
}


def main() -> None:
    here = os.path.dirname(os.path.abspath(__file__))
    txns = generate()

    tx_path = os.path.join(here, "sample_transactions.json")
    with open(tx_path, "w", encoding="utf-8") as f:
        json.dump({"transactions": txns}, f, indent=2, ensure_ascii=False)

    cfg_dir = os.path.join(here, "configs")
    os.makedirs(cfg_dir, exist_ok=True)
    cfg_path = os.path.join(cfg_dir, "example_config.json")
    with open(cfg_path, "w", encoding="utf-8") as f:
        json.dump(EXAMPLE_CONFIG, f, indent=2, ensure_ascii=False)

    # Quick console summary so the generator is self-verifying.
    statuses: dict[str, int] = {}
    for t in txns:
        statuses[t["status"]] = statuses.get(t["status"], 0) + 1
    approved = statuses.get("approved", 0)
    print(f"Wrote {len(txns)} transactions -> {tx_path}")
    print(f"Status mix: {statuses}")
    print(f"Overall approved share: {approved / len(txns):.1%}")
    print(f"Wrote example routing config -> {cfg_path}")


if __name__ == "__main__":
    main()
