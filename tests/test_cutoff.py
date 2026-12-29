"""The cut: what stays, what is rejected, and the calendar of the windows."""

import inspect
from datetime import date, datetime

import polars as pl
import pytest

from finnet_analytics import (
    CutoffViolationError,
    InvalidPeriodError,
    NoDataError,
    filter_up_to_cutoff,
    require_period,
    window_up_to_cutoff,
)

JUN, JUL, AUG, SEP = date(2019, 6, 30), date(2019, 7, 31), date(2019, 8, 31), date(2019, 9, 30)


def panel(*periods, dtype=pl.Date):
    """One row per date, numbered in the order they come."""
    return pl.DataFrame({"period_date": pl.Series(periods, dtype=dtype), "row": range(len(periods))})


def months(first, last):
    """The last day of every month between two (year, month), both included."""
    count = (last[0] - first[0]) * 12 + last[1] - first[1] + 1
    starts = pl.select(pl.date_range(date(*first, 1), date(*last, 1), "1mo")).to_series()
    assert len(starts) == count
    return starts.dt.month_end().to_list()


# The cut


def test_ac_001_every_row_up_to_the_cutoff_and_no_other():
    whole = panel(AUG, JUN, SEP, JUL, JUN, AUG)
    kept = filter_up_to_cutoff(whole, JUL)
    assert kept.rows() == [(JUN, 1), (JUL, 3), (JUN, 4)]
    assert kept.schema == whole.schema
    assert whole.height == 6


def test_ac_001_a_table_that_says_it_is_sorted_and_is_not():
    # polars believes the mark and looks for the cutoff by halves: the first row, of August, came out.
    marked = panel(AUG, JUN, JUL, AUG).with_columns(pl.col("period_date").set_sorted())
    assert filter_up_to_cutoff(marked, JUL).rows() == [(JUN, 1), (JUL, 2)]
    assert window_up_to_cutoff(marked, JUL, months=1).rows() == [(JUL, 2)]
    assert window_up_to_cutoff(marked, JUL, months=2).rows() == [(JUN, 1), (JUL, 2)]


CUTTERS = {
    "filter": lambda **cutoff: filter_up_to_cutoff(panel(JUN), **cutoff),
    "window": lambda **cutoff: window_up_to_cutoff(panel(JUN), months=1, **cutoff),
    "period": lambda **cutoff: require_period(JUN, **cutoff),
}


@pytest.mark.parametrize("cut", CUTTERS.values(), ids=CUTTERS)
def test_ac_002_the_cutoff_is_asked_for(cut):
    with pytest.raises(TypeError, match="cutoff_date"):
        cut()


@pytest.mark.parametrize("wrong", ["2019-07-31", None, 20190731, datetime(2019, 7, 31)])
@pytest.mark.parametrize("cut", CUTTERS.values(), ids=CUTTERS)
def test_ac_002_the_cutoff_is_a_date_without_a_time(cut, wrong):
    with pytest.raises(TypeError, match=f"cutoff_date .*{type(wrong).__name__}"):
        cut(cutoff_date=wrong)


@pytest.mark.parametrize("wrong", [None, [{"period_date": JUN}], panel(JUN).lazy()])
@pytest.mark.parametrize("cut", [filter_up_to_cutoff, lambda p, c: window_up_to_cutoff(p, c, months=1)])
def test_ac_002_the_panel_is_a_table(cut, wrong):
    with pytest.raises(TypeError, match=f"panel .*{type(wrong).__name__}"):
        cut(wrong, JUL)


def test_ac_003_a_panel_without_its_column():
    with pytest.raises(InvalidPeriodError, match="no period_date column"):
        filter_up_to_cutoff(panel(JUN).rename({"period_date": "date"}), JUL)


@pytest.mark.parametrize(
    "column",
    [["2019-06-30"], [20190630], [datetime(2019, 6, 30)], [None]],
    ids=["text", "number", "with time", "nothing at all"],
)
def test_ac_003_a_column_that_is_not_a_date(column):
    with pytest.raises(InvalidPeriodError, match="period_date is"):
        filter_up_to_cutoff(pl.DataFrame({"period_date": column}), JUL)


def test_ac_003_an_empty_date_is_not_dropped_in_silence():
    with pytest.raises(InvalidPeriodError, match="rows without period_date: 1$"):
        filter_up_to_cutoff(panel(JUN, None, SEP), JUL)
    with pytest.raises(InvalidPeriodError, match="rows without period_date: 2$"):
        filter_up_to_cutoff(panel(JUN, None, SEP, None), JUL)


def test_ac_004_a_date_inside_the_month():
    # The balance of August, dated on the 1st, passes a cutoff of August 1: it would be a leak of a month.
    with pytest.raises(InvalidPeriodError, match="2019-08-01"):
        filter_up_to_cutoff(panel(JUN, date(2019, 8, 1)), date(2019, 8, 1))


def test_ac_005_nothing_before_the_cutoff():
    with pytest.raises(NoDataError, match="2019-06-29"):
        filter_up_to_cutoff(panel(JUN, JUL), date(2019, 6, 29))


def test_ac_007_a_later_month_cannot_be_asked_for():
    assert require_period(JUL, JUL) is None
    assert require_period(JUN, JUL) is None
    with pytest.raises(CutoffViolationError, match="2019-08-31.*2019-08-30"):
        require_period(AUG, date(2019, 8, 30))


@pytest.mark.parametrize("day", [date(2019, 6, 15), date(2019, 9, 15)], ids=["earlier", "later"])
def test_ac_007_a_day_inside_the_month_cannot_be_asked_for(day):
    with pytest.raises(InvalidPeriodError, match=str(day)):
        require_period(day, JUL)


def test_ac_007_what_is_asked_for_is_a_date():
    with pytest.raises(TypeError, match="period_date .*str"):
        require_period("2019-06-30", JUL)


def test_ec_002_a_cutoff_after_the_panel():
    whole = panel(JUN, JUL)
    assert filter_up_to_cutoff(whole, date(2030, 1, 1)).equals(whole)
    with pytest.raises(NoDataError, match="2019-08-31"):
        window_up_to_cutoff(whole, AUG, months=2)


def test_ec_003_a_panel_without_rows():
    with pytest.raises(NoDataError):
        filter_up_to_cutoff(panel(), JUL)


def test_ec_006_a_later_row_is_not_looked_at():
    assert filter_up_to_cutoff(panel(JUN, date(2019, 8, 1)), JUL).rows() == [(JUN, 0)]


# The windows


def test_ac_006_the_last_months_closed():
    whole = panel(SEP, JUN, JUL, AUG, JUL)
    assert window_up_to_cutoff(whole, AUG, months=2).rows() == [(JUL, 2), (AUG, 3), (JUL, 4)]
    assert window_up_to_cutoff(whole, AUG, months=3).height == 4


def test_ac_006_a_missing_month_is_named():
    # The last three dates are there, but not the last three months.
    with pytest.raises(NoDataError, match=r"2 of the 4 months.*: 2019-05-31, 2019-07-31$"):
        window_up_to_cutoff(panel(date(2019, 4, 30), JUN, AUG), AUG, months=4)


@pytest.mark.parametrize(
    ("cutoff", "last"),
    [
        (date(2019, 8, 30), JUL),
        (date(2020, 2, 28), date(2020, 1, 31)),
        (date(2020, 2, 29), date(2020, 2, 29)),
        (date(2019, 2, 28), date(2019, 2, 28)),
        (date(2020, 1, 1), date(2019, 12, 31)),
    ],
)
def test_ec_001_a_month_that_is_not_closed(cutoff, last):
    whole = panel(*months((2018, 1), (2021, 12)))
    assert window_up_to_cutoff(whole, cutoff, months=1)["period_date"].to_list() == [last]


def test_ec_004_a_window_that_crosses_the_year():
    whole = panel(*months((2015, 1), (2021, 12)))
    window = window_up_to_cutoff(whole, date(2020, 2, 29), months=27)
    assert window["period_date"].to_list() == months((2017, 12), (2020, 2))


@pytest.mark.parametrize(
    ("wrong", "error"),
    [(0, ValueError), (-3, ValueError), (True, TypeError), (1.5, TypeError), ("12", TypeError)],
)
def test_ec_005_a_number_of_months_that_is_not_one(wrong, error):
    with pytest.raises(error, match="months"):
        window_up_to_cutoff(panel(JUN), JUN, months=wrong)


def test_ec_005_a_window_that_starts_before_any_calendar():
    whole = panel(date(1, 1, 31), date(1, 2, 28))
    assert window_up_to_cutoff(whole, date(1, 2, 28), months=2).height == 2
    with pytest.raises(ValueError, match="months"):
        window_up_to_cutoff(whole, date(1, 2, 28), months=3)


def test_ec_005_the_number_of_months_is_checked_before_the_panel():
    with pytest.raises(ValueError, match="months must be 1 or more"):
        window_up_to_cutoff(panel(SEP), JUN, months=0)


def test_ec_005_the_months_are_asked_for():
    assert inspect.signature(window_up_to_cutoff).parameters["months"].default is inspect.Parameter.empty
