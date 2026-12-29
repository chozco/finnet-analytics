"""The type of the balance sheets against the contract 1.1 of the logbook: its schema and its example."""

import copy
import inspect
import json
import typing
from datetime import date
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator, FormatChecker
from pydantic import ValidationError

from finnet_analytics.connectors import RegulatoryConnector
from finnet_analytics.contracts import InstitutionBalance, InstitutionMarginSnapshot, SnapshotSource

FIXTURES = Path(__file__).parent / "fixtures"
EXAMPLE = (FIXTURES / "institution-margin-snapshot.example.json").read_bytes()
SCHEMA = json.loads((FIXTURES / "institution-margin-snapshot.schema.json").read_bytes())
VALIDATOR = Draft202012Validator(SCHEMA, format_checker=FormatChecker())


def type_accepts(document) -> bool:
    try:
        InstitutionMarginSnapshot.from_json(json.dumps(document).encode())
    except ValidationError:
        return False
    return True


def test_ac_011_the_example_comes_back_equal():
    written = InstitutionMarginSnapshot.from_json(EXAMPLE).to_json()
    assert json.loads(written) == json.loads(EXAMPLE)
    assert "Sintético".encode() in written
    # The same order of fields too, at every level.
    order = {"object_pairs_hook": lambda pairs: [key for key, _ in pairs]}
    assert json.loads(written, **order) == json.loads(EXAMPLE, **order)


def test_ac_011_every_number_comes_back_the_same():
    document = json.loads(EXAMPLE)
    numbers = [0.1 + 0.2, 1e-300, 1.7976931348623157e308, 94500146532.123456, 5e-324, 2.0**53 + 2]
    for bank in document["institutions"]:
        for number in numbers:
            bank["equity"] = -number
            back = InstitutionMarginSnapshot.from_json(json.dumps(document).encode())
            assert back.institutions[document["institutions"].index(bank)].equity == -number
            assert json.loads(back.to_json()) == document


def test_ac_011_the_type_has_the_fields_of_the_schema():
    institution = SCHEMA["$defs"]["institution"]
    for model, schema in [
        (InstitutionMarginSnapshot, SCHEMA),
        (SnapshotSource, SCHEMA["properties"]["source"]),
        (InstitutionBalance, institution),
    ]:
        assert list(model.model_fields) == schema["required"] == list(schema["properties"])
        assert all(field.is_required() for field in model.model_fields.values())


def places(document, path=()):
    """The path of every value of a document, and only the first bank."""
    items = document.items() if isinstance(document, dict) else enumerate(document[:1])
    for key, value in items:
        yield (*path, key)
        if isinstance(value, dict | list):
            yield from places(value, (*path, key))


WRONG = [
    None, "", "x", "1.5", "1.0", "USD", "usd", "USDD", "ARS\n", "a" * 64, "A" * 64, "a" * 65, True, False, -1, -1.5,
    0, 0.0, 1, 1e308, [], {}, "2026-10-31", "2026-10-30T00:00:00", "2026-13-31", "2026-02-30", "20261031", "2026-1-1",
    "2026-10-31\n", "0", "1793404800", "1793404800.5", "٢٠٢٦-10-31", 1793404800,
]  # fmt: skip


def altered():
    """The example with one thing changed: a value, a field that is missing and one that is not in the contract."""
    for path in places(json.loads(EXAMPLE)):
        for change in ["remove", "add", *range(len(WRONG))]:
            document = json.loads(EXAMPLE)
            where = document
            for key in path[:-1]:
                where = where[key]
            if change == "remove":
                del where[path[-1]]
            elif change == "add":
                where = where[path[-1]]
                if not isinstance(where, dict):
                    continue
                where["another"] = 1
            else:
                where[path[-1]] = copy.deepcopy(WRONG[change])
            yield path, change, document


def test_ac_012_what_the_schema_rejects_the_type_rejects():
    cases = rejected = 0
    for path, change, document in altered():
        cases += 1
        if not VALIDATOR.is_valid(document):
            rejected += 1
            assert not type_accepts(document), (path, change)
    assert cases >= 800
    assert rejected >= 500


def test_ac_012_what_the_schema_accepts_the_type_accepts():
    # Three things on purpose: a whole number written with decimals, an end of line that the schema overlooks after a
    # `$`, and the date of AC-013.
    stricter = {("amount_unit",), ("currency",), ("period_date",)}
    for path, change, document in altered():
        if path not in stricter and VALIDATOR.is_valid(document):
            assert type_accepts(document), (path, change)


@pytest.mark.parametrize("number", ["NaN", "Infinity", "-Infinity", "1e999"])
@pytest.mark.parametrize("field", ["equity", "external_assets", "identity_tolerance"])
def test_ac_012_a_number_that_is_not_finite(field, number):
    text = EXAMPLE.decode()
    before = {"equity": '"equity": 5.0', "external_assets": '"external_assets": 100.0'}
    old = before.get(field, '"identity_tolerance": 1e-06')
    assert old in text
    with pytest.raises(ValidationError, match=field):
        InstitutionMarginSnapshot.from_json(text.replace(old, f'"{field}": {number}', 1).encode())


@pytest.mark.parametrize("day", ["2026-10-30", "2026-10-01", "2028-02-28"])
def test_ac_013_the_date_is_the_end_of_a_month(day):
    text = EXAMPLE.decode().replace('"2026-10-31"', f'"{day}"')
    with pytest.raises(ValidationError, match="not the last day of its month"):
        InstitutionMarginSnapshot.from_json(text.encode())


def test_ac_013_the_end_of_february():
    text = EXAMPLE.decode().replace('"2026-10-31"', '"2028-02-29"')
    assert InstitutionMarginSnapshot.from_json(text.encode()).period_date == date(2028, 2, 29)


def test_ac_013_nothing_in_it_can_be_changed():
    snapshot = InstitutionMarginSnapshot.from_json(EXAMPLE)
    for part, field, value in [
        (snapshot, "period_date", date(2026, 9, 30)),
        (snapshot, "institutions", ()),
        (snapshot.source, "name", "another"),
        (snapshot.institutions[0], "equity", 1.0),
    ]:
        with pytest.raises(ValidationError, match="frozen"):
            setattr(part, field, value)
    assert type(snapshot.institutions) is tuple


@pytest.mark.parametrize("amount", [float("nan"), float("inf"), -5.0])
def test_ac_013_a_bank_that_was_copied_with_a_wrong_amount(amount):
    # `model_copy` checks nothing: it is checked when the bank goes into a document.
    snapshot = InstitutionMarginSnapshot.from_json(EXAMPLE)
    wrong = snapshot.institutions[0].model_copy(update={"external_assets": amount})
    fields = {name: getattr(snapshot, name) for name in InstitutionMarginSnapshot.model_fields}
    assert InstitutionMarginSnapshot(**fields) == snapshot
    with pytest.raises(ValidationError, match="external_assets"):
        InstitutionMarginSnapshot(**fields | {"institutions": (wrong, *snapshot.institutions[1:])})


def test_ac_013_text_is_a_date_only_in_a_document():
    fields = {"name": "a", "reference": "b", "sha256": "0" * 64}
    with pytest.raises(ValidationError, match="retrieved_on"):
        SnapshotSource(**fields, retrieved_on="2026-10-31")


def test_ac_015_a_connector_asks_for_the_cutoff():
    signature = inspect.signature(RegulatoryConnector.load_snapshot)
    assert list(signature.parameters) == ["self", "period_date", "cutoff_date"]
    assert {parameter.default for parameter in signature.parameters.values()} == {inspect.Parameter.empty}
    assert typing.get_type_hints(RegulatoryConnector.load_snapshot) == {
        "period_date": date,
        "cutoff_date": date,
        "return": InstitutionMarginSnapshot,
    }
    assert "CutoffViolationError" in RegulatoryConnector.load_snapshot.__doc__


def test_ac_012_a_system_has_at_least_two_institutions():
    document = json.loads(EXAMPLE)
    for left, accepted in [(2, True), (1, False), (0, False)]:
        document["institutions"] = document["institutions"][:left]
        assert type_accepts(document) is VALIDATOR.is_valid(document) is accepted


def test_ac_012_an_error_names_the_field_and_not_the_amount():
    text = EXAMPLE.decode().replace('"external_assets": 100.0', '"external_assets": -98765.0', 1)
    with pytest.raises(ValidationError, match=r"institutions\.0\.external_assets") as error:
        InstitutionMarginSnapshot.from_json(text.encode())
    assert "98765" not in str(error.value)
