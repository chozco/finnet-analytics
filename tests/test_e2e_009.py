"""Plan 009 from end to end, only with what is public: from a source to an answer, and what cannot be answered."""

import json
import random
import re
import subprocess
import sys
from datetime import date
from pathlib import Path

import finnet_core
import pytest
from pydantic import ValidationError

import finnet_analytics as fa
from finnet_analytics import contracts as c
from finnet_analytics.connectors import SyntheticConnector
from finnet_analytics.runners import Scenario, Settings, run, run_curve
from finnet_analytics.summaries import Crossing, Measure, NotAvailableError, curve_table, frontier

ROOT = Path(__file__).parents[1]
FIXTURES = ROOT / "tests" / "fixtures"
MONTH = date(2026, 10, 31)
EVERYONE = c.Everyone()
SETTINGS = Settings(
    seed=9, ensemble_size=30, target_density=0.05, other_liabilities_rank="pari_passu", tolerance=1e-9, max_iterations=5000
)
IMPACTS = [c.PerUsdSold(per_usd_sold=1e-13, exchange_rate=1537.3), c.PerFractionSold(per_fraction_sold=0.3)]
CREDIT = c.PrivateCreditLoss(target=EVERYONE, fraction=1.0)


class Fixed:
    """A source with one document."""

    def __init__(self, snapshot):
        self.snapshot = snapshot

    def load_snapshot(self, period_date, cutoff_date):
        fa.require_period(period_date, cutoff_date)
        return self.snapshot


THREE = c.InstitutionMarginSnapshot.from_json((FIXTURES / "institution-margin-snapshot.example.json").read_bytes())


def curve(scenario, sizes, impacts=(), source=None, cutoff=MONTH):
    source = source or Fixed(THREE)
    return run_curve(source, scenario, MONTH, cutoff, sizes=sizes, price_impacts=impacts, settings=SETTINGS)


def first(found, measure, at_least, **where):
    (one,) = frontier(found, MONTH, measure=measure, at_least=at_least, **{"line": "sparse", "group": None} | where)
    return one.median


def test_ac_001_to_ac_007_one_run_from_its_two_files():
    spec = c.StressSpec.from_json((FIXTURES / "stress-spec.example.json").read_bytes())
    summary = run(THREE, spec, MONTH)
    assert summary.spec == spec
    assert summary.direct.initial_loss_ratio == pytest.approx(4 / 22)
    assert summary.contagion.debtrank_ratio.median == pytest.approx(17 / 22)
    assert run(THREE, spec, MONTH).to_json() == summary.to_json()
    with pytest.raises(fa.CutoffViolationError):
        run(THREE, spec, date(2026, 9, 30))
    nobody = c.PrivateCreditLoss(target=c.OneInstitution(institution_id="B9"), fraction=0.1)
    wrong = c.StressSpec(**dict(spec) | {"shocks": (nobody,)})
    with pytest.raises(finnet_core.FinnetError) as error:
        run(THREE, wrong, MONTH)
    assert error.value.code == "UNKNOWN_TARGET"
    broken = json.loads(spec.to_json()) | {"price_impact": {"per_fraction_sold": 0.3}}
    with pytest.raises(ValidationError, match="no shock uses it"):
        c.StressSpec.from_json(json.dumps(broken).encode())


def test_ac_008_to_ac_011_a_run_over_a_haircut_that_is_fixed():
    scenario = Scenario(
        name="a run after a haircut",
        growing=(c.DepositWithdrawal(target=EVERYONE, fraction=0.5, currency="all", reserve_release="full"),),
        fixed=(c.SecurityHaircut(fraction=0.25, include_public_sector_loans=True),),
        exercise_central_bank_puts=True,
    )
    source = SyntheticConnector(seed=3, institutions=16)
    found = curve(scenario, [0.2, 0.8], IMPACTS, source)
    fractions = [tuple(shock.fraction for shock in point.sparse.spec.shocks) for point in found.points]
    assert fractions == [(0.1, 0.25), (0.4, 0.25)] * 2
    # Without anybody leaving, the haircut is the same loss in every line and size.
    losses = {getattr(point, line).direct for point in found.points for line in ("sparse", "dense", "no_network")}
    assert len({loss.initial_loss_ratio for loss in losses}) == 1
    for sizes, impacts in [([0.8, 0.2], IMPACTS), ([0.5], IMPACTS[:1]), ([0], IMPACTS)]:
        with pytest.raises(ValueError):
            curve(scenario, sizes, impacts, source)


def test_ac_012_ac_015_ac_016_the_three_banks_by_hand():
    found = curve(Scenario(name="credit", growing=(CREDIT,), exercise_central_bank_puts=None), [0.05, 0.1, 0.12, 0.13, 0.15, 0.16])
    assert first(found, Measure.DEFAULTS, 1) == Crossing(0.10, False)
    assert first(found, Measure.DEFAULTS, 2, line="no_network") == Crossing(0.15, False)
    assert first(found, Measure.DEFAULTS_ADDED_BY_NETWORK, 1) == Crossing(0.12, True)
    assert first(found, Measure.DEFAULTS_ADDED_BY_NETWORK, 2, line="dense") == Crossing(0.13, True)
    assert first(found, Measure.DEFAULTS_ADDED_BY_NETWORK, 3) == Crossing(None, False)


def test_ac_013_ac_017_ac_019_a_cut_of_the_call():
    cut = Scenario(
        name="cut", growing=(c.InterbankFundingCut(target=EVERYONE, fraction=1.0),), exercise_central_bank_puts=False
    )
    source = SyntheticConnector(seed=4, institutions=16)
    found = curve(cut, [0.5, 1.0], IMPACTS, source)
    assert all(point.no_network is None for point in found.points)
    for measure, line, why in [
        (Measure.TOTAL_LOSS, "sparse", "the median of a sum"),
        (Measure.DEFAULTS_ADDED_BY_NETWORK, "sparse", "no interbank funding"),
        (Measure.DEFAULTS, "no_network", "no interbank funding"),
    ]:
        with pytest.raises(NotAvailableError, match=why):
            frontier(found, MONTH, measure=measure, at_least=0.1, line=line, group=None)
    assert len(frontier(found, MONTH, measure=Measure.SHORT_OF_CASH, at_least=1, line="sparse", group=None)) == 2
    assert "no_network" not in set(curve_table(found, MONTH)["line"])


def test_ac_018_a_bank_that_already_did_not_pay():
    # V is owed 20 by U, which cannot pay. V has 2 of equity and 40 of private credit.
    nothing = {name: 0.0 for name in c.InstitutionBalance.model_fields if not name.startswith("institution_")}
    banks = [
        {"external_assets": 80.0, "external_deposits": 70.0, "interbank_liabilities_total": 20.0, "equity": -10.0},
        {"external_assets": 50.0, "interbank_assets_total": 20.0, "external_deposits": 68.0, "equity": 2.0, "private_credit": 40.0},
        {"external_assets": 100.0, "external_deposits": 80.0, "equity": 20.0},
    ]
    system = c.InstitutionMarginSnapshot(
        **dict(THREE)
        | {
            "institutions": tuple(
                c.InstitutionBalance(institution_id=name, institution_group="g", **nothing | bank)
                for name, bank in zip("UVW", banks, strict=True)
            )
        }
    )
    found = curve(Scenario(name="credit", growing=(CREDIT,), exercise_central_bank_puts=None), [0.06], source=Fixed(system))
    row = next(
        row
        for row in curve_table(found, MONTH).iter_rows(named=True)
        if (row["measure"], row["line"], row["group"]) == ("defaults_added_by_network", "sparse", None)
    )
    assert (row["p02_5"], row["median"], row["p97_5"]) == (-1, -1, -1)


def test_ac_020_to_ac_023_by_group_and_without_names():
    source = SyntheticConnector(seed=11, institutions=24)
    found = curve(Scenario(name="credit", growing=(CREDIT,), exercise_central_bank_puts=None), [0.1, 0.3, 0.6], source=source)
    table = curve_table(found, MONTH)
    for group in ("Públicos", "Privados nacionales"):
        size = first(found, Measure.DEFAULTS, 1, group=group).size
        rows = table.rows_by_key(["line", "group", "measure", "size"], named=True)
        assert rows["sparse", group, "defaults", size][0]["median"] >= 1
    with pytest.raises(NotAvailableError, match="by group"):
        first(found, Measure.SHORT_OF_CASH, 1, group="Públicos")
    assert not re.search(r"S00\d\d", table.write_csv())


def test_ac_024_to_ac_026_the_cutoff_goes_all_the_way():
    credit = Scenario(name="credit", growing=(CREDIT,), exercise_central_bank_puts=None)
    source = SyntheticConnector(seed=1, institutions=12)
    today, later = (curve(credit, [0.3], source=source, cutoff=day) for day in (MONTH, date(2030, 1, 31)))
    assert today == later
    before = date(2026, 10, 30)
    for asked in (
        lambda: curve(credit, [0.3], source=source, cutoff=before),
        lambda: curve_table(today, before),
        lambda: frontier(today, before, measure=Measure.DEFAULTS, at_least=1, line="sparse", group=None),
    ):
        with pytest.raises(fa.CutoffViolationError):
            asked()


def test_the_example_of_the_readme():
    example = (ROOT / "examples" / "frontier.py").read_text(encoding="utf-8")
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert example[example.index("from datetime") :] in readme
    printed = subprocess.run(
        [sys.executable, str(ROOT / "examples" / "frontier.py")], capture_output=True, text=True, check=True
    ).stdout
    assert printed in readme
