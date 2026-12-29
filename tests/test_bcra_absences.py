"""Who did not report a month, and how much they weighed. The weights are by hand."""

from datetime import date

import polars as pl
import pytest

from finnet_analytics.connectors.bcra.absences import _absent, _shares

JANUARY, FEBRUARY, MARCH, APRIL = date(2002, 1, 31), date(2002, 2, 28), date(2002, 3, 31), date(2002, 4, 30)
AMOUNTS = ["assets", "loans_given", "loans_taken"]


def totals(*rows):
    return pl.DataFrame(rows, schema=["period_date", "institution_id", *AMOUNTS], orient="row")


def exits(*rows):
    return pl.DataFrame(rows, schema={"exit_date": pl.Date, "institution_id": pl.String}, orient="row")


# A is always there. B stops after February, C after January, and D opens in April.
TOTALS = totals(
    (FEBRUARY, "B", 40, 5, 7),
    (JANUARY, "A", 900, 60, 0),
    (JANUARY, "B", 30, 4, 6),
    (JANUARY, "C", 20, 0, 3),
    (FEBRUARY, "A", 900, 60, 0),
    (MARCH, "A", 940, 95, 90),
    (APRIL, "A", 940, 95, 90),
    (APRIL, "D", 1, 0, 0),
)


def who(day, *closed):
    return [(bank.institution_id, bank.last_period) for bank in _absent(TOTALS, exits(*closed), day)]


def test_ac_012_absent_and_not_absent():
    assert who(JANUARY) == []
    assert who(FEBRUARY) == [("C", JANUARY)]
    # D did not report in March because it had not opened.
    assert who(MARCH) == [("B", FEBRUARY), ("C", JANUARY)]
    assert who(MARCH, (date(2002, 3, 7), "C")) == [("B", FEBRUARY)]
    assert who(MARCH, (date(2002, 4, 7), "C")) == [("B", FEBRUARY), ("C", JANUARY)]
    assert who(APRIL, (date(2002, 4, 7), "C"), (date(2002, 2, 28), "B")) == []


def test_ac_012_with_its_last_amounts():
    b, c = _absent(TOTALS, exits(), MARCH)
    assert (b.assets, b.loans_given, b.loans_taken) == (40.0, 5.0, 7.0)
    assert (c.assets, c.loans_given, c.loans_taken) == (20.0, 0.0, 3.0)


def test_ac_013_the_weight():
    # 60 over 940 + 60; 5 over 95 + 5; 10 over 90 + 10.
    march = TOTALS.filter(pl.col("period_date") == MARCH)
    assert _shares(_absent(TOTALS, exits(), MARCH), march) == {"assets": 0.06, "loans_given": 0.05, "loans_taken": 0.1}


def test_ac_013_nothing_over_nothing():
    march = totals((MARCH, "A", 940, 0, 0))
    before = totals((FEBRUARY, "B", 60, 0, 0))
    absent = _absent(pl.concat([before, march]), exits(), MARCH)
    assert _shares(absent, march) == {"assets": 0.06, "loans_given": 0.0, "loans_taken": 0.0}
    assert _shares([], march) == {"assets": 0.0, "loans_given": 0.0, "loans_taken": 0.0}


def test_ac_013_all_of_it():
    march = totals((MARCH, "A", 940, 0, 0))
    before = totals((FEBRUARY, "B", 60, 8, 0))
    assert _shares(_absent(pl.concat([before, march]), exits(), MARCH), march)["loans_given"] == 1.0


@pytest.mark.parametrize(("day", "absent"), [(date(2002, 3, 30), []), (MARCH, []), (date(2002, 4, 1), ["B"])])
def test_ec_001_an_exit_on_the_last_day(day, absent):
    closed = exits((day, "B"), (JANUARY, "C"))
    assert [bank.institution_id for bank in _absent(TOTALS, closed, MARCH)] == absent


def test_ec_002_reports_after_its_exit():
    # B closed in January and reported in February: it is there. In March it does not report, and it had closed.
    closed = (JANUARY, "B")
    assert who(FEBRUARY, closed) == [("C", JANUARY)]
    assert who(MARCH, closed) == [("C", JANUARY)]


def test_ec_003_without_a_row():
    assert who(APRIL) == [("B", FEBRUARY), ("C", JANUARY)]


def test_ec_004_a_negative_loan():
    march = totals((MARCH, "A", 940, 95, 90), (MARCH, "E", 0, -50, 0))
    before = totals((FEBRUARY, "B", 60, -40, 10), (FEBRUARY, "C", 0, 5, 0))
    shares = _shares(_absent(pl.concat([before, march]), exits(), MARCH), march)
    assert shares == {"assets": 0.06, "loans_given": 0.05, "loans_taken": 0.1}
