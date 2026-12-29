"""A scenario over a grid of sizes, next to its two base lines: the dense network, and no network at all."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import Literal

from finnet_analytics.connectors import RegulatoryConnector
from finnet_analytics.contracts import (
    Dense,
    EnsembleContagionSummary,
    InstitutionBalance,
    InstitutionMarginSnapshot,
    PriceImpact,
    Sparse,
    StressSpec,
)
from finnet_analytics.cutoff import require_period
from finnet_analytics.runners.engine import run
from finnet_analytics.runners.scenario import Scenario, Settings, _checked_impacts, _checked_sizes

Line = Literal["sparse", "dense", "no_network"]
"""The networks of the ensemble, the only one where everybody lends to everybody, and the same banks without any."""


@dataclass(frozen=True)
class CurvePoint:
    """One size with one price impact. Each summary carries the exact run that made it."""

    size: float
    price_impact: PriceImpact | None
    sparse: EnsembleContagionSummary
    dense: EnsembleContagionSummary
    no_network: EnsembleContagionSummary | None


@dataclass(frozen=True)
class Curve:
    """What a scenario does to a month, at every size. The points go by price impact, and then by size."""

    period_date: date
    scenario: Scenario
    settings: Settings
    sizes: tuple[float, ...]
    price_impacts: tuple[PriceImpact | None, ...]
    points: tuple[CurvePoint, ...]

    @property
    def flags(self) -> tuple[str, ...]:
        """What the engine warned about the sparse networks at some size, each one once."""
        return tuple(dict.fromkeys(flag for point in self.points for flag in point.sparse.flags))


def run_curve(
    connector: RegulatoryConnector,
    scenario: Scenario,
    period_date: date,
    cutoff_date: date,
    *,
    sizes: Sequence[float],
    price_impacts: Sequence[PriceImpact],
    settings: Settings,
) -> Curve:
    """Runs a scenario at every size, in three lines: the sparse networks, the dense one, and without network.

    The line without network is empty if the scenario cuts interbank funding or hits the external assets. Everything is
    checked before the first run, and the connector is asked once.

    Raises:
        ValueError: the sizes are not in order between 0 and 1, or the price impacts are not the ones that the scenario
            needs: two or more if it may force a sale, one or more if it only has a haircut of public debt, and none if it
            does not use its price.
        CutoffViolationError: the month is after the cutoff. The errors of the connector arrive as they are.
        finnet_core.FinnetError: the engine has no summary. A note says at which size, price impact and line.
    """
    require_period(period_date, cutoff_date)
    impacts = _checked_impacts(scenario, price_impacts)
    grid = _checked_sizes(sizes)
    snapshot = connector.load_snapshot(period_date, cutoff_date)
    alone = None if scenario.why_not_without_network else _without_network(snapshot)

    def summary_of(
        line: Line, balances: InstitutionMarginSnapshot, size: float, impact: PriceImpact | None
    ) -> EnsembleContagionSummary:
        spec = StressSpec(
            schema_version="1.1",
            snapshot_date=period_date,
            seed=settings.seed,
            ensemble_size=settings.ensemble_size if line == "sparse" else 1,
            network=Sparse(target_density=settings.target_density) if line == "sparse" else Dense(),
            other_liabilities_rank=settings.other_liabilities_rank,
            shocks=scenario.at(size),
            price_impact=impact,
            exercise_central_bank_puts=scenario.exercise_central_bank_puts,
            tolerance=settings.tolerance,
            max_iterations=settings.max_iterations,
        )
        try:
            return run(balances, spec, cutoff_date)
        except Exception as error:
            error.add_note(f"in {scenario.name}, at size {size}, line {line}, price impact {impact}")
            raise

    points = tuple(
        CurvePoint(
            size=size,
            price_impact=impact,
            sparse=summary_of("sparse", snapshot, size, impact),
            dense=summary_of("dense", snapshot, size, impact),
            no_network=None if alone is None else summary_of("no_network", alone, size, impact),
        )
        for impact in impacts
        for size in grid
    )
    return Curve(period_date, scenario, settings, grid, impacts, points)


def _without_network(snapshot: InstitutionMarginSnapshot) -> InstitutionMarginSnapshot:
    """The same banks, where who borrowed owes it to somebody outside, and who lent is paid by somebody outside."""
    institutions = tuple(
        InstitutionBalance(
            **dict(bank)
            | {
                "external_assets": bank.external_assets + bank.interbank_assets_total,
                "interbank_assets_total": 0.0,
                "other_liabilities": bank.other_liabilities + bank.interbank_liabilities_total,
                "interbank_liabilities_total": 0.0,
            }
        )
        for bank in snapshot.institutions
    )
    return InstitutionMarginSnapshot(**dict(snapshot) | {"institutions": institutions})
