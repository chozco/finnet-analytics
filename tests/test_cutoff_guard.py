from datetime import date
import pytest

from finnet_analytics.cutoff import CutoffViolationError, filter_up_to_cutoff


def test_filter_excludes_future_periods():
    rows = [
        {"period_date": date(2019, 7, 31), "value": 10.0},
        {"period_date": date(2019, 8, 31), "value": 99.0},
    ]
    kept = filter_up_to_cutoff(rows, cutoff_date=date(2019, 7, 31))
    assert len(kept) == 1
    assert kept[0]["value"] == 10.0


def test_strict_mode_raises_on_lookahead():
    rows = [{"period_date": date(2020, 1, 31), "value": 1.0}]
    with pytest.raises(CutoffViolationError):
        filter_up_to_cutoff(rows, cutoff_date=date(2019, 12, 31), strict=True)
