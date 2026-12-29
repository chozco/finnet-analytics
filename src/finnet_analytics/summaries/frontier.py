"""The smallest shock with which something happens, read from a curve (ADR-Ensemble-0003)."""

import math
from dataclasses import dataclass
from datetime import date
from typing import get_args

from finnet_analytics.contracts import PriceImpact
from finnet_analytics.cutoff import require_period
from finnet_analytics.runners import Curve, Line, Settings
from finnet_analytics.summaries.measures import Measure, NotAvailableError, _ends, _why_not


@dataclass(frozen=True)
class Crossing:
    """The first size that reaches a threshold, and whether a larger one is below it again. No size, if none does."""

    size: float | None
    falls_back: bool


@dataclass(frozen=True)
class Frontier:
    """The frontier for one price impact. `p97_5` is the first of the three to reach it, and `p02_5` the last.

    The two ends are empty for what is one number over all the networks, such as the share with a default. The settings
    and the versions are the ones of the runs, so that the figure can be repeated.
    """

    price_impact: PriceImpact | None
    p97_5: Crossing | None
    median: Crossing
    p02_5: Crossing | None
    settings: Settings
    spec_version: str
    engine_version: str


def frontier(
    curve: Curve, cutoff_date: date, *, measure: Measure, at_least: float, line: Line, group: str | None
) -> tuple[Frontier, ...]:
    """The first size with which a measure is `at_least` something, for each price impact of the curve.

    It compares the figures as they are, one size at a time: the effect of the network goes up and down with the shock,
    so what happens between two sizes, or after the last one, is not known.

    Raises:
        CutoffViolationError: the curve is of a month after the cutoff.
        ValueError: `at_least` is not above 0, or there is no such measure or line.
        NotAvailableError: that figure does not exist for this scenario, line or group. It says why.
    """
    require_period(curve.period_date, cutoff_date)
    if not (at_least > 0 and math.isfinite(at_least)):
        raise ValueError(f"at_least must be above 0, and is {at_least}: with less, the smallest size always reaches it")
    # A measure is also a text, and somebody may write it.
    measure = Measure(measure)
    if line not in get_args(Line):
        raise ValueError(f"there is no line {line!r}: they are {', '.join(get_args(Line))}")
    if why := _why_not(curve.scenario, measure, line, group):
        raise NotAvailableError(f"{measure} in {curve.scenario.name}: {why}")

    frontiers = []
    for impact in curve.price_impacts:
        rows = [_ends(point, measure, line, group) for point in curve.points if point.price_impact == impact]
        lower, median, upper = (_crossing(curve.sizes, end, at_least) for end in zip(*rows, strict=True))
        summary = curve.points[0].sparse
        frontiers.append(
            Frontier(
                price_impact=impact,
                p97_5=upper,
                median=median,
                p02_5=lower,
                settings=curve.settings,
                spec_version=summary.spec.schema_version,
                engine_version=summary.engine_version,
            )
        )
    return tuple(frontiers)


def _crossing(sizes: tuple[float, ...], values: tuple[float | None, ...], at_least: float) -> Crossing | None:
    if values[0] is None:
        return None
    reached = [value >= at_least for value in values]
    if not any(reached):
        return Crossing(size=None, falls_back=False)
    first = reached.index(True)
    return Crossing(size=sizes[first], falls_back=not all(reached[first:]))
