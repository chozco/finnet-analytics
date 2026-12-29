"""A scenario over its sizes, in its three lines. The figures of the three banks were done by hand."""

import random
from collections import Counter
from dataclasses import replace
from datetime import date

import pytest
from finnet_core import FinnetError
from systems import CREDIT, CUT, HAIRCUT, OCTOBER, SETTINGS, THREE_BANKS, TWO_IMPACTS, WITHDRAWAL, OneMonth, a_bank, a_system

from finnet_analytics import CutoffViolationError
from finnet_analytics.connectors import MonthRejectedError, SyntheticConnector
from finnet_analytics.contracts import (
    Dense,
    EnsembleContagionSummary,
    Everyone,
    ExternalAssetLoss,
    OneGroup,
    PrivateCreditLoss,
    Sparse,
)
from finnet_analytics.runners import Scenario, run_curve


def curve_of(scenario, sizes, impacts=(), snapshot=THREE_BANKS, settings=SETTINGS):
    return run_curve(
        OneMonth(snapshot), scenario, OCTOBER, OCTOBER, sizes=sizes, price_impacts=impacts, settings=settings
    )


def test_ac_008_a_summary_for_each_impact_size_and_line():
    connector = OneMonth()
    curve = run_curve(
        connector, WITHDRAWAL, OCTOBER, date(2026, 12, 31), sizes=[0.1, 0.4], price_impacts=TWO_IMPACTS, settings=SETTINGS
    )
    assert connector.asked == [OCTOBER]
    assert (curve.period_date, curve.scenario, curve.settings) == (OCTOBER, WITHDRAWAL, SETTINGS)
    assert (curve.sizes, curve.price_impacts) == ((0.1, 0.4), TWO_IMPACTS)
    small, large = TWO_IMPACTS
    assert [(point.price_impact, point.size) for point in curve.points] == [
        (small, 0.1), (small, 0.4), (large, 0.1), (large, 0.4),
    ]  # fmt: skip
    for point in curve.points:
        lines = (point.sparse, point.dense, point.no_network)
        assert all(isinstance(summary, EnsembleContagionSummary) for summary in lines)
        for summary, network, ensemble in zip(
            lines, (Sparse(target_density=0.04), Dense(), Dense()), (20, 1, 1), strict=True
        ):
            spec = summary.spec
            assert (spec.network, spec.ensemble_size, spec.seed) == (network, ensemble, 42)
            assert (spec.snapshot_date, spec.price_impact) == (OCTOBER, point.price_impact)
            assert spec.shocks == WITHDRAWAL.at(point.size)
            assert spec.exercise_central_bank_puts is False
            assert (spec.other_liabilities_rank, spec.tolerance, spec.max_iterations) == ("pari_passu", 1e-9, 10_000)


# By hand, in the data model of the plan, section 9: a loss of the private credit of the three banks.
BY_HAND = {
    0.05: (0, 0, 8.75), 0.10: (1, 1, 16.5), 0.12: (2, 1, 18.8), 0.13: (3, 1, 19.95), 0.15: (3, 2, 21.75), 0.16: (3, 3, 22),
}  # fmt: skip


def test_ac_012_without_network_by_hand():
    curve = curve_of(CREDIT, list(BY_HAND))
    for point, (with_network, without, loss) in zip(curve.points, BY_HAND.values(), strict=True):
        assert point.sparse.contagion.defaults.median == with_network
        assert point.dense.contagion.defaults.median == with_network
        assert point.no_network.contagion.defaults.median == without
        assert point.no_network.direct.initial_loss_ratio == pytest.approx(loss / 22, abs=1e-12)
        assert point.no_network.contagion.debtrank_ratio.p97_5 == 0


def test_ac_012_the_rest_of_the_balance_sheet_stays():
    (point,) = curve_of(HAIRCUT, [0.5], TWO_IMPACTS[:1]).points
    assert point.no_network.network.active_institutions == 0
    assert point.no_network.direct == point.sparse.direct
    assert point.no_network.groups[0].institutions == 3


@pytest.mark.parametrize("seed", range(4))
def test_ac_012_without_network_nothing_is_lost_in_it(seed):
    rng = random.Random(seed)
    for _ in range(25):
        connector = SyntheticConnector(seed=rng.randrange(10**6), institutions=rng.randint(12, 30))
        scenario = rng.choice([CREDIT, HAIRCUT, WITHDRAWAL])
        impacts = () if scenario is CREDIT else TWO_IMPACTS
        curve = run_curve(
            connector, scenario, OCTOBER, OCTOBER, sizes=[rng.uniform(0.01, 1)], price_impacts=impacts, settings=SETTINGS
        )
        for point in curve.points:
            alone, sparse = point.no_network, point.sparse
            assert alone.contagion.debtrank_ratio.p97_5 == alone.contagion.unpaid_interbank_ratio.p97_5 == 0
            # What does not come from the network is the same in the three lines.
            assert alone.direct == sparse.direct == point.dense.direct
            for name in ("fire_sale_loss_ratio", "institutions_short_of_cash", "fraction_sold"):
                band = getattr(sparse.liquidity, name)
                assert getattr(alone.liquidity, name).median == pytest.approx(band.median, abs=1e-9)
                assert band.p02_5 == band.p97_5
            # Here everybody has equity before the shock, so the network can only add.
            assert sparse.contagion.defaults.p02_5 >= alone.contagion.defaults.median


ASSETS = ExternalAssetLoss(target=Everyone(), fraction=0.5)
LOSS = PrivateCreditLoss(target=Everyone(), fraction=0.5)


@pytest.mark.parametrize(
    ("scenario", "impacts"),
    [
        (CUT, TWO_IMPACTS),
        (Scenario(name="x", growing=(LOSS,), fixed=CUT.growing, exercise_central_bank_puts=True), TWO_IMPACTS),
        (Scenario(name="x", growing=(ASSETS,), exercise_central_bank_puts=None), ()),
        (Scenario(name="x", growing=(LOSS,), fixed=(ASSETS,), exercise_central_bank_puts=None), ()),
    ],
)
def test_ac_013_the_line_that_is_not_possible_is_empty(scenario, impacts):
    curve = curve_of(scenario, [0.2, 1.0], impacts)
    assert len(curve.points) == 2 * max(len(impacts), 1)
    for point in curve.points:
        assert point.no_network is None
        assert point.sparse.replicas.completed == 20
        assert point.dense.replicas.completed == 1


def test_ac_010_ac_011_everything_is_checked_before_it_is_asked_for():
    for sizes, impacts, problem in [([], TWO_IMPACTS, "one or more"), ([0.5], TWO_IMPACTS[:1], "needs 2")]:
        connector = OneMonth()
        with pytest.raises(ValueError, match=problem):
            run_curve(connector, WITHDRAWAL, OCTOBER, OCTOBER, sizes=sizes, price_impacts=impacts, settings=SETTINGS)
        assert connector.asked == []
    with pytest.raises(TypeError, match="sizes"):
        run_curve(OneMonth(), CREDIT, OCTOBER, OCTOBER, price_impacts=(), settings=SETTINGS)


def test_ac_014_the_errors_of_the_connector():
    class Rejects:
        def load_snapshot(self, period_date, cutoff_date):
            raise MonthRejectedError("2026-10", ("ABSENT_INSTITUTIONS",))

    with pytest.raises(MonthRejectedError, match="ABSENT_INSTITUTIONS"):
        run_curve(Rejects(), CREDIT, OCTOBER, OCTOBER, sizes=[0.5], price_impacts=(), settings=SETTINGS)
    connector = OneMonth()
    with pytest.raises(CutoffViolationError):
        run_curve(connector, CREDIT, OCTOBER, date(2026, 9, 30), sizes=[0.5], price_impacts=(), settings=SETTINGS)
    assert connector.asked == []


def test_ac_014_the_errors_of_the_engine_say_where():
    nobody = PrivateCreditLoss(target=OneGroup(institution_group="Nobody"), fraction=1.0)
    with pytest.raises(FinnetError) as error:
        curve_of(Scenario(name="lost", growing=(nobody,), exercise_central_bank_puts=None), [0.25])
    assert error.value.code == "UNKNOWN_TARGET"
    assert error.value.__notes__ == ["in lost, at size 0.25, line sparse, price impact None"]


def test_ac_014_a_connector_that_gives_another_month():
    september = type(THREE_BANKS)(**dict(THREE_BANKS) | {"period_date": date(2026, 9, 30)})
    with pytest.raises(FinnetError) as error:
        curve_of(CREDIT, [0.5], snapshot=september)
    assert error.value.code == "DATE_MISMATCH"


def test_ec_003_one_size():
    assert len(curve_of(CREDIT, [1.0]).points) == 1


def test_ec_005_nobody_lends():
    banks = [
        a_bank(f"B{n}", external_assets=100.0, external_deposits=90.0, equity=10.0, private_credit=40.0 + n)
        for n in range(4)
    ]
    for point in curve_of(CREDIT, [0.1, 0.24, 0.5], snapshot=a_system(*banks)).points:
        assert point.sparse.contagion == point.dense.contagion == point.no_network.contagion
        assert point.sparse.groups == point.no_network.groups


def test_ec_007_the_flags():
    curve = curve_of(CREDIT, [0.1, 0.2])
    assert curve.flags == ("ensemble_below_1000",)
    # The engine always marks the dense line, which has one network: that one is not a warning.
    many = curve_of(CREDIT, [0.1], settings=type(SETTINGS)(**dict(SETTINGS) | {"ensemble_size": 1000}))
    assert many.flags == ()
    failed = many.points[0].sparse.model_copy(update={"flags": ("failed_replicas", "insolvent_before_shock")})
    points = (many.points[0], replace(many.points[0], sparse=failed), replace(many.points[0], sparse=failed))
    assert Counter(replace(many, points=points).flags) == {"failed_replicas": 1, "insolvent_before_shock": 1}
