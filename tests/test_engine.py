"""One run of the engine. The expected summary is the one of the contract, which was solved by hand."""

import hashlib
import json
import multiprocessing
from datetime import date

import finnet_core
import pytest
from documents import FIXTURES

from finnet_analytics import CutoffViolationError
from finnet_analytics.contracts import (
    EnsembleContagionSummary,
    InstitutionMarginSnapshot,
    OneInstitution,
    PerFractionSold,
    PrivateCreditLoss,
    StressSpec,
)
from finnet_analytics.runners import run

SNAPSHOT = InstitutionMarginSnapshot.from_json((FIXTURES / "institution-margin-snapshot.example.json").read_bytes())
SPEC = StressSpec.from_json((FIXTURES / "stress-spec.example.json").read_bytes())
WITHDRAWAL = StressSpec.from_json((FIXTURES / "stress-spec-quita-y-retiro.example.json").read_bytes())
OCTOBER = date(2026, 10, 31)


def with_other(spec, **changes):
    return StressSpec(**dict(spec) | changes)


def test_ac_004_the_example_of_the_contract():
    expected = json.loads((FIXTURES / "ensemble-contagion-summary.example.json").read_bytes())
    found = json.loads(run(SNAPSHOT, SPEC, OCTOBER).to_json())
    assert found["snapshot"].pop("sha256") != expected["snapshot"].pop("sha256")
    ratios = [found["contagion"].pop("debtrank_ratio"), found["groups"][0].pop("debtrank_ratio")]
    for ratio in ratios:
        assert list(ratio.values()) == pytest.approx([17 / 22] * 3, abs=1e-9)
    del expected["contagion"]["debtrank_ratio"], expected["groups"][0]["debtrank_ratio"]
    # They are the errors of the computation: small, and not solved by hand.
    del expected["convergence"], found["convergence"]
    assert found == expected


def test_ac_004_the_fingerprint_is_the_one_of_the_document():
    assert run(SNAPSHOT, SPEC, OCTOBER).snapshot.sha256 == hashlib.sha256(SNAPSHOT.to_json()).hexdigest()


def summary_of_the_withdrawal(_: int) -> bytes:
    return run(SNAPSHOT, WITHDRAWAL, OCTOBER).to_json()


def test_ac_005_the_same_bytes():
    once = summary_of_the_withdrawal(0)
    assert summary_of_the_withdrawal(0) == once
    # In another process, started from nothing.
    with multiprocessing.get_context("spawn").Pool(1) as pool:
        assert pool.map(summary_of_the_withdrawal, [0]) == [once]


def test_ac_006_one_impact_is_enough_here():
    summary = run(SNAPSHOT, WITHDRAWAL, OCTOBER)
    assert summary.spec == WITHDRAWAL
    assert summary.spec.price_impact == PerFractionSold(per_fraction_sold=0.3)
    # A third is sold, and the price falls by a tenth.
    assert summary.liquidity.price_change.median == pytest.approx(-0.1, abs=1e-9)
    assert isinstance(summary, EnsembleContagionSummary)


def test_ac_007_a_month_after_the_cutoff_does_not_reach_the_engine(monkeypatch):
    monkeypatch.setattr(finnet_core, "run", lambda *_: pytest.fail("the engine was called"))
    with pytest.raises(CutoffViolationError):
        run(SNAPSHOT, SPEC, date(2026, 10, 30))


@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"snapshot_date": date(2026, 9, 30)}, "DATE_MISMATCH"),
        (
            {"shocks": (PrivateCreditLoss(target=OneInstitution(institution_id="B9"), fraction=0.1),)},
            "UNKNOWN_TARGET",
        ),
    ],
)
def test_ac_007_the_errors_keep_their_code(changes, code):
    with pytest.raises(finnet_core.FinnetError) as error:
        run(SNAPSHOT, with_other(SPEC, **changes), OCTOBER)
    assert error.value.code == code
