"""Which figure of a summary is each measure, and when there is none. The frontier and the table read them here."""

import sys
from enum import StrEnum

from finnet_analytics.contracts import Band, EnsembleContagionSummary, GroupSummary
from finnet_analytics.runners import CurvePoint, Line, Scenario


class Measure(StrEnum):
    """What can be read from a curve. The losses are shares of the equity that there was before the shock."""

    INITIAL_LOSS = "initial_loss"
    FIRE_SALE_LOSS = "fire_sale_loss"
    FIRE_SALE_LOSS_AT_BOOK = "fire_sale_loss_at_book"
    NETWORK_LOSS = "network_loss"
    TOTAL_LOSS = "total_loss"
    DEFAULTS = "defaults"
    DEFAULTS_ADDED_BY_NETWORK = "defaults_added_by_network"
    ANY_DEFAULT_SHARE = "any_default_share"
    SHORT_OF_CASH = "short_of_cash"
    UNPAID_INTERBANK = "unpaid_interbank"


class NotAvailableError(ValueError):
    """The contract does not have that figure, or the scenario does not let it be computed. It says why."""


# The lower end, the median and the upper end. A share of the networks has only the one in the middle.
_Ends = tuple[float | None, float, float | None]

_BY_GROUP = {
    Measure.INITIAL_LOSS,
    Measure.FIRE_SALE_LOSS,
    Measure.NETWORK_LOSS,
    Measure.TOTAL_LOSS,
    Measure.DEFAULTS,
    Measure.DEFAULTS_ADDED_BY_NETWORK,
}


def _why_not(scenario: Scenario, measure: Measure, line: Line, group: str | None) -> str | None:
    """Why a measure cannot be read, whatever the size. Nothing, if it can."""
    if group is not None and measure not in _BY_GROUP:
        return f"the contract does not have {measure} by group"
    if measure is Measure.TOTAL_LOSS and scenario.cuts_interbank_funding:
        return (
            "with a cut of interbank funding what is sold changes from network to network, and the bands of each channel "
            "cannot be added: the median of a sum is not the sum of the medians"
        )
    if measure is Measure.DEFAULTS_ADDED_BY_NETWORK and line == "no_network":
        return "the line without network is the one that the others are compared with"
    needs_no_network = line == "no_network" or measure is Measure.DEFAULTS_ADDED_BY_NETWORK
    return scenario.why_not_without_network if needs_no_network else None


def _ends(point: CurvePoint, measure: Measure, line: Line, group: str | None) -> _Ends:
    """The three numbers of a measure that is available."""
    if measure is Measure.DEFAULTS_ADDED_BY_NETWORK:
        # Without network there is one number, so the difference is exact in the three. It may be negative: a bank that
        # already did not pay in the network, because nobody paid it, may fall with the shock where somebody does.
        without = _defaults(point.no_network, group).median
        return tuple(end - without for end in _three(_defaults(getattr(point, line), group)))
    summary = getattr(point, line)
    if measure is Measure.TOTAL_LOSS:
        parts = [_ends(point, part, line, group) for part in _PARTS_OF_THE_TOTAL]
        return tuple(_whole(sum(ends)) for ends in zip(*parts, strict=True))
    if measure is Measure.INITIAL_LOSS:
        initial = (summary.direct if group is None else _group(summary, group)).initial_loss_ratio
        return initial, initial, initial
    if measure is Measure.ANY_DEFAULT_SHARE:
        return None, summary.contagion.any_default_share, None
    if measure is Measure.DEFAULTS:
        return _three(_defaults(summary, group))
    part, name = _PLACES[measure]
    return _three(getattr(getattr(summary, part) if group is None else _group(summary, group), name))


_PARTS_OF_THE_TOTAL = (Measure.INITIAL_LOSS, Measure.FIRE_SALE_LOSS, Measure.NETWORK_LOSS)
_PLACES = {
    Measure.FIRE_SALE_LOSS: ("liquidity", "fire_sale_loss_ratio"),
    Measure.FIRE_SALE_LOSS_AT_BOOK: ("liquidity", "fire_sale_loss_ratio_at_book"),
    Measure.NETWORK_LOSS: ("contagion", "debtrank_ratio"),
    Measure.SHORT_OF_CASH: ("liquidity", "institutions_short_of_cash"),
    Measure.UNPAID_INTERBANK: ("contagion", "unpaid_interbank_ratio"),
}


def _whole(total: float) -> float:
    """The same total, or exactly 1 if only the rounding of three figures keeps it from being all the equity.

    Without it, a system that lost everything would be at 0.9999999999999999 at some sizes and at 1 at others.
    """
    return 1.0 if abs(total - 1) <= 8 * sys.float_info.epsilon else total


def _three(band: Band) -> tuple[float, float, float]:
    return band.p02_5, band.median, band.p97_5


def _defaults(summary: EnsembleContagionSummary, group: str | None) -> Band:
    return summary.contagion.defaults if group is None else _group(summary, group).defaults


def _group(summary: EnsembleContagionSummary, name: str) -> GroupSummary:
    for group in summary.groups:
        if group.institution_group == name:
            return group
    names = ", ".join(group.institution_group for group in summary.groups)
    raise NotAvailableError(f"there is no group {name!r}: the summary has {names}")
