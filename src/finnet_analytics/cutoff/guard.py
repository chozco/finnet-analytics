"""The functions that cut a panel at a date.

A panel is a `polars.DataFrame` with a `period_date` column of type `Date`: the last day of the month of each row.
Every function takes a `cutoff_date`, without a default, and what comes out never depends on the rows after it.
"""

from calendar import monthrange
from datetime import date

import polars as pl

from finnet_analytics.cutoff.errors import CutoffViolationError, InvalidPeriodError, NoDataError

PERIOD = "period_date"


def filter_up_to_cutoff(panel: pl.DataFrame, cutoff_date: date) -> pl.DataFrame:
    """The rows on or before `cutoff_date`, in the order they came.

    Later rows are left out without looking at them.

    Raises:
        TypeError: `panel` is not a `DataFrame`, or `cutoff_date` is not a `date`. A `datetime` is not one here.
        InvalidPeriodError: `period_date` is not there, is not a `Date`, has an empty cell, or has, on or before the
            cutoff, a day that is not the last of its month.
        NoDataError: there is nothing on or before the cutoff.
    """
    if not isinstance(panel, pl.DataFrame):
        raise TypeError(f"panel must be a polars DataFrame, not {type(panel).__name__}")
    _check_date("cutoff_date", cutoff_date)
    if PERIOD not in panel.columns:
        raise InvalidPeriodError(f"the panel has no {PERIOD} column")
    if panel.schema[PERIOD] != pl.Date:
        raise InvalidPeriodError(f"{PERIOD} is {panel.schema[PERIOD]}, and it must be Date")
    # A comparison would drop these rows without a word, and nobody can say if they are earlier or later.
    if empty := panel[PERIOD].null_count():
        raise InvalidPeriodError(f"rows without {PERIOD}: {empty}")

    kept = panel.filter(_days(panel) <= _day(cutoff_date))
    if kept.is_empty():
        raise NoDataError(f"the panel has nothing on or before {cutoff_date}")
    # After the filter, so that a later row cannot even raise an error.
    inside = kept[PERIOD].filter(kept[PERIOD] != kept[PERIOD].dt.month_end())
    if not inside.is_empty():
        raise InvalidPeriodError(f"{PERIOD} {inside.min()} is not the last day of its month")
    return kept


def window_up_to_cutoff(panel: pl.DataFrame, cutoff_date: date, *, months: int) -> pl.DataFrame:
    """The rows of the last `months` calendar months closed on or before `cutoff_date`.

    The month of the cutoff counts only if the cutoff is its last day. A month without rows is an error: an older one
    never takes its place.

    Raises:
        ValueError: `months` is less than 1, or goes back before the year 1.
        NoDataError: a month of the window has no row. The message lists all of them.
        TypeError, InvalidPeriodError: as in `filter_up_to_cutoff`, and `months` must be an `int`.
    """
    if type(months) is not int:
        raise TypeError(f"months must be an int, not {type(months).__name__}")
    _check_date("cutoff_date", cutoff_date)
    # Months counted from the year 0, so that going back is a subtraction.
    last = cutoff_date.year * 12 + cutoff_date.month - 1
    if not _is_month_end(cutoff_date):
        last -= 1
    first = last - months + 1
    if months < 1 or first < 12:
        raise ValueError(f"months must be 1 or more, and not go back before the year 1: it is {months}")

    kept = filter_up_to_cutoff(panel, cutoff_date)
    window = [_month_end(index) for index in range(first, last + 1)]
    present = set(kept[PERIOD].unique())
    if missing := [str(period) for period in window if period not in present]:
        raise NoDataError(
            f"{len(missing)} of the {months} months up to {window[-1]} have no rows: {', '.join(missing)}"
        )
    return kept.filter(_days(kept) >= _day(window[0]))


def require_period(period_date: date, cutoff_date: date) -> None:
    """Checks that the month `period_date` can be asked for in a run at `cutoff_date`.

    Whatever reads one month from a source calls it before reading.

    Raises:
        TypeError: one of the two is not a `date`.
        InvalidPeriodError: `period_date` is not the last day of its month.
        CutoffViolationError: it is after the cutoff.
    """
    _check_date("period_date", period_date)
    _check_date("cutoff_date", cutoff_date)
    if not _is_month_end(period_date):
        raise InvalidPeriodError(f"{PERIOD} {period_date} is not the last day of its month")
    if period_date > cutoff_date:
        raise CutoffViolationError(f"{PERIOD} {period_date} is after the cutoff {cutoff_date}")


def _days(panel: pl.DataFrame) -> pl.Series:
    """The dates as days since 1970, without the mark that says that they are sorted.

    With the mark, polars looks for the cutoff by halves and does not read every row. If whoever set it was wrong, later
    rows come out. Multiplying takes it away.
    """
    return panel[PERIOD].to_physical() * 1


def _day(day: date) -> int:
    return (day - date(1970, 1, 1)).days


def _check_date(name: str, value: object) -> None:
    # `isinstance` would let a `datetime` through, which is a `date` for Python and cannot be compared with one.
    if type(value) is not date:
        raise TypeError(f"{name} must be a datetime.date, not {type(value).__name__}")


def _is_month_end(day: date) -> bool:
    return day.day == monthrange(day.year, day.month)[1]


def _month_end(index: int) -> date:
    year, month = divmod(index, 12)
    return date(year, month + 1, monthrange(year, month + 1)[1])
