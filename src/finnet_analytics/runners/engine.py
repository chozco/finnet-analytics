"""The only place that calls the engine, `finnet_core`."""

from datetime import date

import finnet_core

from finnet_analytics.contracts import EnsembleContagionSummary, InstitutionMarginSnapshot, StressSpec
from finnet_analytics.cutoff import require_period


def run(snapshot: InstitutionMarginSnapshot, spec: StressSpec, cutoff_date: date) -> EnsembleContagionSummary:
    """Runs one stress test, as it is written, on the balance sheets of a system.

    The fingerprint of the summary is the one of `snapshot.to_json()`. The engine uses every core by itself.

    Raises:
        CutoffViolationError: the balance sheets are of a month after the cutoff.
        finnet_core.FinnetError: there is no summary. Its `code` is the one of the contract, such as `UNKNOWN_TARGET`.
    """
    require_period(snapshot.period_date, cutoff_date)
    return EnsembleContagionSummary.from_json(finnet_core.run(snapshot.to_json(), spec.to_json()).encode())
