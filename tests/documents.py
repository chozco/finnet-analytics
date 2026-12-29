"""Breaks a document of a contract in one place, in every way that comes to mind."""

import copy
from collections.abc import Iterator
from pathlib import Path
from typing import Any

FIXTURES = Path(__file__).parent / "fixtures"

WRONG = [
    None, "", "x", "1.5", "all", "group", "dense", "sparse", "a" * 64, "A" * 64, True, False, -1, -1.5, -1e-9, 0, 0.0,
    1, 1e-9, 1e-6, 1.1e-6, 0.5, 1.0000001, 2, 1e308, 2**64 - 1, 2**64, [], {}, [None], "2026-10-31", "2026-13-31",
    "2026-02-30", "20261031", "0", "1793404800", 1793404800, "0.1.0", "1.0", "bardoscia_2015", "insolvent_before_shock",
]  # fmt: skip


def places(document: Any, path: tuple = ()) -> Iterator[tuple]:
    items = document.items() if isinstance(document, dict) else enumerate(document)
    for key, value in items:
        yield (*path, key)
        if isinstance(value, dict | list):
            yield from places(value, (*path, key))


def alterations(document: Any) -> Iterator[tuple[tuple, Any, Any]]:
    """The document with one thing changed: a value, a field that is missing, and one that is not in the contract."""
    for path in places(document):
        for change in ["remove", "add", "twice", *range(len(WRONG))]:
            other = copy.deepcopy(document)
            where = other
            for key in path[:-1]:
                where = where[key]
            last = path[-1]
            if change == "remove":
                del where[last]
            elif change == "add":
                if not isinstance(where[last], dict):
                    continue
                where[last]["another"] = 1
            elif change == "twice":
                if not isinstance(where, list):
                    continue
                where.append(copy.deepcopy(where[last]))
            else:
                where[last] = copy.deepcopy(WRONG[change])
            yield path, change, other


def is_stricter_on_purpose(value: Any) -> bool:
    """A whole number written with decimals is an integer for the schema, and not for the type."""
    return isinstance(value, float) and value.is_integer()
