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
    """Whether the shape is right. The rules between fields are not in the schema, and have their own tests."""
    try:
        InstitutionMarginSnapshot.from_json(json.dumps(document).encode())
    except ValidationError as error:
        return {problem["type"] for problem in error.errors()} == {"contract_rule"}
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
            # The only amount that no rule compares with another.
            bank["central_bank_puts"] = number
            back = InstitutionMarginSnapshot.from_json(json.dumps(document).encode())
            assert back.institutions[document["institutions"].index(bank)].central_bank_puts == number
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


# Plan 008: the seven rules between fields


def problems_of(document) -> list[str]:
    """What the rules say of a document, one line for each problem."""
    data = json.dumps(document).encode()
    with pytest.raises(ValidationError) as error:
        InstitutionMarginSnapshot.from_json(data)
    (only,) = error.value.errors()
    assert only["type"] == "contract_rule"
    return only["msg"].split("\n")


def example_with(**amounts):
    """The example of the contract, with other amounts in its first bank."""
    document = json.loads(EXAMPLE)
    document["institutions"][0] |= amounts
    return document


# The first bank has: external assets 100, of them 20 liquid, 10 government, 60 private and 5 public; deposits 75 and
# loans taken 20; equity 5. The expected gaps are by hand.
@pytest.mark.parametrize(
    ("amounts", "problem"),
    [
        ({"equity": 7.5}, "IDENTITY_MISMATCH B1 on 2026-10-31: assets and liabilities differ by -2.5"),
        ({"other_liabilities": 1.0}, "IDENTITY_MISMATCH B1 on 2026-10-31: assets and liabilities differ by -1.0"),
        ({"private_credit": 68.0}, "HOLDINGS_EXCEED_ASSETS B1 on 2026-10-31: by 3.0"),
        ({"central_bank_securities": 5.5}, "HOLDINGS_EXCEED_ASSETS B1 on 2026-10-31: by 0.5"),
        ({"foreign_currency_deposits": 76.0}, "PART_EXCEEDS_TOTAL B1 on 2026-10-31: foreign_currency_deposits by 1.0"),
        (
            {"sovereign_securities_at_cost": 12.0},
            "PART_EXCEEDS_TOTAL B1 on 2026-10-31: sovereign_securities_at_cost by 2.0",
        ),
        # The account at the central bank has 8, of them 3 in dollars; the dollars in cash are 5.
        (
            {"foreign_currency_central_bank_reserves": 5.5},
            "PART_EXCEEDS_TOTAL B1 on 2026-10-31: foreign_currency_central_bank_reserves by 0.5",
        ),
        (
            {"foreign_currency_central_bank_reserves": 9.0, "foreign_currency_liquid_assets": 10.0},
            "PART_EXCEEDS_TOTAL B1 on 2026-10-31: foreign_currency_central_bank_reserves by 1.0",
        ),
        # 8 - 3 of pesos at the central bank, and 17 in dollars, over 20 in cash.
        ({"foreign_currency_liquid_assets": 17.0}, "PART_EXCEEDS_TOTAL B1 on 2026-10-31: liquid_assets by 2.0"),
    ],
)
def test_ac_001_each_rule_has_its_error(amounts, problem):
    assert problems_of(example_with(**amounts)) == [problem]


def test_ac_001_an_institution_twice():
    document = json.loads(EXAMPLE)
    for times in (2, 3):
        document["institutions"].append(document["institutions"][1])
        assert problems_of(document) == [f"DUPLICATE_INSTITUTION B2 on 2026-10-31: {times} times"]


def test_ac_001_puts_may_be_more_than_the_securities():
    assert type_accepts(example_with(central_bank_puts=1e9))


def test_ac_001_the_rules_are_checked_too_when_it_is_built_in_python():
    snapshot = InstitutionMarginSnapshot.from_json(EXAMPLE)
    fields = {name: getattr(snapshot, name) for name in InstitutionMarginSnapshot.model_fields}
    wrong = snapshot.institutions[0].model_copy(update={"equity": 6.0})
    with pytest.raises(ValidationError, match="IDENTITY_MISMATCH B1"):
        InstitutionMarginSnapshot(**fields | {"institutions": (wrong, *snapshot.institutions[1:])})


EPSILON = 2.0**-52


@pytest.mark.parametrize(
    ("at_the_limit", "over"),
    [
        # Rule 1: the tolerance of 0.5, and the allowance over 100 + 95.5 + 5, which is what is added.
        ({"other_liabilities": 0.5}, {"other_liabilities": 0.5 + 16 * EPSILON * 256}),
        # Rule 2: 20 + 10 + 60 + 5 + 5 is 100, and the allowance is 8 epsilon of 100.
        ({"central_bank_securities": 5.0 + 800 * EPSILON}, {"central_bank_securities": 5.0 + 960 * EPSILON}),
        # Rules 5, 6 and 7: 8 epsilon of 75, of 10, of 5 and of 20.
        ({"foreign_currency_deposits": 75 * (1 + 8 * EPSILON)}, {"foreign_currency_deposits": 75 * (1 + 12 * EPSILON)}),
        (
            {"sovereign_securities_at_cost": 10 * (1 + 8 * EPSILON)},
            {"sovereign_securities_at_cost": 10 * (1 + 12 * EPSILON)},
        ),
        (
            {"foreign_currency_central_bank_reserves": 5 * (1 + 8 * EPSILON)},
            {"foreign_currency_central_bank_reserves": 5 * (1 + 12 * EPSILON)},
        ),
        ({"foreign_currency_liquid_assets": 15.0}, {"foreign_currency_liquid_assets": 15 * (1 + 16 * EPSILON)}),
    ],
)
def test_ac_002_at_the_limit_and_one_step_over(at_the_limit, over):
    for amounts, accepted in [(at_the_limit, True), (over, False)]:
        document = example_with(**amounts)
        document["identity_tolerance"] = 0.5
        if accepted:
            InstitutionMarginSnapshot.from_json(json.dumps(document).encode())
        else:
            assert len(problems_of(document)) == 1


@pytest.mark.parametrize(("epsilons", "accepted"), [(8, True), (9, False)])
def test_ac_002_the_allowance_of_the_identity(epsilons, accepted):
    # What is added is 128, 32, 64 and 32: a size of 256.
    nothing = {name: 0.0 for name in InstitutionBalance.model_fields if not name.startswith("institution_")}
    amounts = {"external_assets": 128.0, "external_deposits": 32.0, "interbank_liabilities_total": 64.0}
    document = example_with(**nothing | amounts | {"equity": 32.0 + epsilons * 256 * EPSILON})
    document["identity_tolerance"] = 0.0
    if accepted:
        InstitutionMarginSnapshot.from_json(json.dumps(document).encode())
    else:
        assert len(problems_of(document)) == 1


def test_ac_002_decimals_that_are_not_exact():
    # 0.1 + 0.2 is not 0.3 in binary: without the allowance, this balance sheet would be rejected.
    nothing = dict.fromkeys(json.loads(EXAMPLE)["institutions"][0], 0.0)
    ids = {"institution_id": "B1", "institution_group": "x"}
    amounts = {"external_assets": 0.3, "external_deposits": 0.1, "other_liabilities": 0.2}
    document = example_with(**nothing | ids | amounts)
    document["identity_tolerance"] = 0.0
    assert 0.3 - (0.1 + 0.2) != 0
    InstitutionMarginSnapshot.from_json(json.dumps(document).encode())


def test_ac_003_every_problem_is_said():
    document = example_with(equity=7.5, private_credit=68.0, foreign_currency_deposits=76.0)
    document["institutions"][1]["equity"] += 1
    assert [line.split(" on ")[0] for line in problems_of(document)] == [
        "HOLDINGS_EXCEED_ASSETS B1",
        "PART_EXCEEDS_TOTAL B1",
        "IDENTITY_MISMATCH B1",
        "IDENTITY_MISMATCH B2",
    ]


def test_ac_001_the_message_says_the_gap_and_not_the_amounts():
    document = example_with(equity=98765.0)
    assert "98765" not in problems_of(document)[0]
    assert "-98760.0" in problems_of(document)[0]
