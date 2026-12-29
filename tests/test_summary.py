"""The type of a summary against the contract 1.1 of the logbook: its schema and its example, solved by hand."""

import hashlib
import json

import pytest
from documents import FIXTURES, WRONG, alterations, is_stricter_on_purpose
from jsonschema import Draft202012Validator, FormatChecker
from pydantic import ValidationError
from referencing import Registry, Resource

from finnet_analytics.contracts import EnsembleContagionSummary, StressSpec

EXAMPLE = json.loads((FIXTURES / "ensemble-contagion-summary.example.json").read_bytes())
SCHEMA, SPEC = (
    json.loads((FIXTURES / f"{name}.schema.json").read_bytes()) for name in ("ensemble-contagion-summary", "stress-spec")
)
VALIDATOR = Draft202012Validator(
    SCHEMA,
    format_checker=FormatChecker(),
    registry=Registry().with_resource("stress-spec.schema.json", Resource.from_contents(SPEC)),
)


def problems_of(document) -> set[str]:
    """The kinds of error of a document. None, if it is accepted."""
    try:
        EnsembleContagionSummary.from_json(json.dumps(document).encode())
    except ValidationError as error:
        return {problem["type"] for problem in error.errors()}
    return set()


def test_ac_001_the_copies_are_those_of_the_logbook():
    names = ["ensemble-contagion-summary.example.json", "ensemble-contagion-summary.schema.json"]
    assert [hashlib.sha256((FIXTURES / name).read_bytes()).hexdigest()[:16] for name in names] == ["78400bff00185d5c", "065b0ebede512618"]


def test_ac_001_the_example_comes_back_equal():
    assert VALIDATOR.is_valid(EXAMPLE)
    summary = EnsembleContagionSummary.from_json(json.dumps(EXAMPLE).encode())
    order = {"object_pairs_hook": lambda pairs: pairs}
    assert json.loads(summary.to_json(), **order) == json.loads(json.dumps(EXAMPLE), **order)
    assert isinstance(summary.spec, StressSpec)


def test_ac_002_what_the_schema_rejects_the_type_rejects():
    rejected = 0
    for path, change, other in alterations(EXAMPLE):
        # What is inside the run is in `test_spec.py`.
        if path[0] == "spec" and len(path) > 1:
            continue
        problems = problems_of(other)
        if not VALIDATOR.is_valid(other):
            rejected += 1
            assert problems, (path, change)
        elif not (isinstance(change, int) and is_stricter_on_purpose(WRONG[change])):
            # A band out of order, or replicas that do not add up, are in the text of the contract and not in its schema.
            # With a wrong group, pydantic also says that there are too few.
            assert problems == set() or "contract_rule" in problems, (path, change)
            assert problems <= {"contract_rule", "too_short"}, (path, change)
    assert rejected >= 1000


def altered(path, value):
    document = json.loads(json.dumps(EXAMPLE))
    where = document
    for key in path[:-1]:
        where = where[key]
    where[path[-1]] = value
    return document


@pytest.mark.parametrize(
    ("path", "value", "problem"),
    [
        (("replicas", "failed"), 1, "are not the ones requested"),
        (("replicas", "completed"), 999, "are not the ones requested"),
        (("contagion", "defaults", "p02_5"), 1.0, "a band is in order"),
        (("contagion", "defaults", "median"), 1.0, "a band is in order"),
        (("liquidity", "price_change", "p97_5"), -0.1, "a band is in order"),
        (("groups", 0, "debtrank_ratio", "p02_5"), 0.9, "a band is in order"),
        (("flags",), ["failed_replicas", "failed_replicas"], "one is repeated"),
        (("spec", "ensemble_size"), 0, "greater than or equal to 1"),
    ],
)
def test_ac_003_the_replicas_and_the_bands(path, value, problem):
    with pytest.raises(ValidationError, match=problem):
        EnsembleContagionSummary.from_json(json.dumps(altered(path, value)).encode())


@pytest.mark.parametrize(
    ("path", "value"),
    [
        (("network", "interbank_gap_ratio"), None),
        (("network", "interbank_gap_ratio"), -0.3),
        (("liquidity", "price_change", "p02_5"), -0.5),
        (("flags",), ["failed_replicas", "insolvent_before_shock"]),
        (("replicas",), {"requested": 1000, "completed": 998, "failed": 2}),
    ],
)
def test_ac_003_what_is_right(path, value):
    assert problems_of(altered(path, value)) == set()


def test_ac_003_nothing_in_it_can_be_changed():
    summary = EnsembleContagionSummary.from_json(json.dumps(EXAMPLE).encode())
    for part, field in [(summary, "flags"), (summary.contagion.defaults, "median"), (summary.groups[0], "institutions")]:
        with pytest.raises(ValidationError, match="frozen"):
            setattr(part, field, 0)
