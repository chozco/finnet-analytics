"""A real month from the files to the frontier, only where they are: git does not have them."""

import os
from datetime import date
from pathlib import Path

import pytest
from systems import CREDIT, SETTINGS, TWO_IMPACTS, WITHDRAWAL

from finnet_analytics.connectors import BcraConnector
from finnet_analytics.runners import run_curve
from finnet_analytics.summaries import Measure, curve_table, frontier

DATA = os.environ.get("FINNET_DATA_DIR")
OCTOBER = date(2026, 10, 31)


@pytest.mark.skipif(not DATA, reason="FINNET_DATA_DIR is not set")
@pytest.mark.parametrize(("scenario", "impacts"), [(CREDIT, ()), (WITHDRAWAL, TWO_IMPACTS)])
def test_ac_029_a_real_month_twice_with_the_same_bytes(scenario, impacts):
    settings = type(SETTINGS)(**dict(SETTINGS) | {"ensemble_size": 1000})
    results = []
    for _ in range(2):
        # From the files, each time.
        connector = BcraConnector(Path(DATA), repo_collateral=False)
        curve = run_curve(
            connector, scenario, OCTOBER, OCTOBER, sizes=[0.1, 0.3, 0.42, 0.6, 0.9], price_impacts=impacts, settings=settings
        )
        found = frontier(curve, OCTOBER, measure=Measure.TOTAL_LOSS, at_least=0.05, line="sparse", group=None)
        summaries = [summary.to_json() for point in curve.points for summary in (point.sparse, point.dense, point.no_network)]
        results.append((summaries, found, curve_table(curve, OCTOBER).write_csv()))
        assert "failed_replicas" not in curve.flags
        assert all(point.sparse.replicas.completed == 1000 for point in curve.points)
        assert all(one.median.size is not None for one in found)
    assert results[0] == results[1]
