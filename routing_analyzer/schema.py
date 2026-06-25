"""Validation & normalization for transactions and routing configs.

Both validators are *forgiving*: instead of raising on the first bad record they
collect problems into an ``errors`` list and return whatever could be parsed.
The API layer decides whether to 400 (no usable rows) or proceed with warnings.
"""

from __future__ import annotations

from typing import Any

import pandas as pd

# --- Transactions -----------------------------------------------------------

REQUIRED_FIELDS = ("country", "payment_method", "processor", "amount", "status", "timestamp")

# Canonical statuses. Anything not mapping here is reported as an error row.
_STATUS_ALIASES = {
    "approved": "approved",
    "approve": "approved",
    "success": "approved",
    "successful": "approved",
    "authorized": "approved",
    "captured": "approved",
    "declined": "declined",
    "decline": "declined",
    "failed": "declined",
    "rejected": "declined",
    "error": "declined",
    "pending": "pending",
    "processing": "pending",
    "in_progress": "pending",
}

VALID_STATUSES = ("approved", "declined", "pending")


def normalize_status(value: Any) -> str | None:
    """Map a raw status string to a canonical status, or ``None`` if unknown."""
    if value is None:
        return None
    return _STATUS_ALIASES.get(str(value).strip().lower())


def validate_transactions(records: Any) -> tuple[pd.DataFrame, list[str]]:
    """Build a clean transaction DataFrame from a list of dict records.

    Returns ``(clean_df, errors)``. ``clean_df`` always has the columns in
    :data:`REQUIRED_FIELDS` (``amount`` as float, ``timestamp`` as datetime,
    ``status`` canonicalized). Bad rows are skipped and described in ``errors``.
    """
    errors: list[str] = []

    if not isinstance(records, list):
        return _empty_frame(), ["'transactions' must be a list of objects"]
    if not records:
        return _empty_frame(), ["'transactions' is empty"]

    rows: list[dict[str, Any]] = []
    for i, rec in enumerate(records):
        if not isinstance(rec, dict):
            errors.append(f"row {i}: not an object")
            continue

        missing = [f for f in REQUIRED_FIELDS if rec.get(f) in (None, "")]
        if missing:
            errors.append(f"row {i}: missing field(s) {', '.join(missing)}")
            continue

        # amount -> float
        try:
            amount = float(rec["amount"])
        except (TypeError, ValueError):
            errors.append(f"row {i}: amount '{rec['amount']}' is not numeric")
            continue
        if amount < 0:
            errors.append(f"row {i}: amount {amount} is negative")
            continue

        # status -> canonical
        status = normalize_status(rec["status"])
        if status is None:
            errors.append(f"row {i}: unknown status '{rec['status']}'")
            continue

        # timestamp -> datetime
        ts = pd.to_datetime(rec["timestamp"], errors="coerce", utc=True)
        if pd.isna(ts):
            errors.append(f"row {i}: timestamp '{rec['timestamp']}' is unparseable")
            continue

        rows.append(
            {
                "country": str(rec["country"]).strip(),
                "payment_method": str(rec["payment_method"]).strip(),
                "processor": str(rec["processor"]).strip(),
                "amount": amount,
                "status": status,
                "timestamp": ts,
            }
        )

    if not rows:
        return _empty_frame(), errors or ["no valid transactions"]

    df = pd.DataFrame(rows, columns=list(REQUIRED_FIELDS))
    return df, errors


def _empty_frame() -> pd.DataFrame:
    df = pd.DataFrame(columns=list(REQUIRED_FIELDS))
    return df.astype({"amount": "float64"})


# --- Routing config ---------------------------------------------------------

# Condition keys a rule may use. amount_lt / amount_gte are numeric bounds;
# the rest are exact (case-insensitive) string matches.
CONDITION_KEYS = ("country", "payment_method", "processor", "amount_lt", "amount_gte")


def validate_config(obj: Any) -> tuple[dict[str, Any], list[str]]:
    """Validate a routing configuration; returns ``(config, errors)``.

    Shape::

        {
          "name": "<label>",
          "rules": [ {"if": {<conditions>}, "route_to": "<proc>",
                      "fallback": ["<proc>", ...]}, ... ],
          "default_processor": "<proc>"   # optional
        }

    Rules are evaluated in order, first match wins.
    """
    errors: list[str] = []

    if not isinstance(obj, dict):
        return {}, ["routing_config must be an object"]

    rules = obj.get("rules")
    if not isinstance(rules, list) or not rules:
        errors.append("routing_config.rules must be a non-empty list")
        rules = []

    clean_rules: list[dict[str, Any]] = []
    for i, rule in enumerate(rules):
        if not isinstance(rule, dict):
            errors.append(f"rule {i}: not an object")
            continue
        cond = rule.get("if", {})
        if not isinstance(cond, dict) or not cond:
            errors.append(f"rule {i}: 'if' must be a non-empty object")
            continue
        unknown = [k for k in cond if k not in CONDITION_KEYS]
        if unknown:
            errors.append(f"rule {i}: unknown condition key(s) {', '.join(unknown)}")
        for bound in ("amount_lt", "amount_gte"):
            if bound in cond:
                try:
                    cond[bound] = float(cond[bound])
                except (TypeError, ValueError):
                    errors.append(f"rule {i}: {bound} must be numeric")
        route_to = rule.get("route_to")
        if not route_to:
            errors.append(f"rule {i}: missing 'route_to'")
            continue
        fallback = rule.get("fallback", [])
        if isinstance(fallback, str):
            fallback = [fallback]
        if not isinstance(fallback, list):
            errors.append(f"rule {i}: 'fallback' must be a list")
            fallback = []
        clean_rules.append(
            {
                "if": {k: cond[k] for k in cond if k in CONDITION_KEYS},
                "route_to": str(route_to),
                "fallback": [str(f) for f in fallback],
            }
        )

    config = {
        "name": str(obj.get("name", "unnamed config")),
        "rules": clean_rules,
        "default_processor": (
            str(obj["default_processor"]) if obj.get("default_processor") else None
        ),
    }
    if not clean_rules and not config["default_processor"]:
        errors.append("routing_config has no usable rules and no default_processor")
    return config, errors
