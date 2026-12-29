"""A curve as a table: a row for each figure, with the run that made it."""

from datetime import date
from typing import get_args

import polars as pl

from finnet_analytics.cutoff import require_period
from finnet_analytics.runners import Curve, Line
from finnet_analytics.summaries.measures import Measure, _ends, _why_not

# Written, so that two tables can be stacked also when a column of one of them is empty.
_COLUMNS = {
    "period_date": pl.Date,
    "scenario": pl.String,
    "price_impact": pl.String,
    "size": pl.Float64,
    "line": pl.String,
    "group": pl.String,
    "measure": pl.String,
    "p02_5": pl.Float64,
    "median": pl.Float64,
    "p97_5": pl.Float64,
    "seed": pl.UInt64,
    "ensemble_size": pl.Int64,
    "target_density": pl.Float64,
    "other_liabilities_rank": pl.String,
    "spec_version": pl.String,
    "engine_version": pl.String,
}


def curve_table(curve: Curve, cutoff_date: date) -> pl.DataFrame:
    """Every figure of a curve, for the system and by group, with its median and the two ends of its band.

    `group` is empty for the whole system, and `price_impact` is the text of its document. What cannot be computed has
    no row. The shocks are not in it: `scenario` is the name that somebody gave them, so two scenarios need two names. It
    has a `period_date`, so the tables of several months can be stacked and cut with `filter_up_to_cutoff`.

    Raises:
        CutoffViolationError: the curve is of a month after the cutoff.
    """
    require_period(curve.period_date, cutoff_date)
    rows = []
    for point in curve.points:
        impact = None if point.price_impact is None else point.price_impact.model_dump_json()
        for line in get_args(Line):
            summary = getattr(point, line)
            if summary is None:
                continue
            groups = [None, *(group.institution_group for group in summary.groups)]
            spec = summary.spec
            density = curve.settings.target_density if line == "sparse" else None
            made_by = (spec.seed, spec.ensemble_size, density, spec.other_liabilities_rank)
            made_by += (spec.schema_version, summary.engine_version)
            rows += [
                (
                    *(curve.period_date, curve.scenario.name, impact, point.size, line, group, measure.value),
                    *_ends(point, measure, line, group),
                    *made_by,
                )
                for group in groups
                for measure in Measure
                if _why_not(curve.scenario, measure, line, group) is None
            ]
    return pl.DataFrame(rows, schema=_COLUMNS, orient="row")
