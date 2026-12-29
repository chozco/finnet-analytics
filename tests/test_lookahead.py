"""Principle I: nothing after the cutoff changes what comes out, in any function of the package."""

import functools
import re
import types
from calendar import monthrange
from collections.abc import Mapping
from datetime import date
from typing import Any, Protocol

import polars as pl
import pytest
from lookahead import alter_the_future, assert_ignores_the_future, draw, functions_of, modules_of, read

import finnet_analytics
from finnet_analytics import filter_up_to_cutoff, window_up_to_cutoff
from finnet_analytics.contracts import InstitutionMarginSnapshot

DRAWS = range(300)

# Every function that takes or returns a panel or balance sheets. A plan that adds one adds its case.
CASES = {
    "finnet_analytics.cutoff.guard.filter_up_to_cutoff": filter_up_to_cutoff,
    "finnet_analytics.cutoff.guard.window_up_to_cutoff": functools.partial(window_up_to_cutoff, months=2),
}


def draws_that_differ(function) -> int:
    differ = 0
    for seed in DRAWS:
        panel, cutoff = draw(seed)
        try:
            assert_ignores_the_future(function, panel, alter_the_future(panel, cutoff, seed), cutoff, seed)
        except AssertionError:
            differ += 1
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


LEAKS = [
    average_of_everything,
    group_of_the_last_row,
    one_month_too_many,
    empty_cell_filled_with_the_next,
    a_look_at_the_next_28_days,
]


@pytest.mark.parametrize("leak", LEAKS)
def test_ac_009_a_leak_is_caught(leak):
    assert draws_that_differ(leak) >= 5


def test_ac_009_the_past_does_change_the_output():
    # The other half: an output that never changes would pass as well.
    panel, cutoff = draw(0)
    other = panel.with_columns(pl.col("amount") + 1)
    with pytest.raises(AssertionError, match="seed 0"):
        assert_ignores_the_future(filter_up_to_cutoff, panel, other, cutoff, 0)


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
            reading = read(function)
            if reading.problem:
                wrong.append(f"{name}: {reading.problem}")
            if reading.needs_a_case and has_code:
                need_a_case.add(name)
    wrong += [f"{name}: without a case in CASES" for name in sorted(need_a_case - set(cases))]
    return wrong + [f"{name}: in CASES, and not in the package" for name in sorted(set(cases) - need_a_case)]


def test_ac_010_every_public_function_follows_the_rule():
    modules = list(modules_of(finnet_analytics))
    assert {"finnet_analytics.cutoff.guard", "finnet_analytics.connectors.base"} <= {m.__name__ for m in modules}
    assert broken_rules(modules, CASES) == []


Snapshots = Mapping[date, InstitutionMarginSnapshot]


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

    class Callable_:  # noqa: N801
        def __call__(self, panel: pl.DataFrame) -> float: ...

    class Interface(Protocol):
        def load(self, cutoff_date: date) -> pl.DataFrame: ...

    @functools.lru_cache
    def remembered(panel: pl.DataFrame) -> float: ...

    module = a_module(
        Source=Source,
        Callable=Callable_,
        Interface=Interface,
        remembered=remembered,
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
        "made_up.remembered: without cutoff_date",
        "made_up.fixed: its signature cannot be read",
        "made_up.Callable.__call__: without a case in CASES",
        "made_up.Source.everything: without a case in CASES",
        "made_up.Source.load: without a case in CASES",
        "made_up.Source.together: without a case in CASES",
        "made_up.remembered: without a case in CASES",
        "made_up.gone: in CASES, and not in the package",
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
    assert draws_that_differ(functools.partial(first_month, honest=False)) >= 5
