"""The smallest shock with which something happens. The curves of the three banks were done by hand."""

import math
import random
from dataclasses import replace
from datetime import date

import pytest
from systems import A4, CREDIT, CUT, HAIRCUT, OCTOBER, SETTINGS, THREE_BANKS, TWO_IMPACTS, WITHDRAWAL, OneMonth

from finnet_analytics import CutoffViolationError
from finnet_analytics.connectors import SyntheticConnector
from finnet_analytics.contracts import ExternalAssetAmountLoss, OneInstitution, PrivateCreditLoss
from finnet_analytics.runners import Scenario, run_curve
from finnet_analytics.summaries import Crossing, Measure, NotAvailableError, curve_table, frontier
from finnet_analytics.summaries.measures import _ends, _whole

SIZES = [0.05, 0.10, 0.12, 0.13, 0.15, 0.16]


def curve_of(scenario, sizes=SIZES, impacts=(), snapshot=THREE_BANKS):
    return run_curve(
        OneMonth(snapshot), scenario, OCTOBER, OCTOBER, sizes=sizes, price_impacts=impacts, settings=SETTINGS
    )


def only(curve, measure, at_least, line="sparse", group=None):
    """The frontier of a curve with one impact."""
    (one,) = frontier(curve, OCTOBER, measure=measure, at_least=at_least, line=line, group=group)
    return one


NEVER = Crossing(size=None, falls_back=False)


# The network adds 0, 0, 1, 2, 1 and 0 defaults; there are 0, 1, 2, 3, 3 and 3, and 0, 1, 1, 1, 2 and 3 without it.
@pytest.mark.parametrize(
    ("measure", "line", "at_least", "size", "falls_back"),
    [
        (Measure.DEFAULTS, "sparse", 1, 0.10, False),
        (Measure.DEFAULTS, "sparse", 2, 0.12, False),
        (Measure.DEFAULTS, "sparse", 3, 0.13, False),
        (Measure.DEFAULTS, "dense", 3, 0.13, False),
        (Measure.DEFAULTS, "no_network", 1, 0.10, False),
        (Measure.DEFAULTS, "no_network", 2, 0.15, False),
        (Measure.DEFAULTS, "no_network", 3, 0.16, False),
        (Measure.INITIAL_LOSS, "sparse", 0.5, 0.10, False),
        (Measure.INITIAL_LOSS, "no_network", 0.9, 0.13, False),
        (Measure.ANY_DEFAULT_SHARE, "sparse", 0.5, 0.10, False),
    ],
)
def test_ac_015_by_hand(measure, line, at_least, size, falls_back):
    found = only(curve_of(CREDIT), measure, at_least, line)
    assert found.median == Crossing(size=size, falls_back=falls_back)
    assert found.price_impact is None


def test_ac_015_exactly_at_the_threshold():
    curve = curve_of(CREDIT)
    exactly = curve.points[2].sparse.direct.initial_loss_ratio
    assert only(curve, Measure.INITIAL_LOSS, exactly).median.size == 0.12
    assert only(curve, Measure.INITIAL_LOSS, math.nextafter(exactly, 1)).median.size == 0.13


def test_ac_015_one_for_each_price_impact():
    curve = curve_of(WITHDRAWAL, [0.1, 0.2, 0.4, 0.8], TWO_IMPACTS)
    # What is lost at 0.2 if the price falls much: if it falls little, it takes a larger withdrawal.
    lost = curve.points[5].sparse.liquidity.fire_sale_loss_ratio.median
    small, large = frontier(
        curve, OCTOBER, measure=Measure.FIRE_SALE_LOSS, at_least=lost, line="sparse", group=None
    )
    assert (small.price_impact, large.price_impact) == TWO_IMPACTS
    assert large.median.size == 0.2
    assert small.median.size in (0.4, 0.8, None)


@pytest.mark.parametrize("seed", range(3))
def test_ac_015_the_three_ends_are_in_order(seed):
    rng = random.Random(seed)
    sizes = [size / 20 for size in range(1, 21)]
    for _ in range(6):
        connector = SyntheticConnector(seed=rng.randrange(10**6), institutions=20)
        curve = run_curve(connector, CREDIT, OCTOBER, OCTOBER, sizes=sizes, price_impacts=(), settings=SETTINGS)
        for measure in Measure:
            found = only(curve, measure, rng.choice([0.01, 0.1, 1, 2]))
            if measure is Measure.ANY_DEFAULT_SHARE:
                continue
            first, middle, last = (
                math.inf if end.size is None else end.size for end in (found.p97_5, found.median, found.p02_5)
            )
            assert first <= middle <= last


def test_ac_016_it_goes_back():
    curve = curve_of(CREDIT)
    added = Measure.DEFAULTS_ADDED_BY_NETWORK
    for line in ("sparse", "dense"):
        assert only(curve, added, 1, line).median == Crossing(size=0.12, falls_back=True)
        assert only(curve, added, 2, line).median == Crossing(size=0.13, falls_back=True)
        assert only(curve, added, 3, line).median == NEVER


def test_ac_016_it_does_not_go_back():
    # Only the first bank loses, and the others fall because of it: 0, 1 and 2 of them.
    first = PrivateCreditLoss(target=OneInstitution(institution_id="B1"), fraction=1.0)
    curve = curve_of(Scenario(name="first", growing=(first,), exercise_central_bank_puts=None), [0.05, 0.1, 0.3, 0.4, 1])
    assert only(curve, Measure.DEFAULTS_ADDED_BY_NETWORK, 1).median == Crossing(size=0.3, falls_back=False)
    assert only(curve, Measure.DEFAULTS_ADDED_BY_NETWORK, 2).median == Crossing(size=0.4, falls_back=False)


def test_ac_016_never():
    found = only(curve_of(CREDIT, [0.01, 0.05]), Measure.DEFAULTS, 1)
    assert (found.p97_5, found.median, found.p02_5) == (NEVER, NEVER, NEVER)


def test_ac_017_the_total():
    # The initial loss is 8,75 of 22, and the network brings the total to 20 of 22 at the first size.
    curve = curve_of(CREDIT)
    first = curve.points[0].sparse
    total = first.direct.initial_loss_ratio + first.contagion.debtrank_ratio.median
    assert first.direct.initial_loss_ratio == pytest.approx(8.75 / 22)
    assert only(curve, Measure.TOTAL_LOSS, 0.9).median == Crossing(size=0.05, falls_back=False)
    assert only(curve, Measure.TOTAL_LOSS, total).median.size == 0.05
    assert only(curve, Measure.TOTAL_LOSS, total + 1e-6).median.size == 0.10
    assert only(curve, Measure.TOTAL_LOSS, 0.9, "no_network").median.size == 0.13


def test_ac_017_the_total_counts_the_sales():
    curve = curve_of(WITHDRAWAL, [0.3], TWO_IMPACTS)
    summary = curve.points[1].sparse
    parts = [summary.direct.initial_loss_ratio, summary.liquidity.fire_sale_loss_ratio.median]
    parts.append(summary.contagion.debtrank_ratio.median)
    assert parts[1] > 0
    for total, reached in [(sum(parts), 0.3), (sum(parts) + 1e-9, None)]:
        found = frontier(curve, OCTOBER, measure=Measure.TOTAL_LOSS, at_least=total, line="sparse", group=None)
        assert found[1].median.size == reached


def test_ac_017_not_with_a_cut():
    curve = curve_of(CUT, [0.5, 1.0], TWO_IMPACTS)
    with pytest.raises(NotAvailableError, match="total_loss in cut: .*the median of a sum is not the sum of the medians"):
        frontier(curve, OCTOBER, measure=Measure.TOTAL_LOSS, at_least=0.1, line="sparse", group=None)
    for measure in (Measure.FIRE_SALE_LOSS, Measure.NETWORK_LOSS, Measure.DEFAULTS, Measure.SHORT_OF_CASH):
        assert len(frontier(curve, OCTOBER, measure=measure, at_least=0.1, line="dense", group=None)) == 2


def test_ac_018_the_added_ones_may_be_negative():
    # With a loss of 6 %, V falls if somebody pays it, and in the network it was already not paying.
    curve = curve_of(CREDIT, [0.04, 0.06, 0.5], snapshot=A4)
    assert curve.flags == ("ensemble_below_1000", "insolvent_before_shock")
    added = [_ends(point, Measure.DEFAULTS_ADDED_BY_NETWORK, "sparse", None) for point in curve.points]
    assert added == [(0, 0, 0), (-1, -1, -1), (-1, -1, -1)]
    assert only(curve, Measure.DEFAULTS_ADDED_BY_NETWORK, 1).median == NEVER


AMOUNT = ExternalAssetAmountLoss(target=OneInstitution(institution_id="B1"), amount=10.0)


@pytest.mark.parametrize(
    ("scenario", "impacts", "why"),
    [
        (CUT, TWO_IMPACTS, "there is no interbank funding to cut"),
        (Scenario(name="amount", growing=(AMOUNT,), exercise_central_bank_puts=None), (), "external_asset_loss would"),
    ],
)
def test_ac_019_what_needs_the_empty_line(scenario, impacts, why):
    curve = curve_of(scenario, [0.4, 0.6], impacts)
    for measure, line in [(Measure.DEFAULTS, "no_network"), (Measure.DEFAULTS_ADDED_BY_NETWORK, "sparse")]:
        with pytest.raises(NotAvailableError, match=why):
            frontier(curve, OCTOBER, measure=measure, at_least=1, line=line, group=None)
    assert frontier(curve, OCTOBER, measure=Measure.DEFAULTS, at_least=1, line="sparse", group=None)


def test_ac_019_by_hand_without_the_empty_line():
    # B1 has 5 of equity and loses 10 at size 1: it falls over 0.5, and not at it.
    curve = curve_of(Scenario(name="amount", growing=(AMOUNT,), exercise_central_bank_puts=None), [0.4, 0.5, 0.6])
    assert only(curve, Measure.DEFAULTS, 1).median == Crossing(size=0.6, falls_back=False)


def test_ac_019_the_base_line_is_not_compared_with_itself():
    with pytest.raises(NotAvailableError, match="is the one that the others are compared with"):
        only(curve_of(CREDIT), Measure.DEFAULTS_ADDED_BY_NETWORK, 1, "no_network")


def a_system_by_groups():
    return run_curve(
        SyntheticConnector(seed=5, institutions=16),
        CREDIT, OCTOBER, OCTOBER, sizes=[0.1, 0.2, 0.3, 0.5, 1.0], price_impacts=(), settings=SETTINGS,
    )  # fmt: skip


@pytest.mark.parametrize("measure", [m for m in Measure if "loss" in m and "book" not in m or "defaults" in m])
def test_ac_020_by_group(measure):
    curve = a_system_by_groups()
    names = {
        Measure.INITIAL_LOSS: lambda g: g.initial_loss_ratio,
        Measure.FIRE_SALE_LOSS: lambda g: g.fire_sale_loss_ratio.median,
        Measure.NETWORK_LOSS: lambda g: g.debtrank_ratio.median,
        Measure.TOTAL_LOSS: lambda g: g.initial_loss_ratio + g.fire_sale_loss_ratio.median + g.debtrank_ratio.median,
        Measure.DEFAULTS: lambda g: g.defaults.median,
    }
    for group in ("Públicos", "No bancarias"):
        rows = []
        for point in curve.points:
            here, alone = (
                next(g for g in summary.groups if g.institution_group == group)
                for summary in (point.sparse, point.no_network)
            )
            added = here.defaults.median - alone.defaults.median
            rows.append(names[measure](here) if measure in names else added)
        at_least = max(rows)
        if at_least <= 0:
            assert only(curve, measure, 1e-9, group=group).median == NEVER
            continue
        assert only(curve, measure, at_least, group=group).median.size == curve.sizes[rows.index(at_least)]


@pytest.mark.parametrize(
    "measure",
    [Measure.FIRE_SALE_LOSS_AT_BOOK, Measure.ANY_DEFAULT_SHARE, Measure.SHORT_OF_CASH, Measure.UNPAID_INTERBANK],
)
def test_ac_020_what_the_contract_does_not_have_by_group(measure):
    curve = a_system_by_groups()
    with pytest.raises(NotAvailableError, match=f"the contract does not have {measure} by group"):
        only(curve, measure, 0.1, group="Públicos")


def test_ac_020_a_group_that_is_not_there():
    with pytest.raises(NotAvailableError, match="there is no group 'Otros': the summary has .*Públicos"):
        only(a_system_by_groups(), Measure.DEFAULTS, 1, group="Otros")


def test_ac_021_without_a_band():
    found = only(curve_of(CREDIT), Measure.ANY_DEFAULT_SHARE, 0.5)
    assert (found.p97_5, found.p02_5) == (None, None)
    assert found.median.size == 0.10


def test_ac_015_each_measure_reads_its_own_figure():
    curve = curve_of(HAIRCUT, [1.0], TWO_IMPACTS[:1])
    point = curve.points[0]
    # Each figure gets another number, so that a measure that reads its neighbour is seen.
    liquidity = point.sparse.liquidity
    band = type(liquidity.fire_sale_loss_ratio)

    def three(middle):
        return band(p02_5=middle - 0.01, median=middle, p97_5=middle + 0.01)

    contagion = point.sparse.contagion.model_copy(
        update={"debtrank_ratio": three(0.3), "unpaid_interbank_ratio": three(0.4), "any_default_share": 0.5}
    )
    liquidity = liquidity.model_copy(
        update={
            "fire_sale_loss_ratio": three(0.1),
            "fire_sale_loss_ratio_at_book": three(0.05),
            "institutions_short_of_cash": three(0.6),
        }
    )
    sparse = point.sparse.model_copy(update={"liquidity": liquidity, "contagion": contagion})
    curve = replace(curve, points=(replace(point, sparse=sparse),))
    for measure, middle in {
        Measure.FIRE_SALE_LOSS: 0.1, Measure.FIRE_SALE_LOSS_AT_BOOK: 0.05, Measure.NETWORK_LOSS: 0.3,
        Measure.UNPAID_INTERBANK: 0.4, Measure.SHORT_OF_CASH: 0.6,
    }.items():  # fmt: skip
        for at_least, reached in [(middle - 0.01, 3), (middle, 2), (middle + 0.01, 1), (middle + 0.02, 0)]:
            found = only(curve, measure, at_least)
            assert sum(end.size == 1.0 for end in (found.p97_5, found.median, found.p02_5)) == reached, measure
    assert only(curve, Measure.ANY_DEFAULT_SHARE, 0.5).median.size == 1.0
    assert only(curve, Measure.ANY_DEFAULT_SHARE, 0.51).median.size is None


@pytest.mark.parametrize("at_least", [0, -0.1, math.nan, math.inf])
def test_ec_004_a_threshold_of_zero(at_least):
    with pytest.raises(ValueError, match="must be above 0"):
        only(curve_of(CREDIT, [0.5]), Measure.DEFAULTS, at_least)


def test_ec_006_a_curve_after_the_cutoff():
    curve = curve_of(CREDIT, [0.5])
    with pytest.raises(CutoffViolationError):
        frontier(curve, date(2026, 10, 30), measure=Measure.DEFAULTS, at_least=1, line="sparse", group=None)


def test_ec_003_one_size_never_goes_back():
    assert only(curve_of(CREDIT, [0.13]), Measure.DEFAULTS_ADDED_BY_NETWORK, 2).median == Crossing(0.13, False)


def wide(point, **bands):
    """The same point with a band that has width in the places that are said. Its first group has half of each one."""
    summary = point.sparse
    fire, debt, defaults = (bands[name] for name in ("fire", "debt", "defaults"))
    ratio, count = type(summary.contagion.debtrank_ratio), type(summary.contagion.defaults)

    def three(share):
        ends = [[end * share for end in band] for band in (fire, debt, defaults)]
        kinds = {"fire_sale_loss_ratio": ratio, "debtrank_ratio": ratio, "defaults": count}
        return {
            name: kind(p02_5=low, median=middle, p97_5=high)
            for (name, kind), (low, middle, high) in zip(kinds.items(), ends, strict=True)
        }

    system, half = three(1), three(0.5)
    first, *rest = summary.groups
    sparse = summary.model_copy(
        update={
            "liquidity": summary.liquidity.model_copy(update={"fire_sale_loss_ratio": system["fire_sale_loss_ratio"]}),
            "contagion": summary.contagion.model_copy(
                update={name: system[name] for name in ("debtrank_ratio", "defaults")}
            ),
            "direct": summary.direct.model_copy(update={"initial_loss_ratio": 0.125}),
            "groups": (first.model_copy(update=half | {"initial_loss_ratio": 0.0625}), *rest),
        }
    )
    return replace(point, sparse=sparse)


@pytest.mark.parametrize("by_group", [False, True])
def test_ac_015_ac_020_the_three_ends_of_each_measure(by_group):
    # Every number is another one, so that an end that reads its neighbour is seen.
    curve = curve_of(WITHDRAWAL, [0.5], TWO_IMPACTS)
    bands = {"fire": (0.0625, 0.09375, 0.109375), "debt": (0.25, 0.375, 0.4375), "defaults": (5, 6, 8)}
    curve = replace(curve, points=tuple(wide(point, **bands) for point in curve.points))
    group = curve.points[0].sparse.groups[0].institution_group if by_group else None
    without = curve.points[0].no_network.contagion.defaults.median
    share = 0.5 if by_group else 1
    defaults = tuple(end * share for end in bands["defaults"])
    expected = {
        Measure.INITIAL_LOSS: (0.125 * share,) * 3,
        Measure.FIRE_SALE_LOSS: tuple(end * share for end in bands["fire"]),
        Measure.NETWORK_LOSS: tuple(end * share for end in bands["debt"]),
        Measure.TOTAL_LOSS: tuple(end * share for end in (0.4375, 0.59375, 0.671875)),
        Measure.DEFAULTS: defaults,
        Measure.DEFAULTS_ADDED_BY_NETWORK: tuple(end - without for end in defaults),
    }
    table = curve_table(curve, OCTOBER)
    rows = {
        row["measure"]: (row["p02_5"], row["median"], row["p97_5"])
        for row in table.iter_rows(named=True)
        if (row["line"], row["group"], row["price_impact"]) == ("sparse", group, '{"per_fraction_sold":0.1}')
    }
    for measure, ends in expected.items():
        assert _ends(curve.points[0], measure, "sparse", group) == ends, measure
        assert rows[measure.value] == ends, measure


def test_ac_016_it_goes_back_and_comes_again():
    # The network adds 0, 1, 0 and 2: at the last size it is over the threshold, and in the middle it was not.
    curve = curve_of(CREDIT, [0.05, 0.12, 0.13, 0.15])
    points = [
        wide(point, fire=(0, 0, 0), debt=(0, 0, 0), defaults=(number,) * 3)
        for point, number in zip(curve.points, (0, 2, 1, 4), strict=True)
    ]
    curve = replace(curve, points=tuple(points))
    assert only(curve, Measure.DEFAULTS_ADDED_BY_NETWORK, 1).median == Crossing(size=0.12, falls_back=True)
    assert only(curve, Measure.DEFAULTS, 2).median == Crossing(size=0.12, falls_back=True)
    assert only(curve, Measure.DEFAULTS, 4).median == Crossing(size=0.15, falls_back=False)


@pytest.mark.parametrize(("seed", "institutions", "step"), [(2, 15, 0.04), (24, 15, 0.04), (3, 20, 0.02)])
def test_ac_017_all_the_equity_is_exactly_one(seed, institutions, step):
    # The sum of three figures may be 0.9999999999999999 when everything was lost.
    sizes = [round(step * number, 2) for number in range(1, int(1 / step) + 1)]
    connector = SyntheticConnector(seed=seed, institutions=institutions)
    curve = run_curve(connector, CREDIT, OCTOBER, OCTOBER, sizes=sizes, price_impacts=(), settings=SETTINGS)
    for group in (None, *(group.institution_group for group in curve.points[0].sparse.groups)):
        exactly, almost = (only(curve, Measure.TOTAL_LOSS, at_least, group=group).median for at_least in (1.0, 1 - 1e-12))
        assert exactly == almost
        assert exactly.falls_back is False
    totals = [end for point in curve.points for end in _ends(point, Measure.TOTAL_LOSS, "sparse", None)]
    assert max(totals) == 1.0
    # What is really less than 1 stays as it is, also next to it.
    assert _ends(curve.points[0], Measure.TOTAL_LOSS, "sparse", None)[1] < 1
    assert [_whole(total) for total in (0.999, 1 - 1e-12, 1 - 2**-53, 1.0, 1 + 2**-52)] == [0.999, 1 - 1e-12, 1, 1, 1]


def test_ac_015_the_measure_and_the_line_may_be_written():
    curve = curve_of(CREDIT)
    assert only(curve, "total_loss", 0.9) == only(curve, Measure.TOTAL_LOSS, 0.9)
    with pytest.raises(ValueError, match="'losses' is not a valid Measure"):
        only(curve, "losses", 0.9)
    with pytest.raises(ValueError, match="there is no line 'Sparse': they are sparse, dense, no_network"):
        only(curve, Measure.DEFAULTS, 1, "Sparse")
    with pytest.raises(NotAvailableError, match="the median of a sum"):
        frontier(curve_of(CUT, [0.5], TWO_IMPACTS), OCTOBER, measure="total_loss", at_least=1, line="sparse", group=None)


def test_ac_015_a_frontier_says_what_made_it():
    curve = curve_of(CREDIT)
    found = only(curve, Measure.DEFAULTS, 1)
    assert found.settings == SETTINGS
    assert (found.spec_version, found.engine_version) == ("1.1", curve.points[0].sparse.engine_version)
