"""One month of the BCRA, from made-up files to its document and its report."""

import copy
import inspect
import json
import pickle
import shutil
from datetime import date

import pytest
from bcra_files import FOREIGN, NATIONAL, ORIGIN, PUBLIC, write_files

from finnet_analytics import CutoffViolationError, InvalidPeriodError, NoDataError
from finnet_analytics.connectors import BcraConnector, MonthRejectedError, RegulatoryConnector
from finnet_analytics.contracts import InstitutionMarginSnapshot

JANUARY, FEBRUARY, MARCH = date(2011, 1, 31), date(2011, 2, 28), date(2011, 3, 31)

# In thousands. Each bank has assets of 1.000 and equity of 100. A lends 40 and B takes them.
A = {111015: 200, 121003: 100, 131711: 660, 131442: 40, 311711: -800, 321144: -100}
B = {111015: 200, 121003: 100, 131711: 700, 311711: -760, 321144: -100, 321309: -40}
# Small, so that its absence is not a reason: 5 over 2.005 is 0,25 %.
C = {111015: 5, 311711: -4}
EDITIONS = {"201012": [("00001", PUBLIC), ("00002", NATIONAL), ("00003", FOREIGN)]}


def rows(month, **banks):
    names = {"a": "00001", "b": "00002", "c": "00003"}
    return [(names[name], month, *entry) for name, bank in banks.items() for entry in bank.items()]


SMALL_SYSTEM = [*rows("201101", a=A, b=B, c=C), *rows("201102", a=A, b=B), *rows("201103", a=A, b=B)]


def connector(folder, balances=SMALL_SYSTEM, editions=EDITIONS, repo_collateral=False, **more):
    data, tables = write_files(folder, balances, editions, **more)
    return BcraConnector(data, repo_collateral=repo_collateral, tables=tables)


def reasons(folder, balances, day=JANUARY, **more):
    bcra = connector(folder, balances, **more)
    with pytest.raises(MonthRejectedError) as error:
        bcra.load_month(day, day)
    assert str(error.value).split("\n") == [f"{day:%Y-%m} cannot be used", *error.value.reasons]
    assert error.value.month == f"{day:%Y-%m}"
    return list(error.value.reasons)


def test_ac_011_the_source_and_the_unit(tmp_path):
    snapshot = connector(tmp_path).load_snapshot(JANUARY, MARCH)
    assert snapshot.period_date == JANUARY
    assert (snapshot.currency, snapshot.amount_unit, snapshot.identity_tolerance) == ("ARS", 1000, 1e-06)
    assert (snapshot.source.reference, snapshot.source.retrieved_on) == (ORIGIN, date(2026, 12, 29))
    assert "balhist.txt" in snapshot.source.name
    a, b, c = snapshot.institutions
    assert [bank.institution_id for bank in (a, b, c)] == ["00001", "00002", "00003"]
    assert [bank.institution_group for bank in (a, b, c)] == ["Públicos", "Privados nacionales", "Privados extranjeros"]
    assert (a.external_assets, a.interbank_assets_total, a.equity) == (960.0, 40.0, 100.0)
    assert (b.external_assets, b.interbank_liabilities_total, b.other_liabilities) == (1000.0, 40.0, 100.0)


def test_ac_011_it_follows_the_interface(tmp_path):
    asked = inspect.signature(RegulatoryConnector.load_snapshot)
    assert inspect.signature(BcraConnector.load_snapshot) == asked
    bcra = connector(tmp_path)
    with pytest.raises(CutoffViolationError):
        bcra.load_snapshot(MARCH, FEBRUARY)
    with pytest.raises(InvalidPeriodError):
        bcra.load_snapshot(date(2011, 2, 1), MARCH)


def test_ac_011_a_month_does_not_read_the_disk(tmp_path):
    bcra = connector(tmp_path)
    shutil.rmtree(tmp_path / "data")
    assert len(bcra.load_snapshot(JANUARY, JANUARY).institutions) == 3


def test_ac_010_the_choice_has_no_default(tmp_path):
    with pytest.raises(TypeError, match="repo_collateral"):
        BcraConnector(tmp_path)


@pytest.mark.parametrize("choice", ["no", None, 0])
def test_ac_010_the_choice_is_yes_or_no(tmp_path, choice):
    with pytest.raises(TypeError, match="repo_collateral must be a bool"):
        connector(tmp_path, repo_collateral=choice)


def test_ac_010_the_choice_is_in_the_report(tmp_path):
    received = [*SMALL_SYSTEM, ("00001", "201101", 121015, 30), ("00001", "201101", 325171, -30)]
    for choice, government in [(False, 100.0), (True, 130.0)]:
        month = connector(tmp_path / str(choice), received, repo_collateral=choice).load_month(JANUARY, JANUARY)
        assert month.snapshot.institutions[0].sovereign_securities == government
        assert month.report.repo_collateral is choice


# AC-007


def test_ac_007_all_the_reasons_together(tmp_path):
    # A has private credit of -40; B has more parts than assets, because of an account of -600; C is in no edition, and
    # it has 60 more parts than assets too; and in January there was a fourth bank that is not here: 510 over
    # 300 + 400 + 90 + 510 = 1.300, and 10 over 40 + 10.
    january = [*rows("201101", a=A, b=B), ("00004", "201101", 111015, 500), ("00004", "201101", 131442, 10)]
    c = {111015: 100, 131711: 50, 180001: -60, 311711: -40}
    february = rows("201102", a=A | {131711: -40}, b=B | {180001: -600}, c=c)
    editions = {"201012": EDITIONS["201012"][:2]}
    assert reasons(tmp_path, january + february, FEBRUARY, editions=editions) == [
        "ABSENT_INSTITUTIONS: the absent banks had 39.23% of the assets, 20.00% of the loans given, "
        "0.00% of the loans taken",
        "NEGATIVE_AMOUNT 00001: private_credit is -40",
        "NO_GROUP 00003: it is not in the edition of 2010-12-31",
        "HOLDINGS_EXCEED_ASSETS 00002: by 600",
        "HOLDINGS_EXCEED_ASSETS 00003: by 60",
    ]


def test_ac_007_two_problems_of_the_same_bank(tmp_path):
    # C has credit of -10 and, without it, 200 in parts over assets of 130.
    c = {111015: 100, 131711: -10, 121003: 100, 180001: -60, 311711: -40}
    assert reasons(tmp_path, rows("201101", a=A, b=B, c=c)) == [
        "NEGATIVE_AMOUNT 00003: private_credit is -10",
        "HOLDINGS_EXCEED_ASSETS 00003: by 60",
    ]


def test_ac_007_what_follows_from_a_negative_total_is_not_another_reason(tmp_path):
    # The securities are -40: that the ones at cost, 0, are more than that is the same problem.
    c = {111015: 1000, 121112: -40, 311711: -900}
    assert reasons(tmp_path, rows("201101", a=A, b=B, c=c)) == ["NEGATIVE_AMOUNT 00003: sovereign_securities is -40"]


def test_ac_007_no_bank_is_taken_out(tmp_path):
    good = rows("201101", a=A, b=B)
    assert reasons(tmp_path, [*good, *rows("201101", c={111015: 5, 131711: -1})]) == [
        "NEGATIVE_AMOUNT 00003: private_credit is -1"
    ]


def test_ac_007_one_bank_is_not_a_system(tmp_path):
    assert reasons(tmp_path, rows("201101", b=B)) == ["TOO_FEW_INSTITUTIONS: a system has two or more"]


def test_ac_007_the_error_goes_through_another_process(tmp_path):
    bcra = connector(tmp_path, rows("201101", b=B))
    with pytest.raises(MonthRejectedError) as error:
        bcra.load_month(JANUARY, JANUARY)
    for again in (pickle.loads(pickle.dumps(error.value)), copy.copy(error.value)):
        assert (str(again), again.month, again.reasons) == (str(error.value), "2011-01", error.value.reasons)


def test_ac_012_a_bank_that_has_not_opened_yet(tmp_path):
    # 999709 is its number of branches. It is not a balance sheet of zeros, which the engine would call insolvent.
    before = [*SMALL_SYSTEM, ("00009", "201101", 999709, 3), ("00001", "201101", 999709, 80)]
    bcra = connector(tmp_path / "before", before)
    snapshot = bcra.load_snapshot(JANUARY, JANUARY)
    assert [bank.institution_id for bank in snapshot.institutions] == ["00001", "00002", "00003"]
    assert [bank.institution_id for bank in bcra.load_month(FEBRUARY, FEBRUARY).report.absent] == ["00003"]
    # And if that is all that is left of a bank, it is absent.
    after = connector(tmp_path / "after", [*SMALL_SYSTEM, ("00003", "201102", 999709, 3)])
    assert [bank.institution_id for bank in after.load_month(FEBRUARY, FEBRUARY).report.absent] == ["00003"]


@pytest.mark.parametrize(
    ("account", "amount", "present", "of_what"),
    [
        # In January B had 100 of 10.000 in assets, and then 101. And 50 of 1.000 in loans given or taken, and then 51.
        (111015, 100, 9_900, "assets"),
        (131442, 50, 950, "loans given"),
        (321309, -50, -950, "loans taken"),
    ],
)
def test_ac_014_each_weight_is_a_reason(tmp_path, account, amount, present, of_what):
    system = {111015: 9_900, 131442: 0, 321309: 0} | {account: present}
    # C has nothing, and it is there because a system has two banks or more.
    february = rows("201102", a=system, c={111015: 0})
    at_the_limit = [*rows("201101", b={account: amount}), *february]
    assert len(connector(tmp_path / "at", at_the_limit).load_month(FEBRUARY, FEBRUARY).report.absent) == 1

    over = [*rows("201101", b={account: amount + amount // abs(amount)}), *february]
    (reason,) = reasons(tmp_path / "over", over, FEBRUARY)
    assert reason.startswith("ABSENT_INSTITUTIONS")
    share = {"assets": "1.01%", "loans given": "5.09%", "loans taken": "5.09%"}[of_what]
    assert f"{share} of the {of_what}" in reason


# AC-009


def test_ac_009_a_month_that_there_is_not(tmp_path):
    old = [*rows("199805", a=A, b=B), *rows("199806", a=A, b=B), *rows("199808", a=A, b=B)]
    bcra = connector(tmp_path, old)
    assert len(bcra.load_snapshot(date(1998, 6, 30), date(1998, 6, 30)).institutions) == 2
    for day in [date(1998, 5, 31), date(1998, 7, 31), date(1998, 9, 30)]:
        with pytest.raises(NoDataError, match="there is from 1998-06-30 to 1998-08-31"):
            bcra.load_snapshot(day, date(1998, 12, 31))
    # With an earlier cutoff, nobody learns that there is an August.
    with pytest.raises(NoDataError, match="up to the cutoff, there is from 1998-06-30 to 1998-06-30"):
        bcra.load_snapshot(date(1998, 7, 31), date(1998, 7, 31))
    with pytest.raises(NoDataError, match="nothing from 1998-06-30 to the cutoff 1998-05-31"):
        bcra.load_snapshot(date(1998, 5, 31), date(1998, 5, 31))


# AC-015 and AC-020


def test_ac_020_the_report(tmp_path):
    # A has 3 more in branches, and it owes them. C reported in January.
    february = rows("201102", a=A | {111001: -3}, b=B)
    bcra = connector(tmp_path, [*rows("201101", a=A, b=B, c=C), *february], exits=[("00003", "2011-04-20")])
    report = bcra.load_month(FEBRUARY, FEBRUARY).report
    (absent,) = report.absent
    assert (absent.institution_id, absent.last_period, absent.assets) == ("00003", JANUARY, 5.0)
    # The present ones have 997 and 1.000 as they came.
    assert report.absent_share_of_assets == 5 / 2002
    assert (report.absent_share_of_loans_given, report.absent_share_of_loans_taken) == (0.0, 0.0)
    assert report.group_edition == date(2010, 12, 31)
    assert (report.interbank_gap, report.interbank_gap_flagged) == (0.0, False)
    assert [(note.institution_id, note.rule, note.amount) for note in report.adjustments] == [
        ("00001", "CASH_TO_LIABILITIES", 3.0)
    ]
    assert report.period_date == FEBRUARY


def test_ac_015_an_exit_after_the_cutoff_is_not_there(tmp_path):
    # C closed in April. In a run of March nobody knows it, and in none can it be read that it will close.
    without = connector(tmp_path / "without").load_month(MARCH, MARCH)
    later = connector(tmp_path / "later", exits=[("00003", "2011-04-20")])
    for cutoff in (MARCH, date(2011, 4, 19), date(2026, 10, 31)):
        month = later.load_month(MARCH, cutoff)
        assert month.report == without.report
        assert month.snapshot.institutions == without.snapshot.institutions
    # If it had closed in March, it would not be absent.
    closed = connector(tmp_path / "closed", exits=[("00003", "2011-03-20")])
    assert closed.load_month(MARCH, MARCH).report.absent == ()
    assert len(closed.load_month(FEBRUARY, MARCH).report.absent) == 1


def test_ac_015_the_error_does_not_say_it_either(tmp_path):
    balances = [*rows("201101", a=A, b=B, c=A), *rows("201102", a=A, b=B)]
    without = reasons(tmp_path / "without", balances, FEBRUARY)
    later = reasons(tmp_path / "later", balances, FEBRUARY, exits=[("00003", "2011-04-20")])
    assert without == later == [
        "ABSENT_INSTITUTIONS: the absent banks had 33.33% of the assets, 50.00% of the loans given, "
        "0.00% of the loans taken"
    ]


@pytest.mark.parametrize(
    ("given", "taken", "gap", "flagged"),
    [(50, 40, 0.25, False), (51, 40, 0.275, True), (30, 40, -0.25, False), (29, 40, -0.275, True), (0, 40, -1.0, True)],
)
def test_ac_020_the_gap_and_its_flag(tmp_path, given, taken, gap, flagged):
    balances = rows("201101", a=A | {131442: given}, b=B | {321309: -taken})
    report = connector(tmp_path, balances).load_month(JANUARY, JANUARY).report
    assert (report.interbank_gap, report.interbank_gap_flagged) == (gap, flagged)


def test_ec_005_nobody_took_loans(tmp_path):
    report = connector(tmp_path, rows("201101", a=A, b=C)).load_month(JANUARY, JANUARY).report
    assert (report.interbank_gap, report.interbank_gap_flagged) == (None, False)


def test_ac_017_before_december_2010(tmp_path):
    old = [*rows("201011", a=A, b=B), *rows("201012", a=A, b=B)]
    bcra = connector(tmp_path, old)
    month = bcra.load_month(date(2010, 11, 30), date(2026, 10, 31))
    assert {bank.institution_group for bank in month.snapshot.institutions} == {"Sin clasificar"}
    assert month.report.group_edition is None
    month = bcra.load_month(date(2010, 12, 31), date(2010, 12, 31))
    assert {bank.institution_group for bank in month.snapshot.institutions} == {"Públicos", "Privados nacionales"}


def test_ac_018_another_code(tmp_path):
    editions = {"201012": [("00001", PUBLIC), ("00515", FOREIGN)]}
    bcra = connector(tmp_path, rows("201101", a=A, b=B), editions, codes=[("00515", "00002")])
    assert bcra.load_snapshot(JANUARY, JANUARY).institutions[1].institution_group == "Privados extranjeros"


# AC-021


def test_ac_021_the_two_files_or_none(tmp_path):
    folder = tmp_path / "panel" / "bcra"
    bcra = connector(tmp_path, [*SMALL_SYSTEM, *rows("201104", a=A | {131711: -40}, b=B)])
    bcra.save_month(folder, FEBRUARY, MARCH)
    assert sorted(path.name for path in folder.iterdir()) == ["201102.json", "201102.report.json"]
    month = bcra.load_month(FEBRUARY, MARCH)
    assert InstitutionMarginSnapshot.from_json((folder / "201102.json").read_bytes()) == month.snapshot
    written = json.loads((folder / "201102.report.json").read_bytes())
    assert written == json.loads(month.report.to_json())
    assert written["absent"][0] == {
        "institution_id": "00003", "last_period": "2011-01-31", "assets": 5.0, "loans_given": 0.0, "loans_taken": 0.0,
    }  # fmt: skip

    april = date(2011, 4, 30)
    with pytest.raises(MonthRejectedError):
        bcra.save_month(folder, april, april)
    with pytest.raises(MonthRejectedError):
        bcra.save_month(tmp_path / "another", april, april)
    assert len(list(folder.iterdir())) == 2

    # The disk fails with the second one: what was there before stays, and there is no document without its report.
    before = {path.name: path.read_bytes() for path in folder.iterdir()}
    (folder / "201102.part").mkdir()
    with pytest.raises(OSError):
        bcra.save_month(folder, FEBRUARY, MARCH)
    assert {name: (folder / name).read_bytes() for name in before} == before
    assert not (tmp_path / "another").exists()
