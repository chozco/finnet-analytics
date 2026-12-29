"""The real files of the BCRA, only where they are: git does not have them. No message says the amount of a bank."""

import csv
import json
import os
from datetime import date
from pathlib import Path

import pytest

from finnet_analytics.connectors import BcraConnector, MonthRejectedError, SyntheticConnector
from finnet_analytics.contracts import InstitutionBalance

DATA, PANEL, TOTALS, SPEC = (
    os.environ.get(name) for name in ("FINNET_DATA_DIR", "FINNET_PANEL_DIR", "FINNET_TOTALS", "FINNET_SPEC")
)
MONTHS = [
    (date(year + month // 12, month % 12 + 1, 1) - date.resolution)
    for year in range(1998, 2027)
    for month in range(1, 13)
    if (1998, 6) <= (year, month) <= (2026, 10)
]
# By hand from the data model of the plan, section 9.
REJECTED = {
    "NEGATIVE_AMOUNT 00025": ["1998-06", "1998-07", "1998-08", "1998-09"],
    "NEGATIVE_AMOUNT 00315": ["1999-04", "1999-05", "1999-06", "1999-07"],
    "NEGATIVE_AMOUNT 44092": ["2000-01", "2000-02"],
    "NEGATIVE_AMOUNT 00094": ["2002-08"],
    "ABSENT_INSTITUTIONS": [
        "1998-11",
        *(f"1999-{month:02d}" for month in range(3, 8)),
        *(f"2002-{month:02d}" for month in range(1, 9)),
        "2003-12",
        "2004-01",
    ],
}


@pytest.fixture(scope="module")
def bcra():
    if not DATA:
        pytest.skip("FINNET_DATA_DIR is not set")
    return BcraConnector(Path(DATA), repo_collateral=False)


@pytest.fixture(scope="module")
def panel(bcra):
    """Every month that comes out, each one in a run at its own date, and the reasons of the others."""
    months, rejected = {}, {}
    for day in MONTHS:
        try:
            months[day] = bcra.load_month(day, day)
        except MonthRejectedError as error:
            rejected[f"{day:%Y-%m}"] = error.reasons
    return months, rejected


def test_ac_025_the_months_that_come_out(panel):
    months, rejected = panel
    assert (len(MONTHS), len(months), len(rejected)) == (341, 319, 22)
    assert sum(day.year >= 2011 for day in months) == 190
    found = {}
    for month, reasons in rejected.items():
        for start in {reason.partition(":")[0] for reason in reasons}:
            found.setdefault(start, []).append(month)
    assert found == REJECTED


def test_ac_012_every_bank_has_a_balance_sheet(panel):
    # In four of these months there was a bank that had not opened, with its number of branches and nothing else.
    for day, month in panel[0].items():
        for bank in month.snapshot.institutions:
            assert bank.external_assets + bank.interbank_assets_total > 0, (day, bank.institution_id)


def test_ac_025_the_amounts_are_the_ones_of_the_panel_in_use(panel):
    if not PANEL:
        pytest.skip("FINNET_PANEL_DIR is not set")
    fields = [name for name in InstitutionBalance.model_fields if not name.startswith("institution_")]
    assert len(fields) == 17
    compared = different = 0
    for file in sorted(Path(PANEL).glob("*.json")):
        before = json.loads(file.read_bytes())
        after = panel[0][date.fromisoformat(before["period_date"])].snapshot
        assert [bank.institution_id for bank in after.institutions] == [
            bank["institution_id"] for bank in before["institutions"]
        ]
        for new, old in zip(after.institutions, before["institutions"], strict=True):
            different += sum(getattr(new, name) != old[name] for name in fields)
        compared += 1
    assert (compared, different) == (190, 0)


def test_ac_025_a_month_is_the_same_whenever_it_is_asked_for(bcra, panel):
    for day, month in panel[0].items():
        assert bcra.load_month(day, MONTHS[-1]) == month


def test_ac_026_the_totals_that_the_bcra_published(bcra):
    if not TOTALS:
        pytest.skip("FINNET_TOTALS is not set")
    with Path(TOTALS).open(encoding="utf-8", newline="") as text:
        published = {row["month"]: row for row in csv.DictReader(text)}
    assert len(published) == 66
    compared = 0
    for day in MONTHS:
        if (row := published.get(f"{day:%Y-%m}")) is None:
            continue
        month = bcra.load_month(day, day)
        # What an adjustment moved to the other side is not in the total of the BCRA.
        moved = sum(note.amount for note in month.report.adjustments if note.rule in MOVES)
        banks = month.snapshot.institutions
        assets = sum(bank.external_assets + bank.interbank_assets_total for bank in banks) - moved
        assert assets == pytest.approx(float(row["assets"]), rel=0.0035), row["month"]
        assert sum(bank.equity for bank in banks) == pytest.approx(float(row["equity"]), rel=0.0035), row["month"]
        compared += 1
    assert compared == 66


MOVES = ("CASH_TO_LIABILITIES", "CALL_RECLASSIFIED")


def test_ac_025_with_the_securities_in_repos():
    if not DATA:
        pytest.skip("FINNET_DATA_DIR is not set")
    bcra = BcraConnector(Path(DATA), repo_collateral=True)
    for day in MONTHS:
        if 2011 <= day.year <= 2017:
            assert bcra.load_month(day, day).report.repo_collateral


def test_ac_025_the_engine_reads_every_month(panel):
    engine = pytest.importorskip("finnet_core")
    if not SPEC:
        pytest.skip("FINNET_SPEC is not set")
    spec = json.loads(Path(SPEC).read_text(encoding="utf-8"))
    spec["ensemble_size"] = 5
    spec["shocks"] = [{"type": "external_asset_loss", "target": {"scope": "all"}, "fraction": 0.05}]
    made_up = SyntheticConnector(seed=1, institutions=20)
    snapshots = [month.snapshot for month in panel[0].values()]
    snapshots += [made_up.load_snapshot(day, day) for day in MONTHS[-12:]]
    for snapshot in snapshots:
        spec["snapshot_date"] = str(snapshot.period_date)
        summary = json.loads(engine.run(snapshot.to_json(), json.dumps(spec)))
        assert summary["snapshot"]["period_date"] == str(snapshot.period_date)
    assert len(snapshots) == 319 + 12
