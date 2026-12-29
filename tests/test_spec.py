"""The type of a run against the contract 1.1 of the logbook: its schema and its three examples."""

import hashlib
import json
from datetime import date

import pytest
from documents import FIXTURES, WRONG, alterations, is_stricter_on_purpose
from jsonschema import Draft202012Validator, FormatChecker
from pydantic import ValidationError

from finnet_analytics.contracts import (
    CentralBankHaircut,
    Dense,
    DepositWithdrawal,
    Everyone,
    ExternalAssetAmountLoss,
    ExternalAssetLoss,
    InterbankFundingCut,
    OneGroup,
    OneInstitution,
    PerUsdSold,
    PrivateCreditLoss,
    SecurityHaircut,
    Sparse,
    StressSpec,
)

EXAMPLES = ["stress-spec", "stress-spec-quita-y-retiro", "stress-spec-corte-del-call"]
SCHEMA = json.loads((FIXTURES / "stress-spec.schema.json").read_bytes())
VALIDATOR = Draft202012Validator(SCHEMA, format_checker=FormatChecker())

# The three examples do not have every form. This one has the rest.
THE_REST = {
    "schema_version": "1.1", "snapshot_date": "2001-06-30", "seed": 2**64 - 1, "ensemble_size": 1,
    "network": {"method": "dense"}, "other_liabilities_rank": "senior",
    "shocks": [
        {"type": "external_asset_loss", "target": {"scope": "group", "institution_group": "Públicos"}, "fraction": 0.1},
        {"type": "external_asset_loss", "target": {"scope": "institution", "institution_id": "00007"}, "amount": 5.5},
        {"type": "private_credit_loss", "target": {"scope": "all"}, "fraction": 1.0},
        {"type": "deposit_withdrawal", "target": {"scope": "all"}, "fraction": 0.2, "currency": "all",
         "reserve_release": "full"},
    ],
    "price_impact": {"per_usd_sold": 1e-13, "exchange_rate": 1537.3}, "exercise_central_bank_puts": False,
    "tolerance": 1e-9, "max_iterations": 100,
}  # fmt: skip


def example(name):
    return json.loads((FIXTURES / f"{name}.example.json").read_bytes())


DOCUMENTS = {**{name: example(name) for name in EXAMPLES}, "the rest": THE_REST}


def accepts(document) -> bool:
    try:
        StressSpec.from_json(json.dumps(document).encode())
    except ValidationError:
        return False
    return True


def test_ac_001_the_copies_are_those_of_the_logbook():
    found = {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()[:16] for path in sorted(FIXTURES.glob("stress-spec*"))
    }
    assert found == {
        "stress-spec-corte-del-call.example.json": "315400b24680561e",
        "stress-spec-quita-y-retiro.example.json": "a02760e225c5c7f8",
        "stress-spec.example.json": "6451668208b0d06b",
        "stress-spec.schema.json": "1b81ea7b176bf4f8",
    }


@pytest.mark.parametrize("document", DOCUMENTS.values(), ids=DOCUMENTS)
def test_ac_001_the_examples_come_back_equal(document):
    assert VALIDATOR.is_valid(document)
    written = StressSpec.from_json(json.dumps(document).encode()).to_json()
    # The same order of fields too, at every level.
    order = {"object_pairs_hook": lambda pairs: pairs}
    assert json.loads(written, **order) == json.loads(json.dumps(document), **order)


@pytest.mark.parametrize("document", DOCUMENTS.values(), ids=DOCUMENTS)
def test_ac_002_what_the_schema_rejects_the_type_rejects(document):
    rejected = 0
    for path, change, other in alterations(document):
        if not VALIDATOR.is_valid(other):
            rejected += 1
            assert not accepts(other), (path, change)
        elif not (isinstance(change, int) and is_stricter_on_purpose(WRONG[change])):
            assert accepts(other), (path, change)
    assert rejected >= 500


HAIRCUT = {"type": "security_haircut", "fraction": 0.1, "include_public_sector_loans": True}
CREDIT = {"type": "private_credit_loss", "target": {"scope": "all"}, "fraction": 0.1}
IMPACT = {"per_fraction_sold": 0.3}


@pytest.mark.parametrize(
    ("changes", "problem"),
    [
        ({"shocks": [HAIRCUT], "price_impact": None}, "price_impact: a shock needs it"),
        ({"shocks": [HAIRCUT], "exercise_central_bank_puts": None}, "exercise_central_bank_puts: a shock needs it"),
        ({"shocks": [CREDIT], "exercise_central_bank_puts": None}, "price_impact: no shock uses it"),
        ({"shocks": [CREDIT], "price_impact": None}, "exercise_central_bank_puts: no shock uses it"),
        ({"shocks": []}, "price_impact: no shock uses it"),
        ({"network": {"method": "dense"}, "ensemble_size": 2}, "there is one dense network, and not 2"),
    ],
)
def test_ac_002_each_condition_between_fields(changes, problem):
    document = example("stress-spec-quita-y-retiro") | changes
    assert not VALIDATOR.is_valid(document)
    with pytest.raises(ValidationError, match=problem):
        StressSpec.from_json(json.dumps(document).encode())


@pytest.mark.parametrize("shocks", [[], [CREDIT], [{"type": "central_bank_haircut", "fraction": 0.1}]])
def test_ac_002_a_run_without_a_price(shocks):
    document = example("stress-spec") | {"shocks": shocks}
    assert VALIDATOR.is_valid(document)
    assert accepts(document)


def test_ac_002_the_same_run_written_in_python():
    everyone = Everyone()
    spec = StressSpec(
        schema_version="1.1",
        snapshot_date=date(2001, 6, 30),
        seed=2**64 - 1,
        ensemble_size=1,
        network=Dense(),
        other_liabilities_rank="senior",
        shocks=(
            ExternalAssetLoss(target=OneGroup(institution_group="Públicos"), fraction=0.1),
            ExternalAssetAmountLoss(target=OneInstitution(institution_id="00007"), amount=5.5),
            PrivateCreditLoss(target=everyone, fraction=1.0),
            DepositWithdrawal(target=everyone, fraction=0.2, currency="all", reserve_release="full"),
        ),
        price_impact=PerUsdSold(per_usd_sold=1e-13, exchange_rate=1537.3),
        exercise_central_bank_puts=False,
        tolerance=1e-9,
        max_iterations=100,
    )
    assert json.loads(spec.to_json()) == THE_REST
    with pytest.raises(ValidationError):
        StressSpec(**dict(spec) | {"shocks": ({"another": 1},)})


def test_ac_003_nothing_in_it_can_be_changed():
    spec = StressSpec.from_json(json.dumps(example("stress-spec-corte-del-call")).encode())
    cut, _, haircut = spec.shocks
    assert isinstance(cut, InterbankFundingCut)
    assert isinstance(haircut, CentralBankHaircut)
    assert isinstance(spec.network, Sparse)
    assert not isinstance(haircut, SecurityHaircut)
    for part, field, value in [(spec, "seed", 1), (cut, "fraction", 0.1), (cut.target, "institution_id", "B2")]:
        with pytest.raises(ValidationError, match="frozen"):
            setattr(part, field, value)
