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
import sys
import types
import typing
from calendar import monthrange
from collections.abc import Callable, Iterable, Iterator, Mapping
from datetime import date, timedelta
from typing import Any

import polars as pl
from finnet_core import FinnetError
from pydantic import BaseModel

from finnet_analytics.connectors.bcra import AbsentInstitution, MonthReport
from finnet_analytics.contracts import (
    EnsembleContagionSummary,
    GroupSummary,
    InstitutionBalance,
    InstitutionMarginSnapshot,
    SnapshotSource,
    StressSpec,
)
from finnet_analytics.runners import Curve, CurvePoint
from finnet_analytics.summaries import Frontier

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

    # From time to time there is no later row at all: the cutoff is then the last month, and a function could notice.
    if rng.random() < 0.2:
        return pl.DataFrame(past, schema=panel.schema, orient="row")

    share_that_stays = rng.choice([0.0, 0.5, 1.0])
    altered = []
    for month, bank, group, amount in future:
        if rng.random() < share_that_stays:
            anything = rng.choice([math.nan, math.inf, -math.inf, 0.0, -1e300, 1e300, None, rng.gauss(0, 1e6)])
            new_group = rng.choice(["public", "private", "another", None])
            new_bank = rng.choice([bank, bank, bank, None])
            altered.append((month, new_bank, new_group, anything if rng.random() < 0.8 else amount))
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
    """Something that is equal only if every bit is: `-0.0` is not `0.0`, and `NaN` is itself.

    It goes inside whatever holds other things, because the text of a long table shows only its ends.
    """
    if isinstance(value, pl.LazyFrame):
        value = value.collect()
    if isinstance(value, pl.Series):
        value = value.to_frame()
    if isinstance(value, pl.DataFrame):
        return dict(value.schema), repr(value.rows())
    if value is None or isinstance(value, bool | int | float | str | bytes | date):
        return type(value), repr(value)
    if isinstance(value, Mapping):
        return type(value), [(_exactly(key), _exactly(inside)) for key, inside in value.items()]
    if isinstance(value, list | tuple):
        return type(value), [_exactly(inside) for inside in value]
    if isinstance(value, set | frozenset):
        return type(value), sorted(repr(_exactly(inside)) for inside in value)
    if fields := _fields(type(value)):
        return type(value), [(name, _exactly(getattr(value, name))) for name in fields]
    raise TypeError(f"_exactly does not know how to compare {type(value).__name__}: teach it")


def _fields(kind: type) -> list[str]:
    if dataclasses.is_dataclass(kind):
        return [field.name for field in dataclasses.fields(kind)]
    return list(kind.model_fields) if issubclass(kind, BaseModel) else []


def _outcome(function: Callable[..., object], panel: object, cutoff_date: date) -> object:
    try:
        return _exactly(function(panel, cutoff_date))
    except (ValueError, FinnetError) as error:
        # An error is an output too: the future cannot cause one, nor change what it says.
        return type(error), str(error), getattr(error, "__notes__", [])


def assert_ignores_the_future(
    function: Callable[[Any, date], object], panel: Any, altered: Any, cutoff_date: date, seed: int
) -> None:
    """`function` gives the same with `panel` and with `altered`, which only differ after the cutoff.

    For a connector, `panel` and `altered` are two of them, each one over its files, and `function` reads from it.
    """
    before = _outcome(function, panel, cutoff_date)
    after = _outcome(function, altered, cutoff_date)
    assert before == after, f"it looks after the cutoff {cutoff_date}: seed {seed}"


# The functions of the package

PANELS = (pl.DataFrame, pl.LazyFrame, pl.Series, InstitutionMarginSnapshot, InstitutionBalance)
# What a connector says of a month comes from a panel too.
PANELS += (AbsentInstitution, MonthReport)
# And so does what the engine and a curve answer.
PANELS += (EnsembleContagionSummary, GroupSummary, Curve, CurvePoint, Frontier)
# They only read and write a document: nothing is computed in them.
CONTRACT = (InstitutionMarginSnapshot, InstitutionBalance, SnapshotSource, StressSpec, EnsembleContagionSummary)


def _parts(hint: object, seen: tuple[object, ...] = ()) -> Iterator[object]:
    """A type and everything inside it: `dict[date, X] | None` has five parts.

    It goes through other names of a type, the limits of a type variable and the fields of a class that only has data.
    """
    if any(hint is before for before in seen):
        return
    seen = (*seen, hint)
    yield hint
    inside = list(typing.get_args(hint))
    if isinstance(hint, typing.TypeAliasType):
        inside.append(hint.__value__)
    elif isinstance(hint, typing.NewType):
        inside.append(hint.__supertype__)
    elif isinstance(hint, typing.TypeVar):
        inside += [hint.__bound__ or object] if not hint.__constraints__ else hint.__constraints__
    elif isinstance(hint, list | tuple):
        inside += hint
    elif isinstance(hint, type) and hint not in PANELS and _fields(hint):
        inside += typing.get_type_hints(hint).values()
    for part in inside:
        yield from _parts(part, seen)


def _is_panel(hint: object) -> bool:
    return any(isinstance(part, type) and issubclass(part, PANELS) for part in _parts(hint))


def _says_nothing(hint: object) -> bool:
    """`Any`, `object`, or a collection that does not say of what."""
    whole = [part for part in _parts(hint) if isinstance(part, type)]
    bare = [part for part in whole if part.__module__ in ("builtins", "collections", "collections.abc", "typing")]
    return any(part is Any for part in _parts(hint)) or any(
        part is object or (issubclass(part, Iterable) and part not in (str, bytes)) for part in bare
    )


@dataclasses.dataclass(frozen=True)
class Reading:
    """What a signature says."""

    problem: str | None
    needs_a_case: bool


def _has_date(hint: object) -> bool:
    return any(isinstance(part, type) and issubclass(part, date) for part in _parts(hint))


def read(function: Callable[..., object], *, of_a_source: bool = False) -> Reading:
    """Whether a function touches a panel, and what is missing in its signature.

    `of_a_source` is for the methods of a connector: they have a whole source in `self`, whatever they take and return.
    """
    try:
        if isinstance(function, functools.partial):
            raise TypeError("a partial function does not carry its own type hints")
        parameters = [name for name in inspect.signature(function).parameters if name not in ("self", "cls")]
        hints = typing.get_type_hints(function)
    except (TypeError, NameError, ValueError) as error:
        return Reading(f"its signature cannot be read: {error}", False)
    if untyped := [name for name in [*parameters, "return"] if name not in hints]:
        return Reading(f"without a type: {', '.join(untyped)}", False)
    if vague := [name for name, hint in hints.items() if _says_nothing(hint)]:
        return Reading(f"with a type that says nothing: {', '.join(vague)}", False)

    asks_for_a_date = any(_has_date(hint) for name, hint in hints.items() if name not in ("cutoff_date", "return"))
    needs_a_case = of_a_source or asks_for_a_date or any(_is_panel(hint) for hint in hints.values())
    if not needs_a_case:
        return Reading(None, False)
    if "cutoff_date" not in parameters:
        return Reading("without cutoff_date", needs_a_case)
    if inspect.signature(function).parameters["cutoff_date"].default is not inspect.Parameter.empty:
        return Reading("with a default for cutoff_date", needs_a_case)
    if hints["cutoff_date"] is not date:
        return Reading("with a cutoff_date that is not a date", needs_a_case)
    return Reading(None, needs_a_case)


def is_of_a_source(name: str, module: types.ModuleType) -> bool:
    """Whether `name`, as `functions_of` says it, is a method of a class with `load_snapshot`. To make one is not."""
    *path, member = name.removeprefix(f"{module.__name__}.").split(".")
    owner: object = module
    for part in path:
        owner = getattr(owner, part)
    return isinstance(owner, type) and hasattr(owner, "load_snapshot") and member != "__init__"


def modules_of(package: types.ModuleType) -> Iterator[types.ModuleType]:
    yield package
    for found in pkgutil.walk_packages(package.__path__, f"{package.__name__}."):
        yield importlib.import_module(found.name)


def functions_of(module: types.ModuleType) -> Iterator[tuple[str, Callable[..., object], bool]]:
    """The public functions and methods of a module, and whether each one has code to run.

    What an interface declares has none. The types of the three contracts are left out, and so is what the module only
    imports: it is read where it was written.
    """
    for name, thing in vars(module).items():
        if name.startswith("_") or thing in CONTRACT or _is_imported(thing, module):
            continue
        if isinstance(thing, type):
            yield from _methods_of(thing, f"{module.__name__}.{name}")
        elif callable(thing):
            yield f"{module.__name__}.{name}", thing, True


def _is_imported(thing: object, module: types.ModuleType) -> bool:
    """Whether another module has this very thing under its own name. What a decorator returns is nowhere else."""
    home = getattr(thing, "__module__", None)
    if isinstance(thing, types.ModuleType) or type(thing).__module__ == "typing":
        return True
    if home == module.__name__ or not isinstance(home, str):
        return False
    found = sys.modules.get(home)
    for part in getattr(thing, "__qualname__", "<nowhere>").split("."):
        found = getattr(found, part, None)
    return found is thing


def _methods_of(kind: type, name: str) -> Iterator[tuple[str, Callable[..., object], bool]]:
    is_interface = bool(vars(kind).get("_is_protocol"))
    seen = set()
    for base in kind.__mro__:
        # What comes from a library is not ours to read. A base of the package is, also if it is private.
        if base.__module__.partition(".")[0] != kind.__module__.partition(".")[0]:
            continue
        for member, value in vars(base).items():
            if member in seen:
                continue
            seen.add(member)
            if isinstance(value, type):
                if not member.startswith("_"):
                    yield from _methods_of(value, f"{name}.{member}")
                continue
            for attribute in ("fget", "func", "__func__"):
                value = getattr(value, attribute, None) or value
            if callable(value) and (not member.startswith("_") or _is_written_operator(member, value)):
                yield f"{name}.{member}", value, not is_interface


MAKERS = ("typing", "dataclasses", "enum", "pydantic")


def _is_written_operator(member: str, value: object) -> bool:
    """`__init__`, `__call__`, `__getitem__`... if somebody wrote them. Those of a dataclass, a model, an enum or an interface are not."""
    if member in ("__annotate_func__", "__annotate__"):
        return False
    code = getattr(inspect.unwrap(value), "__code__", None)
    is_operator = member.startswith("__") and member.endswith("__")
    is_made = code is None or code.co_filename == "<string>" or value.__module__.partition(".")[0] in MAKERS
    return is_operator and not is_made
