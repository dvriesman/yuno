"""The single source of truth for "authorization rate".

Both the analyzer (CR1) and the simulator (CR2) compute auth rates through
:func:`auth_rate_by`, so the two can never drift apart in how a rate is defined.

Auth rate = approvals / attempts, where by default ``pending`` transactions are
*excluded from the denominator* (they're undecided — counting them as failures
would unfairly penalize async methods like bank transfers). Pass
``count_pending=True`` to treat pending as non-approved attempts instead.
"""

from __future__ import annotations

import pandas as pd


def auth_rate_by(
    df: pd.DataFrame,
    *dims: str,
    count_pending: bool = False,
) -> pd.DataFrame:
    """Group ``df`` by ``dims`` and compute attempts/approvals/auth_rate.

    Returns a DataFrame with one row per group and columns:
    ``*dims, attempts, approvals, auth_rate`` (auth_rate in [0, 1]).
    With no ``dims`` it returns a single overall row.
    """
    work = df.copy()
    work["is_approved"] = work["status"].eq("approved")

    if count_pending:
        counted = work
    else:
        counted = work[work["status"] != "pending"]

    if not dims:
        attempts = len(counted)
        approvals = int(counted["is_approved"].sum())
        return pd.DataFrame(
            [
                {
                    "attempts": attempts,
                    "approvals": approvals,
                    "auth_rate": (approvals / attempts) if attempts else 0.0,
                }
            ]
        )

    grouped = (
        counted.groupby(list(dims), dropna=False)
        .agg(attempts=("is_approved", "size"), approvals=("is_approved", "sum"))
        .reset_index()
    )
    grouped["approvals"] = grouped["approvals"].astype(int)
    grouped["auth_rate"] = grouped.apply(
        lambda r: (r["approvals"] / r["attempts"]) if r["attempts"] else 0.0, axis=1
    )
    return grouped
