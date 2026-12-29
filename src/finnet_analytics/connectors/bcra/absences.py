"""The banks that did not report a month, and how much they weighed (ADR-Connectors-0004)."""

from datetime import date

import polars as pl

from finnet_analytics.connectors.bcra.report import AbsentInstitution

# Above any of these, the month cannot be used.
_LIMITS = {"assets": 0.01, "loans_given": 0.05, "loans_taken": 0.05}


def _absent(totals: pl.DataFrame, exits: pl.DataFrame, period_date: date) -> list[AbsentInstitution]:
    """Whoever reported before, does not report this month and has no exit on or before it, by its code.

    `totals` has the assets and the loans of each bank and month. It and `exits` were already cut at the cutoff.
    """
    present = totals.filter(pl.col("period_date") == period_date)
    gone = exits.filter(pl.col("exit_date") <= period_date)
    last = (
        totals.filter(pl.col("period_date") < period_date)
        .join(present, on="institution_id", how="anti")
        .join(gone, on="institution_id", how="anti")
        .sort("period_date")
        .group_by("institution_id", maintain_order=True)
        .last()
        .sort("institution_id")
    )
    return [
        AbsentInstitution(
            institution_id=row["institution_id"],
            last_period=row["period_date"],
            **{name: float(row[name]) for name in _LIMITS},
        )
        for row in last.iter_rows(named=True)
    ]


def _shares(absent: list[AbsentInstitution], present: pl.DataFrame) -> dict[str, float]:
    """The last amounts of the absent, over the ones of the present plus those same ones. 0 if there is nothing."""
    shares = {}
    for name in _LIMITS:
        # A loan with the wrong sign does not make anybody else lighter.
        missing = sum(max(getattr(bank, name), 0.0) for bank in absent)
        there = float(present[name].clip(lower_bound=0).sum())
        shares[name] = missing / (there + missing) if missing else 0.0
    return shares
