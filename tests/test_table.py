"""A curve as a table: each figure, once, with the run that made it."""

from datetime import date

import polars as pl
import pytest
from systems import CREDIT, CUT, OCTOBER, SETTINGS, THREE_BANKS, TWO_IMPACTS, WITHDRAWAL, OneMonth

from finnet_analytics import CutoffViolationError, filter_up_to_cutoff
from finnet_analytics.connectors import SyntheticConnector
from finnet_analytics.runners import run_curve
from finnet_analytics.summaries import Measure, curve_table, frontier

SEPTEMBER = date(2026, 9, 30)
MADE_UP = SyntheticConnector(seed=5, institutions=16)


def curve_of(scenario, sizes, impacts=(), connector=None, month=OCTOBER):
    return run_curve(
        connector or OneMonth(), scenario, month, month, sizes=sizes, price_impacts=impacts, settings=SETTINGS
    )


def test_ac_022_a_row_for_each_figure():
    curve = curve_of(WITHDRAWAL, [0.1, 0.4], TWO_IMPACTS, MADE_UP)
    table = curve_table(curve, OCTOBER)
    key = ["price_impact", "size", "line", "group", "measure"]
    assert table.select(key).is_unique().all()
    # Two impacts, two sizes; the system with its ten measures and four groups with six. Without network there is one
    # less in each, which is the comparison with itself.
    assert table.height == 2 * 2 * (2 * (10 + 4 * 6) + (9 + 4 * 5))
    assert set(table["group"].unique()) == {None, "Públicos", "Privados nacionales", "Privados extranjeros", "No bancarias"}
    assert set(table["price_impact"].unique()) == {'{"per_fraction_sold":0.1}', '{"per_fraction_sold":0.6}'}


def test_ac_022_the_figures_are_the_ones_of_the_summary():
    curve = curve_of(CREDIT, [0.05, 0.12])
    rows = {
        (row["size"], row["line"], row["measure"]): (row["p02_5"], row["median"], row["p97_5"])
        for row in curve_table(curve, OCTOBER).filter(pl.col("group").is_null()).iter_rows(named=True)
    }
    assert rows[0.12, "sparse", "defaults"] == (2, 2, 2)
    assert rows[0.12, "no_network", "defaults"] == (1, 1, 1)
    assert rows[0.12, "dense", "defaults_added_by_network"] == (1, 1, 1)
    assert rows[0.05, "sparse", "any_default_share"] == (None, 0, None)
    band = curve.points[0].sparse.contagion.debtrank_ratio
    assert rows[0.05, "sparse", "network_loss"] == (band.p02_5, band.median, band.p97_5)
    assert rows[0.05, "sparse", "initial_loss"] == pytest.approx((8.75 / 22,) * 3)


def test_ac_022_no_row_for_what_cannot_be_computed():
    table = curve_table(curve_of(CUT, [0.5], TWO_IMPACTS), OCTOBER)
    assert set(table["line"]) == {"sparse", "dense"}
    missing = {"total_loss", "defaults_added_by_network"}
    assert set(table["measure"]) == {measure.value for measure in Measure} - missing


def test_ac_022_two_tables_can_be_stacked_and_cut():
    tables = [
        curve_table(curve_of(CREDIT, [0.5], connector=MADE_UP, month=SEPTEMBER), SEPTEMBER),
        curve_table(curve_of(WITHDRAWAL, [0.5], TWO_IMPACTS, MADE_UP), OCTOBER),
    ]
    both = pl.concat(tables)
    assert both.height == sum(table.height for table in tables)
    assert filter_up_to_cutoff(both, date(2026, 10, 15)).equals(tables[0])


def test_ac_023_what_produced_it():
    settings = type(SETTINGS)(**dict(SETTINGS) | {"seed": 2**64 - 1})
    curve = run_curve(
        OneMonth(), CREDIT, OCTOBER, OCTOBER, sizes=[0.5], price_impacts=(), settings=settings
    )
    table = curve_table(curve, OCTOBER)
    assert table.null_count().select("period_date", "scenario", "seed", "ensemble_size").sum_horizontal().item() == 0
    assert set(table["period_date"]) == {OCTOBER}
    assert set(table["scenario"]) == {"credit"}
    assert set(table["seed"]) == {2**64 - 1}
    assert set(table["spec_version"]) == {"1.1"}
    assert set(table["engine_version"]) == {curve.points[0].sparse.engine_version}
    networks = set(table.select("line", "ensemble_size", "target_density", "other_liabilities_rank").unique().rows())
    assert networks == {
        ("sparse", 20, 0.04, "pari_passu"), ("dense", 1, None, "pari_passu"), ("no_network", 1, None, "pari_passu"),
    }  # fmt: skip


def test_ac_023_no_institution_is_named():
    curve = curve_of(CREDIT, [0.2], connector=MADE_UP)
    text = curve_table(curve, OCTOBER).write_csv()
    names = {bank.institution_id for bank in MADE_UP.load_snapshot(OCTOBER, OCTOBER).institutions}
    assert len(names) == 16
    assert not any(name in text for name in names)
    assert THREE_BANKS.institutions[0].institution_id not in curve_table(curve_of(CREDIT, [0.2]), OCTOBER).write_csv()


def test_ac_022_the_table_and_the_frontier_say_the_same():
    curve = curve_of(CREDIT, [0.05, 0.1, 0.12, 0.13, 0.15, 0.16])
    table = curve_table(curve, OCTOBER).filter(pl.col("group").is_null(), pl.col("line") == "sparse")
    for measure in Measure:
        rows = table.filter(pl.col("measure") == measure.value).sort("size")
        found = rows.filter(pl.col("median") >= 0.5)["size"].min()
        (one,) = frontier(curve, OCTOBER, measure=measure, at_least=0.5, line="sparse", group=None)
        assert one.median.size == found


def test_ec_006_a_curve_after_the_cutoff():
    with pytest.raises(CutoffViolationError):
        curve_table(curve_of(CREDIT, [0.5]), SEPTEMBER)
