"""What can go wrong when a panel is cut."""


class InvalidPeriodError(ValueError):
    """A `period_date` is missing, is not a date, or is not the last day of its month."""


class NoDataError(ValueError):
    """There is nothing on or before the cutoff, or a month of the window has no row."""


class CutoffViolationError(ValueError):
    """A month after the cutoff was asked for."""
