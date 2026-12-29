"""Principle I: nothing after the cutoff changes what comes out, in any function of the package."""

import dataclasses
import functools
import itertools
import json
import re
import shutil
import types
from calendar import monthrange
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from typing import Any, NewType, Protocol, TypeVar

import polars as pl
import pytest
from bcra_files import KINDS, alter_the_future_of, draw_source, write_files
from lookahead import (
    alter_the_future,
    assert_ignores_the_future,
    draw,
    functions_of,
    is_of_a_source,
    modules_of,
    read,
)
from pydantic import BaseModel
from systems import SETTINGS, TWO_IMPACTS, WITHDRAWAL

import finnet_analytics
from finnet_analytics import NoDataError, filter_up_to_cutoff, require_period, window_up_to_cutoff
from finnet_analytics.connectors import BcraConnector, MonthRejectedError, SyntheticConnector
from finnet_analytics.connectors.bcra import AbsentInstitution, BcraMonth
from finnet_analytics.connectors.bcra.groups import _WORDS as WORDS
from finnet_analytics.contracts import (
    EnsembleContagionSummary,
    Everyone,
    GroupSummary,
    InstitutionBalance,
    InstitutionMarginSnapshot,
    OneGroup,
    PrivateCreditLoss,
    Sparse,
    StressSpec,
)
from finnet_analytics.runners import Curve, Scenario, run, run_curve
from finnet_analytics.summaries import Frontier, Measure, curve_table, frontier

DRAWS = range(300)


def the_first_month_can_be_asked_for(panel, cutoff_date):
    # It has no panel to look at. It is here so that nobody has to remember an exception to the rule.
    return require_period(filter_up_to_cutoff(panel, cutoff_date)["period_date"].min(), cutoff_date)


def last_month_closed(cutoff_date: date) -> date:
    return (cutoff_date + timedelta(days=1)).replace(day=1) - timedelta(days=1)


def a_made_up_month(_, cutoff_date):
    # It has no source: what could look ahead is a generator that goes from month to month.
    connector = SyntheticConnector(seed=1, institutions=12)
    return connector.load_snapshot(last_month_closed(cutoff_date), cutoff_date)


def a_run_of_a_made_up_month(_, cutoff_date):
    snapshot = a_made_up_month(_, cutoff_date)
    return run(snapshot, A_LOSS.model_copy(update={"snapshot_date": snapshot.period_date}), cutoff_date)


A_LOSS = StressSpec(
    schema_version="1.1",
    snapshot_date=date(2018, 1, 31),
    seed=1,
    ensemble_size=10,
    network=Sparse(target_density=0.1),
    other_liabilities_rank="pari_passu",
    shocks=(PrivateCreditLoss(target=Everyone(), fraction=0.2),),
    price_impact=None,
    exercise_central_bank_puts=None,
    tolerance=1e-9,
    max_iterations=1000,
)


# Every function that takes or returns a panel or balance sheets, or asks for a month.
# A plan that adds one adds its case.
CASES = {
    "finnet_analytics.connectors.synthetic.SyntheticConnector.load_snapshot": a_made_up_month,
    "finnet_analytics.cutoff.guard.filter_up_to_cutoff": filter_up_to_cutoff,
    "finnet_analytics.runners.engine.run": a_run_of_a_made_up_month,
    "finnet_analytics.cutoff.guard.require_period": the_first_month_can_be_asked_for,
    "finnet_analytics.cutoff.guard.window_up_to_cutoff": functools.partial(window_up_to_cutoff, months=2),
}


# The same for the connectors that read files. Each one takes the connector, already open over the files of a draw.


def what_can_be_compared(snapshot: InstitutionMarginSnapshot) -> dict[str, object]:
    # The fingerprint is the one of the whole file, and it changes with any byte, also of the future.
    return snapshot.model_dump(exclude={"source": {"sha256"}})


def one_before(month: date) -> date:
    """What happened between the two is known in the run, and it is after the month."""
    return last_month_closed(month - timedelta(days=60))


def bcra_snapshots(connector, cutoff_date):
    return what_can_be_compared(connector.load_snapshot(last_month_closed(cutoff_date), cutoff_date))


def bcra_months(connector, cutoff_date):
    month = connector.load_month(last_month_closed(cutoff_date), cutoff_date)
    return what_can_be_compared(month.snapshot), month.report


def bcra_months_before(connector, cutoff_date):
    month = connector.load_month(one_before(last_month_closed(cutoff_date)), cutoff_date)
    return what_can_be_compared(month.snapshot), month.report


def bcra_saved(connector, cutoff_date, *, folder):
    shutil.rmtree(folder, ignore_errors=True)
    connector.save_month(folder, last_month_closed(cutoff_date), cutoff_date)
    written = {path.name: json.loads(path.read_bytes()) for path in sorted(folder.iterdir())}
    for document in written.values():
        document.get("source", {}).pop("sha256", None)
    return written


# With so few banks every group is published inside "Otros". A shock on one of them shows in which group each bank is.
A_RUN_AND_A_LOSS = Scenario(
    name="a run, and a loss of the public banks",
    growing=WITHDRAWAL.growing,
    fixed=(PrivateCreditLoss(target=OneGroup(institution_group="Públicos"), fraction=0.1),),
    exercise_central_bank_puts=True,
)


def bcra_curve(connector, cutoff_date, *, sizes=(0.2, 0.9)):
    """A curve of two sizes, two frontiers and its table: all that `runners` and `summaries` give."""
    curve = run_curve(
        connector,
        A_RUN_AND_A_LOSS,
        last_month_closed(cutoff_date),
        cutoff_date,
        sizes=sizes,
        price_impacts=TWO_IMPACTS,
        settings=SETTINGS,
    )
    frontiers = [
        frontier(curve, cutoff_date, measure=measure, at_least=at_least, line="sparse", group=None)
        for measure, at_least in [(Measure.TOTAL_LOSS, 0.3), (Measure.SHORT_OF_CASH, 1)]
    ]
    # The fingerprint of the balance sheets includes the one of the source.
    summaries = [
        summary.model_dump(exclude={"snapshot": {"sha256"}})
        for point in curve.points
        for summary in (point.sparse, point.dense, point.no_network)
    ]
    asked = (curve.period_date, curve.scenario, curve.settings, curve.sizes, curve.price_impacts, curve.flags)
    return asked, summaries, frontiers, curve_table(curve, cutoff_date)


CASES_WITH_FILES = {
    "finnet_analytics.runners.curve.run_curve": bcra_curve,
    "finnet_analytics.summaries.frontier.frontier": bcra_curve,
    "finnet_analytics.summaries.table.curve_table": bcra_curve,
    "finnet_analytics.connectors.bcra.connector.BcraConnector.load_month": bcra_months,
    "finnet_analytics.connectors.bcra.connector.BcraConnector.load_snapshot": bcra_snapshots,
    "finnet_analytics.connectors.bcra.connector.BcraConnector.save_month": bcra_saved,
}


def draws_that_differ(function, enough=5) -> int:
    """In how many draws the future changes the output. It stops when they are enough."""
    differ = 0
    for seed in DRAWS:
        panel, cutoff = draw(seed)
        try:
            assert_ignores_the_future(function, panel, alter_the_future(panel, cutoff, seed), cutoff, seed)
        except AssertionError:
            differ += 1
            if differ == enough:
                break
    return differ


# AC-009: the check sees what it has to see


def average_of_everything(panel, cutoff_date):
    return filter_up_to_cutoff(panel.with_columns(pl.col("amount") - pl.col("amount").mean()), cutoff_date)


def group_of_the_last_row(panel, cutoff_date):
    last = panel.sort("period_date", maintain_order=True).group_by("institution_id", maintain_order=True).last()
    groups = dict(last.select("institution_id", "institution_group").iter_rows())
    return filter_up_to_cutoff(
        panel.with_columns(pl.col("institution_id").replace_strict(groups).alias("institution_group")), cutoff_date
    )


def one_month_too_many(panel, cutoff_date):
    year, month = divmod(cutoff_date.year * 12 + cutoff_date.month, 12)
    return filter_up_to_cutoff(
        panel.filter(pl.col("period_date") == pl.col("period_date").dt.month_end()),
        date(year, month + 1, monthrange(year, month + 1)[1]),
    )["amount"].sum()


def empty_cell_filled_with_the_next(panel, cutoff_date):
    ordered = panel.sort("period_date", maintain_order=True)
    filled = pl.col("amount").fill_null(strategy="backward").over("institution_id")
    return filter_up_to_cutoff(ordered.with_columns(filled), cutoff_date)


def a_look_at_the_next_28_days(panel, cutoff_date):
    year, month = divmod(cutoff_date.year * 12 + cutoff_date.month, 12)
    ends = panel.filter(pl.col("period_date") == pl.col("period_date").dt.month_end())
    return filter_up_to_cutoff(ends, date(year, month + 1, 28))["amount"].sum()


def is_this_the_last_month(panel, cutoff_date):
    return panel["period_date"].max() <= cutoff_date


def an_empty_cell_in_each_column(column, panel, cutoff_date):
    return panel[column].null_count() > filter_up_to_cutoff(panel, cutoff_date)[column].null_count()


def in_the_middle_of_a_table(panel, cutoff_date):
    # The text of a long table shows its ends and not this.
    later = panel.filter(pl.col("period_date") > cutoff_date)["amount"].fill_nan(1).fill_null(1).sum()
    return pl.DataFrame({"x": [0.0] * 20 + [later] + [0.0] * 20})


@dataclasses.dataclass
class Result:
    table: pl.DataFrame


LEAKS = [
    average_of_everything,
    group_of_the_last_row,
    one_month_too_many,
    empty_cell_filled_with_the_next,
    a_look_at_the_next_28_days,
    is_this_the_last_month,
    functools.partial(an_empty_cell_in_each_column, "institution_id"),
    functools.partial(an_empty_cell_in_each_column, "institution_group"),
    in_the_middle_of_a_table,
    lambda panel, cutoff_date: {"a": in_the_middle_of_a_table(panel, cutoff_date)},
    lambda panel, cutoff_date: (1, [in_the_middle_of_a_table(panel, cutoff_date)]),
    lambda panel, cutoff_date: Result(in_the_middle_of_a_table(panel, cutoff_date)),
    lambda panel, cutoff_date: in_the_middle_of_a_table(panel, cutoff_date)["x"],
    lambda panel, cutoff_date: in_the_middle_of_a_table(panel, cutoff_date).lazy(),
]


@pytest.mark.parametrize("leak", LEAKS)
def test_ac_009_a_leak_is_caught(leak):
    assert draws_that_differ(leak) == 5


def test_ac_009_the_past_does_change_the_output():
    # The other half: an output that never changes would pass as well.
    panel, cutoff = draw(0)
    other = panel.with_columns(pl.col("amount") + 1)
    with pytest.raises(AssertionError, match="seed 0"):
        assert_ignores_the_future(filter_up_to_cutoff, panel, other, cutoff, 0)


def test_ac_009_what_cannot_be_compared_is_said():
    panel, cutoff = draw(0)
    with pytest.raises(TypeError, match="does not know how to compare generator"):
        assert_ignores_the_future(lambda panel, _: (row for row in panel.rows()), panel, panel, cutoff, 0)
    same = {"a": {1, 2}, "b": frozenset("xy"), "c": (None, True, b"z", cutoff, float("nan"))}
    assert_ignores_the_future(lambda *_: same, panel, panel, cutoff, 0)


def test_ac_009_the_last_bit_counts():
    zero, minus_zero = pl.DataFrame({"x": [0.0]}), pl.DataFrame({"x": [-0.0]})
    with pytest.raises(AssertionError):
        assert_ignores_the_future(lambda panel, _: panel, zero, minus_zero, date(2019, 1, 31), 0)


def test_ac_009_a_draw_without_later_rows_is_not_a_draw():
    panel, _ = draw(0)
    with pytest.raises(ValueError, match="would prove nothing"):
        alter_the_future(panel, date(2030, 1, 31), 0)


@pytest.mark.parametrize("seed", [0, 1, 2])
def test_ac_008_only_the_future_is_altered(seed):
    panel, cutoff = draw(seed)
    altered = alter_the_future(panel, cutoff, seed)
    earlier = pl.col("period_date") <= cutoff
    assert repr(altered.filter(earlier).rows()) == repr(panel.filter(earlier).rows())
    assert repr(altered.filter(~earlier).rows()) != repr(panel.filter(~earlier).rows())


def test_ac_008_sometimes_there_is_no_future():
    panel, cutoff = draw(0)
    without = [seed for seed in DRAWS if alter_the_future(panel, cutoff, seed)["period_date"].max() <= cutoff]
    assert 30 <= len(without) <= 90


# AC-008


@pytest.mark.parametrize("function", CASES.values(), ids=CASES)
def test_ac_008_the_future_does_not_change_the_output(function):
    for seed in DRAWS:
        panel, cutoff = draw(seed)
        function(panel, cutoff)  # it gives something: two equal errors would prove nothing
        assert_ignores_the_future(function, panel, alter_the_future(panel, cutoff, seed), cutoff, seed)


# AC-010


def broken_rules(modules, cases) -> list[str]:
    """What is wrong in the package: signatures without a cutoff, functions without a case, cases without a function."""
    wrong, need_a_case = [], set()
    for module in modules:
        for name, function, has_code in functions_of(module):
            reading = read(function, of_a_source=is_of_a_source(name, module))
            if reading.problem:
                wrong.append(f"{name}: {reading.problem}")
            if reading.needs_a_case and has_code:
                need_a_case.add(name)
    wrong += [f"{name}: without a case in CASES" for name in sorted(need_a_case - set(cases))]
    return wrong + [f"{name}: in CASES, and not in the package" for name in sorted(set(cases) - need_a_case)]


def test_ac_010_every_public_function_follows_the_rule():
    modules = list(modules_of(finnet_analytics))
    assert {"finnet_analytics.cutoff.guard", "finnet_analytics.connectors.base"} <= {m.__name__ for m in modules}
    assert broken_rules(modules, [*CASES, *CASES_WITH_FILES]) == []


Snapshots = Mapping[date, InstitutionMarginSnapshot]
type Table = pl.DataFrame
type Nested = dict[str, Table]
Named = NewType("Named", pl.DataFrame)
Bound = TypeVar("Bound", bound=pl.DataFrame)
OneOf = TypeVar("OneOf", pl.DataFrame, str)
Whatever = TypeVar("Whatever")


@dataclasses.dataclass
class Holder:
    name: str
    inside: "Result | None"
    again: "Holder | None" = None


class Model(BaseModel):
    banks: tuple[InstitutionBalance, ...]


def right(balances: Snapshots, cutoff_date: date) -> pl.DataFrame: ...
def not_about_panels(name: str, times: int) -> str: ...
def without_types(panel, cutoff_date): ...
def without_return(panel: pl.DataFrame, cutoff_date: date): ...
def with_any(panel: Any, cutoff_date: date) -> None: ...
def with_a_bare_list(panels: list, cutoff_date: date) -> None: ...
def with_objects(panels: list[object], cutoff_date: date) -> None: ...
def table_alone(panel: pl.DataFrame) -> float: ...
def lazy_alone(panel: pl.LazyFrame) -> float: ...
def series_alone(amounts: pl.Series | None) -> float: ...
def balances_alone(balances: Snapshots) -> float: ...
def returns_a_panel(name: str) -> dict[str, list[InstitutionMarginSnapshot]]: ...
def asks_for_a_month(period_date: date) -> float: ...
def with_a_default(panel: pl.DataFrame, cutoff_date: date = date(2020, 1, 31)) -> float: ...
def may_be_nothing(panel: pl.DataFrame, cutoff_date: date | None) -> float: ...
def another_name(panel: Table) -> float: ...
def another_name_inside(panels: Nested) -> float: ...
def a_new_type(panel: Named) -> float: ...
def a_bound_variable(panel: Bound) -> float: ...
def one_of_two(panel: OneOf) -> float: ...
def any_variable(panel: Whatever, cutoff_date: date) -> Whatever: ...
def banks_alone(banks: Sequence[InstitutionBalance]) -> float: ...
def a_class_with_a_table(holder: Holder) -> float: ...
def a_model_with_banks(name: str) -> Model: ...
def a_function_that_takes_one(function: Callable[[pl.DataFrame], float]) -> float: ...
def a_bare_sequence(banks: Sequence, cutoff_date: date) -> float: ...
def a_bare_mapping(banks: Mapping, cutoff_date: date) -> float: ...
def a_bare_iterable(banks: Iterable, cutoff_date: date) -> float: ...
def a_month_by_another_name(as_of: date) -> float: ...
def months(when: list[date] | None) -> float: ...
def unknown_name(panel: "Nowhere", cutoff_date: date) -> float: ...  # noqa: F821


@pytest.mark.parametrize(
    ("function", "problem"),
    [
        (right, None),
        (not_about_panels, None),
        (without_types, "without a type: panel, cutoff_date, return"),
        (without_return, "without a type: return"),
        (with_any, "says nothing: panel"),
        (with_a_bare_list, "says nothing: panels"),
        (with_objects, "says nothing: panels"),
        (table_alone, "without cutoff_date"),
        (lazy_alone, "without cutoff_date"),
        (series_alone, "without cutoff_date"),
        (balances_alone, "without cutoff_date"),
        (returns_a_panel, "without cutoff_date"),
        (asks_for_a_month, "without cutoff_date"),
        (with_a_default, "with a default"),
        (may_be_nothing, "not a date"),
        (another_name, "without cutoff_date"),
        (another_name_inside, "without cutoff_date"),
        (a_new_type, "without cutoff_date"),
        (a_bound_variable, "without cutoff_date"),
        (one_of_two, "without cutoff_date"),
        (any_variable, "says nothing: panel, return"),
        (banks_alone, "without cutoff_date"),
        (a_class_with_a_table, "without cutoff_date"),
        (a_model_with_banks, "without cutoff_date"),
        (a_function_that_takes_one, "without cutoff_date"),
        (a_bare_sequence, "says nothing: banks"),
        (a_bare_mapping, "says nothing: banks"),
        (a_bare_iterable, "says nothing: banks"),
        (a_month_by_another_name, "without cutoff_date"),
        (months, "without cutoff_date"),
        (unknown_name, "cannot be read"),
    ],
)
def test_ac_010_a_function_that_does_not_is_found(function, problem):
    found = read(function).problem
    assert found is None if problem is None else problem in found


def a_module(**things) -> types.ModuleType:
    """A module as if somebody had written these things in it."""
    module = types.ModuleType("made_up")
    for name, thing in things.items():
        if not isinstance(thing, functools.partial):
            thing.__module__ = "made_up"
        setattr(module, name, thing)
    return module


def test_ac_010_wherever_it_is_written():
    class Source:
        def load(self, period_date: date, cutoff_date: date) -> InstitutionMarginSnapshot: ...
        @property
        def everything(self) -> pl.DataFrame: ...
        @staticmethod
        def together(panel: pl.DataFrame) -> float: ...
        def _private(self, panel): ...

    class _Base:
        def inherited(self, panel: pl.DataFrame) -> float: ...

    class Child(_Base):
        class Inner:
            def nested(self, panel: pl.DataFrame) -> float: ...

        @functools.cached_property
        def kept(self) -> pl.DataFrame: ...
        def __getitem__(self, period_date: date) -> float: ...
        def __init__(self, panel: pl.DataFrame) -> None: ...

    def decorator(function):
        def inner(*args):
            return function(*args)

        return inner

    class Callable_:  # noqa: N801
        def __call__(self, panel: pl.DataFrame) -> float: ...

    class Interface(Protocol):
        def load(self, cutoff_date: date) -> pl.DataFrame: ...

    class Frozen(BaseModel, frozen=True):
        # It has a `__hash__` that pydantic wrote.
        name: str

    @functools.lru_cache
    def remembered(panel: pl.DataFrame) -> float: ...

    module = a_module(
        Source=Source,
        Callable=Callable_,
        Interface=Interface,
        _Base=_Base,
        Child=Child,
        remembered=remembered,
        decorated=decorator(table_alone),
        Holder=Holder,
        Frozen=Frozen,
        fixed=functools.partial(table_alone),
        _hidden=without_types,
    )
    # Without the explanation that Python gives, which is another in each version.
    rules = broken_rules([module], {"made_up.gone": None})
    found = [re.sub("(cannot be read): .*", r"\1", rule) for rule in rules]
    assert found == [
        "made_up.Source.everything: without cutoff_date",
        "made_up.Source.together: without cutoff_date",
        "made_up.Callable.__call__: without cutoff_date",
        "made_up.Child.Inner.nested: without cutoff_date",
        "made_up.Child.kept: without cutoff_date",
        "made_up.Child.__getitem__: without cutoff_date",
        "made_up.Child.__init__: without cutoff_date",
        "made_up.Child.inherited: without cutoff_date",
        "made_up.remembered: without cutoff_date",
        "made_up.decorated: without a type: args, return",
        "made_up.fixed: its signature cannot be read",
        "made_up.Callable.__call__: without a case in CASES",
        "made_up.Child.Inner.nested: without a case in CASES",
        "made_up.Child.__getitem__: without a case in CASES",
        "made_up.Child.__init__: without a case in CASES",
        "made_up.Child.inherited: without a case in CASES",
        "made_up.Child.kept: without a case in CASES",
        "made_up.Source.everything: without a case in CASES",
        "made_up.Source.load: without a case in CASES",
        "made_up.Source.together: without a case in CASES",
        "made_up.remembered: without a case in CASES",
        "made_up.gone: in CASES, and not in the package",
    ]


def test_ac_010_a_connector_has_a_whole_source_inside():
    class Source:
        def __init__(self, folder: str) -> None: ...
        def load_snapshot(self, period_date: date, cutoff_date: date) -> InstitutionMarginSnapshot: ...
        def last_month(self) -> str: ...
        def total(self, bank: str) -> float: ...
        def by_date(self, cutoff_date: date) -> float: ...

    def who_closed(name: str) -> tuple[AbsentInstitution, ...]: ...

    assert broken_rules([a_module(Source=Source, who_closed=who_closed)], {"made_up.Source.load_snapshot": None}) == [
        "made_up.Source.last_month: without cutoff_date",
        "made_up.Source.total: without cutoff_date",
        "made_up.who_closed: without cutoff_date",
        "made_up.Source.by_date: without a case in CASES",
        "made_up.Source.last_month: without a case in CASES",
        "made_up.Source.total: without a case in CASES",
        "made_up.who_closed: without a case in CASES",
    ]


# A connector: the case alters its source, before there is any panel


class MadeUpConnector:
    def __init__(self, source, *, honest=True):
        self.source, self.honest = source, honest

    def load_snapshot(self, period_date, cutoff_date):
        finnet_analytics.require_period(period_date, cutoff_date)
        known = filter_up_to_cutoff(self.source, cutoff_date) if self.honest else self.source
        ordered = known.sort("period_date", maintain_order=True)
        groups = dict(ordered.select("institution_id", "institution_group").iter_rows())
        month = known.filter(pl.col("period_date") == period_date)
        return [(bank, groups[bank], amount) for _, bank, _, amount in month.iter_rows()]


def first_month(source, cutoff_date, *, honest):
    return MadeUpConnector(source, honest=honest).load_snapshot(date(2018, 1, 31), cutoff_date)


def test_ac_009_a_connector_that_looks_ahead_is_caught():
    assert draws_that_differ(functools.partial(first_month, honest=True)) == 0
    assert draws_that_differ(functools.partial(first_month, honest=False)) == 5


# Plan 008: the connector of the BCRA, with its three sources altered


def two_connectors(folder, seed, kind=BcraConnector):
    """The same connector over the files of a draw and over the ones with another future, and the cutoff."""
    source, cutoff, _ = draw_source(seed)
    pair = []
    for name, version in [("as_it_was", source), ("altered", alter_the_future_of(source, cutoff, seed))]:
        data, tables = write_files(folder / f"{seed}_{name}", *version)
        pair.append(kind(data, repo_collateral=False, tables=tables))
        shutil.rmtree(folder / f"{seed}_{name}")
    return *pair, cutoff


# In four parts, so that a failure is found sooner and says where.
@pytest.mark.parametrize("part", range(4))
def test_ac_022_ac_024_the_future_does_not_change_a_month_nor_its_curve(tmp_path, part):
    outcomes = Counter()
    absent = 0
    saved = functools.partial(bcra_saved, folder=tmp_path / "saved")
    seeds = DRAWS[part::4]
    # Writing the files is what takes long, and it is done for several draws at once.
    with ThreadPoolExecutor(4) as pool:
        opened = list(pool.map(functools.partial(two_connectors, tmp_path), seeds))
    for seed, (connector, altered, cutoff) in zip(seeds, opened, strict=True):
        # An error is compared too, with all that it says.
        for function in (bcra_months, bcra_months_before, bcra_snapshots, saved, bcra_curve):
            assert_ignores_the_future(function, connector, altered, cutoff, seed)
        try:
            absent += len(connector.load_month(last_month_closed(cutoff), cutoff).report.absent)
            bcra_curve(connector, cutoff)  # it gives something: two equal errors would prove nothing
            outcomes["comes out"] += 1
        except MonthRejectedError as error:
            outcomes.update({reason.partition(" ")[0].rstrip(":") for reason in error.reasons})
        except NoDataError:
            outcomes["nothing"] += 1
    # Every way of ending was compared, and more than half of the months came out, with somebody absent in many.
    assert set(outcomes) == set(KINDS)
    assert min(outcomes.values()) >= 2
    assert outcomes["comes out"] >= 35
    assert absent >= 20


def test_ac_022_the_draws_prove_something():
    closes_later = nothing_later = other_groups = reports_again = 0
    for seed in DRAWS:
        source, cutoff, _ = draw_source(seed)
        altered = alter_the_future_of(source, cutoff, seed)
        closes_later += any(date.fromisoformat(day) > cutoff for _, day in source.exits)
        nothing_later += not any(after_the(cutoff, month) for _, month, _, _ in altered.balances)
        other_groups += source.editions != altered.editions
        reports_again += any(bank == "00004" and after_the(cutoff, month) for bank, month, _, _ in altered.balances)
        # The past is the same, in the same order.
        assert past_of(source, cutoff) == past_of(altered, cutoff)
        assert altered != source
    assert closes_later >= 120
    assert 30 <= nothing_later <= 90
    assert other_groups >= 200
    assert reports_again >= 200


def after_the(cutoff, month):
    return month > f"{last_month_closed(cutoff):%Y%m}"


def past_of(source, cutoff):
    return (
        [row for row in source.balances if not after_the(cutoff, row[1])],
        {month: banks for month, banks in source.editions.items() if not after_the(cutoff, month)},
        [(bank, day) for bank, day in source.exits if date.fromisoformat(day) <= cutoff],
    )


class GroupOfTheNextEdition(BcraConnector):
    """For the banks that open between two Decembers, which was the easy thing to do."""

    def load_month(self, period_date, cutoff_date):
        month = super().load_month(period_date, cutoff_date)
        later = self._editions.filter(pl.col("period_date") > period_date).sort("period_date")
        first = later.head(0) if later.is_empty() else later.filter(pl.col("period_date") == later["period_date"][0])
        return noted(month, first.sort("institution_id")["description"].to_list())


class LastGroupOfEachBank(BcraConnector):
    def load_month(self, period_date, cutoff_date):
        month = super().load_month(period_date, cutoff_date)
        last = self._editions.sort("period_date", "institution_id").group_by("institution_id", maintain_order=True)
        return noted(month, last.last()["description"].to_list())


class SaysThatItWillClose(BcraConnector):
    def load_month(self, period_date, cutoff_date):
        month = super().load_month(period_date, cutoff_date)
        closes = set(self._exits["institution_id"])
        return noted(month, [str(bank.institution_id in closes) for bank in month.report.absent])


class SaysThatItReportsAgain(BcraConnector):
    def load_month(self, period_date, cutoff_date):
        month = super().load_month(period_date, cutoff_date)
        later = set(self._totals.filter(pl.col("period_date") > cutoff_date)["institution_id"])
        return noted(month, [str(bank.institution_id in later) for bank in month.report.absent])


class SaysInTheErrorThatItWillClose(BcraConnector):
    def load_month(self, period_date, cutoff_date):
        try:
            return super().load_month(period_date, cutoff_date)
        except MonthRejectedError as error:
            closes = sorted(self._exits["institution_id"])
            raise MonthRejectedError(error.month, (*error.reasons, f"and these will close: {closes}")) from None


class SaysInTheErrorUntilWhenThereIs(BcraConnector):
    def load_month(self, period_date, cutoff_date):
        try:
            return super().load_month(period_date, cutoff_date)
        except NoDataError:
            raise NoDataError(f"there is until {max(self._months)}") from None


def noted(month: BcraMonth, notes: list[str]) -> BcraMonth:
    """The same month, with something else in its report."""
    return dataclasses.replace(month, report=month.report.model_copy(update={"adjustments": tuple(notes)}))


@pytest.mark.parametrize(
    ("leak", "kind"),
    [
        (GroupOfTheNextEdition, "comes out"),
        (LastGroupOfEachBank, "comes out"),
        (SaysThatItWillClose, "comes out"),
        (SaysThatItReportsAgain, "comes out"),
        (SaysInTheErrorThatItWillClose, "ABSENT_INSTITUTIONS"),
        (SaysInTheErrorUntilWhenThereIs, "nothing"),
    ],
)
def test_ac_023_a_leak_of_a_connector_is_caught(tmp_path, leak, kind):
    def differs(seed):
        connector, altered, cutoff = two_connectors(tmp_path, seed, leak)
        try:
            assert_ignores_the_future(bcra_months, connector, altered, cutoff, seed)
        except AssertionError:
            return True
        return False

    # It is seen only in the months that end as they have to. Five draws are enough, and it stops there.
    seeds = (seed for seed in DRAWS if draw_source(seed)[2] == kind)
    assert len(list(itertools.islice(filter(differs, seeds), 5))) == 5


# Plan 009: a curve, over the same sources


def of_the_next_month(connector, cutoff_date):
    """It asks for the month after, with the cutoff that it needs."""
    after = last_month_closed(last_month_closed(cutoff_date) + timedelta(days=32))
    return bcra_curve(connector, after)


def with_the_last_groups(connector, cutoff_date):
    """It puts each bank in the last group that the source has for it."""
    last = connector._editions.sort("period_date").group_by("institution_id", maintain_order=True).last()
    groups = {bank: WORDS.get(words.lower(), "?") for bank, words in last.select("institution_id", "description").rows()}

    class Regrouped:
        def load_snapshot(self, period_date, cutoff_date):
            snapshot = connector.load_snapshot(period_date, cutoff_date)
            banks = tuple(
                InstitutionBalance(**dict(bank) | {"institution_group": groups[bank.institution_id]})
                for bank in snapshot.institutions
            )
            return InstitutionMarginSnapshot(**dict(snapshot) | {"institutions": banks})

    return bcra_curve(Regrouped(), cutoff_date)


def with_as_many_sizes_as_months(connector, cutoff_date):
    """Its grid is as fine as the source is long."""
    return bcra_curve(connector, cutoff_date, sizes=(1 / len(connector._months), 0.9))


@pytest.mark.parametrize("leak", [of_the_next_month, with_the_last_groups, with_as_many_sizes_as_months])
def test_ac_025_a_leak_of_a_runner_is_caught(tmp_path, leak):
    def differs(seed):
        connector, altered, cutoff = two_connectors(tmp_path, seed)
        try:
            assert_ignores_the_future(leak, connector, altered, cutoff, seed)
        except AssertionError:
            return True
        return False

    seeds = (seed for seed in DRAWS if draw_source(seed)[2] == "comes out")
    assert len(list(itertools.islice(filter(differs, seeds), 5))) == 5


def test_ac_026_what_gives_a_curve_or_a_frontier_needs_a_cutoff():
    def a_curve(name: str) -> Curve: ...
    def frontiers(name: str) -> tuple[Frontier, ...]: ...
    def a_summary(name: str) -> EnsembleContagionSummary: ...
    def of_a_group(group: GroupSummary) -> float: ...

    module = a_module(a_curve=a_curve, frontiers=frontiers, a_summary=a_summary, of_a_group=of_a_group)
    assert [rule for rule in broken_rules([module], []) if "without cutoff_date" in rule] == [
        f"made_up.{name}: without cutoff_date" for name in ("a_curve", "frontiers", "a_summary", "of_a_group")
    ]


def test_ac_026_the_runners_and_the_summaries_have_their_cases():
    # `test_ac_010_every_public_function_follows_the_rule` reads the package. This says what it has to have found.
    names = {name for cases in (CASES, CASES_WITH_FILES) for name in cases}
    assert {name.rpartition(".")[2] for name in names if ".runners." in name or ".summaries." in name} == {
        "run", "run_curve", "frontier", "curve_table",
    }  # fmt: skip
