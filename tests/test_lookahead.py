"""Principle I: nothing after the cutoff changes what comes out, in any function of the package."""

import dataclasses
import functools
import re
import types
from calendar import monthrange
from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import date, timedelta
from typing import Any, NewType, Protocol, TypeVar

import polars as pl
import pytest
from lookahead import alter_the_future, assert_ignores_the_future, draw, functions_of, modules_of, read
from pydantic import BaseModel

import finnet_analytics
from finnet_analytics import filter_up_to_cutoff, require_period, window_up_to_cutoff
from finnet_analytics.connectors import SyntheticConnector
from finnet_analytics.contracts import InstitutionBalance, InstitutionMarginSnapshot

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


# Every function that takes or returns a panel or balance sheets, or asks for a month.
# A plan that adds one adds its case.
CASES = {
    "finnet_analytics.connectors.synthetic.SyntheticConnector.load_snapshot": a_made_up_month,
    "finnet_analytics.cutoff.guard.filter_up_to_cutoff": filter_up_to_cutoff,
    "finnet_analytics.cutoff.guard.require_period": the_first_month_can_be_asked_for,
    "finnet_analytics.cutoff.guard.window_up_to_cutoff": functools.partial(window_up_to_cutoff, months=2),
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
