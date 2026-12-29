"""The check that nothing looks ahead. Every plan that adds a function over a panel uses it.

`assert_ignores_the_future` alters at random what is after the cutoff and asks for the same output, to the last bit.
`problem_with` and `functions_of` read the package, so that no function is left out of that check.
"""

import dataclasses
import functools
import importlib
import inspect
import math
import pkgutil
import random
import types
import typing
from calendar import monthrange
from collections.abc import Callable, Iterator
from datetime import date, timedelta
from typing import Any

import polars as pl

from finnet_analytics.contracts import InstitutionBalance, InstitutionMarginSnapshot, SnapshotSource

# The made-up panel

SCHEMA = {
    "period_date": pl.Date,
    "institution_id": pl.String,
    "institution_group": pl.String,
    "amount": pl.Float64,
}
MONTHS = [date(y, m, monthrange(y, m)[1]) for y in (2018, 2019) for m in range(1, 13)]


def draw(seed: int) -> tuple[pl.DataFrame, date]:
    """A panel of 24 months and five institutions, in any order, and a cutoff that leaves months after it."""
    rng = random.Random(seed)
    rows = [
        (month, f"B{bank}", "public" if bank % 2 else "private", rng.lognormvariate(3, 2))
        for month in MONTHS
        for bank in range(5)
    ]
    # An empty cell from time to time, for whoever fills them.
    rows = [(*row[:3], None if rng.random() < 0.1 else row[3]) for row in rows]
    rng.shuffle(rows)
    cutoff = rng.choice(MONTHS[2:-1]) + timedelta(days=rng.choice([0, 0, 10]))
    return pl.DataFrame(rows, schema=SCHEMA, orient="row"), cutoff


def alter_the_future(panel: pl.DataFrame, cutoff_date: date, seed: int) -> pl.DataFrame:
    """The same rows up to the cutoff, in the same order, and any other thing after it."""
    rng = random.Random(f"future {seed}")
    past = [row for row in panel.rows() if row[0] <= cutoff_date]
    future = [row for row in panel.rows() if row[0] > cutoff_date]
    if not future:
        raise ValueError(f"nothing after {cutoff_date}: this draw would prove nothing")

    share_that_stays = rng.choice([0.0, 0.5, 1.0])
    altered = []
    for month, bank, group, amount in future:
        if rng.random() < share_that_stays:
            anything = rng.choice([math.nan, math.inf, -math.inf, 0.0, -1e300, 1e300, None, rng.gauss(0, 1e6)])
            new_group = rng.choice(["public", "private", "another", None])
            altered.append((month, bank, new_group, anything if rng.random() < 0.8 else amount))
    # New rows, on any day, also of an institution that was not there. One of them the day after the cutoff.
    for days in [1, *(rng.randint(1, 900) for _ in range(rng.randint(0, 8)))]:
        bank = rng.choice(["B0", "B3", "NEW"])
        altered.append((cutoff_date + timedelta(days=days), bank, "another", rng.lognormvariate(9, 3)))
    rng.shuffle(altered)

    # They go in between the earlier ones, which keep their order.
    for row in altered:
        past.insert(rng.randint(0, len(past)), row)
    return pl.DataFrame(past, schema=panel.schema, orient="row")


def _exactly(value: object) -> object:
    """Something that is equal only if every bit is: `-0.0` is not `0.0`, and `NaN` is itself."""
    if isinstance(value, pl.LazyFrame):
        value = value.collect()
    if isinstance(value, pl.Series):
        value = value.to_frame()
    if isinstance(value, pl.DataFrame):
        return dict(value.schema), repr(value.rows())
    return repr(value)


def _outcome(function: Callable[..., object], panel: object, cutoff_date: date) -> object:
    try:
        return _exactly(function(panel, cutoff_date))
    except ValueError as error:
        # An error is an output too: the future cannot cause one, nor change what it says.
        return type(error), str(error)


def assert_ignores_the_future(
    function: Callable[[Any, date], object], panel: Any, altered: Any, cutoff_date: date, seed: int
) -> None:
    """`function` gives the same with `panel` and with `altered`, which only differ after the cutoff.

    For a connector, `panel` and `altered` are its two sources, and `function` builds it and reads from it.
    """
    before = _outcome(function, panel, cutoff_date)
    after = _outcome(function, altered, cutoff_date)
    assert before == after, f"it looks after the cutoff {cutoff_date}: seed {seed}"


# The functions of the package

PANELS = (pl.DataFrame, pl.LazyFrame, pl.Series, InstitutionMarginSnapshot)
CONTRACT = (InstitutionMarginSnapshot, InstitutionBalance, SnapshotSource)


def _parts(hint: object) -> Iterator[object]:
    """A type and everything inside it: `dict[date, X] | None` has six parts."""
    yield hint
    for argument in typing.get_args(hint):
        for part in argument if isinstance(argument, list | tuple) else [argument]:
            yield from _parts(part)


def _is_panel(hint: object) -> bool:
    return any(isinstance(part, type) and issubclass(part, PANELS) for part in _parts(hint))


def _says_nothing(hint: object) -> bool:
    bare = (list, dict, tuple, set, frozenset)
    return any(part in (Any, object, *bare) for part in _parts(hint) if not isinstance(part, str | int))


@dataclasses.dataclass(frozen=True)
class Reading:
    """What a signature says."""

    problem: str | None
    needs_a_case: bool


def read(function: Callable[..., object]) -> Reading:
    """Whether a function touches a panel, and what is missing in its signature."""
    try:
        parameters = [name for name in inspect.signature(function).parameters if name not in ("self", "cls")]
        hints = typing.get_type_hints(function)
    except (TypeError, NameError, ValueError) as error:
        return Reading(f"its signature cannot be read: {error}", False)
    if untyped := [name for name in [*parameters, "return"] if name not in hints]:
        return Reading(f"without a type: {', '.join(untyped)}", False)
    if vague := [name for name, hint in hints.items() if _says_nothing(hint)]:
        return Reading(f"with a type that says nothing: {', '.join(vague)}", False)

    needs_a_case = any(_is_panel(hint) for hint in hints.values())
    if not needs_a_case and "period_date" not in parameters:
        return Reading(None, False)
    if "cutoff_date" not in parameters:
        return Reading("without cutoff_date", needs_a_case)
    if inspect.signature(function).parameters["cutoff_date"].default is not inspect.Parameter.empty:
        return Reading("with a default for cutoff_date", needs_a_case)
    if hints["cutoff_date"] is not date:
        return Reading("with a cutoff_date that is not a date", needs_a_case)
    return Reading(None, needs_a_case)


def modules_of(package: types.ModuleType) -> Iterator[types.ModuleType]:
    yield package
    for found in pkgutil.walk_packages(package.__path__, f"{package.__name__}."):
        yield importlib.import_module(found.name)


def functions_of(module: types.ModuleType) -> Iterator[tuple[str, Callable[..., object], bool]]:
    """The public functions and methods written in a module, and whether each one has code to run.

    What an interface declares has none. The three types of the contract are left out.
    """
    for name, thing in vars(module).items():
        if name.startswith("_"):
            continue
        if isinstance(thing, functools.partial):
            yield f"{module.__name__}.{name}", thing, True
        elif not callable(thing) or getattr(thing, "__module__", None) != module.__name__ or thing in CONTRACT:
            continue
        elif not isinstance(thing, type):
            yield f"{module.__name__}.{name}", thing, True
        else:
            is_interface = bool(vars(thing).get("_is_protocol"))
            for member, value in vars(thing).items():
                # The `__init__` of a dataclass is not written by anybody, and does nothing.
                written = member == "__call__" or (member == "__init__" and not dataclasses.is_dataclass(thing))
                if member.startswith("_") and not (written and not is_interface):
                    continue
                value = value.fget if isinstance(value, property) else getattr(value, "__func__", value)
                if callable(value) and not isinstance(value, type):
                    yield f"{module.__name__}.{name}.{member}", value, not is_interface
