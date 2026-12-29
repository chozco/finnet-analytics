"""The interface of every source of balance sheets."""

from datetime import date
from typing import Protocol

from finnet_analytics.contracts import InstitutionMarginSnapshot


class RegulatoryConnector(Protocol):
    """A source of balance sheets. Its raw files never leave it."""

    def load_snapshot(self, period_date: date, cutoff_date: date) -> InstitutionMarginSnapshot:
        """The balance sheets of the month that ends on `period_date`, in a run at `cutoff_date`.

        It calls `finnet_analytics.require_period` before reading, so a month after the cutoff is a
        `CutoffViolationError`. Nothing that the source has after the cutoff changes what it returns.
        """
        ...
