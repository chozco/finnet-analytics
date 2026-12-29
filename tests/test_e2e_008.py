"""Plan 008 from end to end, only with what is public: a system that goes through a crisis, written by hand.

It writes its own files and its own future, apart from the ones of `bcra_files.py`, so that a mistake there is seen.
"""

import hashlib
import json
import random
import re
from datetime import date
from pathlib import Path

import pytest

import finnet_analytics as fa
from finnet_analytics.connectors import BcraConnector, MonthRejectedError, SourceFileError, SyntheticConnector
from finnet_analytics.contracts import InstitutionMarginSnapshot

HEADER = "edition,kind,archive,url,retrieved_on,archive_sha256,member,member_sha256,group_column\n"

# Bank, month, account and amount. In thousands of pesos.
CRISIS = """
00011 201011 111015 900   00011 201011 311711 -800
00300 201011 111015 500   00300 201011 121125 400   00300 201011 311711 -700
00011 201012 111015 900   00011 201012 131442 100   00011 201012 311711 -800
00300 201012 111015 500   00300 201012 121127 400   00300 201012 321309 -90   00300 201012 311711 -700
44077 201012 111015 6     44077 201012 145185 3
00011 201101 111015 900   00011 201101 131442 100   00011 201101 311711 -800
00300 201101 111015 500   00300 201101 125008 50    00300 201101 321309 -90   00300 201101 311711 -300
00011 201102 111015 900   00011 201102 311711 -800
44077 201102 111015 6
00011 201103 111015 900   00011 201103 311711 -800
00300 201103 111015 500   00300 201103 220003 -20   00300 201103 311711 -300
00448 201103 111015 700   00448 201103 151003 90
"""
EDITIONS = {
    "201012": {"00011": "Bancos Públicos", "00300": "Bancos Locales de Capital Nacional", "44077": "Cajas de Crédito"},
    "201103": {
        "00011": "BANCOS PÚBLICOS",
        "00300": "Bancos Locales de Capital Extranjero",
        "00515": "Compañías Financieras de Capital Nacional",
    },
    "201112": {"00011": "Cajas de Crédito", "00300": "Cajas de Crédito", "00515": "Bancos Públicos"},
}
EXITS = {"44077": "2011-03-15"}


def write(folder, crisis=CRISIS, editions=EDITIONS, exits=EXITS):
    """The files of a source, one by one."""
    words = crisis.split()
    rows = zip(*[iter(words)] * 4, strict=True)
    files = {"202610": "".join(f'"{bank}"\t"{month}"\t"{account}"\t{x}\r\n' for bank, month, account, x in rows)}
    for month, banks in editions.items():
        cells = '\t"x"' * 38
        files[month] = "".join(f'"{bank}"\t"EL "BANCO""{cells}\t"{text}"\t"x"\r\n' for bank, text in banks.items())
    table = HEADER
    for edition, text in files.items():
        kind, column = ("balances", "") if edition == "202610" else ("groups", 41)
        raw, member = folder / "raw/bcra" / f"{edition}d.7z", folder / "interim/bcra" / edition / "inside.txt"
        for path, content in [(raw, edition.encode()), (member, text.encode("latin-1"))]:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        marks = [hashlib.sha256(path.read_bytes()).hexdigest() for path in (raw, member)]
        table += f"{edition},{kind},{raw.name},https://example.org,2026-12-29,{marks[0]},inside.txt,{marks[1]},{column}\n"
    (folder / "bcra-files.csv").write_text(table, encoding="utf-8")
    exits_text = "".join(f"{bank},{day}\n" for bank, day in exits.items())
    (folder / "bcra-exits.csv").write_text("institution_id,exit_date\n" + exits_text, encoding="utf-8")
    (folder / "bcra-codes.csv").write_text("code_in_edition,institution_id\n00515,00448\n", encoding="utf-8")
    return folder


def opened(folder, repo_collateral=False, **changes):
    write(folder, **changes)
    return BcraConnector(folder, repo_collateral=repo_collateral, tables=folder)


NOVEMBER, DECEMBER = date(2010, 11, 30), date(2010, 12, 31)
JANUARY, FEBRUARY, MARCH = date(2011, 1, 31), date(2011, 2, 28), date(2011, 3, 31)


def test_the_crisis_month_by_month(tmp_path):
    bcra = opened(tmp_path)

    # AC-017 and AC-004: before the first edition, and with an account of before 2011.
    november = bcra.load_month(NOVEMBER, MARCH)
    assert {bank.institution_group for bank in november.snapshot.institutions} == {"Sin clasificar"}
    assert november.snapshot.institutions[1].sovereign_securities == 400

    # AC-005, AC-016 and AC-020: 100 given over 90 taken is 11 %.
    december = bcra.load_month(DECEMBER, MARCH)
    assert [bank.institution_group for bank in december.snapshot.institutions] == [
        "Públicos", "Privados nacionales", "No bancarias",
    ]  # fmt: skip
    small = december.snapshot.institutions[2]
    assert (small.central_bank_securities, small.external_assets, small.equity) == (0, 9, 9)
    assert december.report.interbank_gap == pytest.approx(10 / 90)

    # AC-012 to AC-015: the small one is not there. 9 over 900 + 100 + 500 + 50 + 9. It closed in March: in a run of
    # January it is not known, and in one of April it had not closed yet by January.
    january = bcra.load_month(JANUARY, JANUARY)
    (absent,) = january.report.absent
    assert (absent.institution_id, absent.last_period) == ("44077", DECEMBER)
    assert january.report.absent_share_of_assets == 9 / 1559
    assert bcra.load_month(JANUARY, date(2011, 4, 30)) == january

    # AC-014: in February the one that had taken every loan is not there.
    with pytest.raises(MonthRejectedError, match=r"37.77% of the assets, 0.00% of the loans given, 100.00% of the"):
        bcra.load_month(FEBRUARY, FEBRUARY)

    # AC-006, AC-016, AC-018 and EC-005: somebody opens, somebody changes, and a debt of 20 goes to the other side.
    march = bcra.load_month(MARCH, MARCH)
    assert march.report.absent == ()
    assert march.report.group_edition == MARCH
    assert [(bank.institution_id, bank.institution_group) for bank in march.snapshot.institutions] == [
        ("00011", "Públicos"), ("00300", "Privados extranjeros"), ("00448", "No bancarias"),
    ]  # fmt: skip
    assert march.snapshot.institutions[1].other_liabilities == 20
    assert march.snapshot.institutions[2].private_credit == 90
    assert [(note.rule, note.amount) for note in march.report.adjustments] == [("CASH_TO_LIABILITIES", 20)]
    assert (march.report.interbank_gap, march.report.interbank_gap_flagged) == (None, False)


def test_ac_010_the_two_ways(tmp_path):
    without, with_them = opened(tmp_path / "no"), opened(tmp_path / "yes", repo_collateral=True)
    amounts = [bcra.load_snapshot(JANUARY, JANUARY).institutions[1] for bcra in (without, with_them)]
    assert [bank.sovereign_securities for bank in amounts] == [0, 50]
    assert [bank.external_assets for bank in amounts] == [550, 550]


def test_ac_009_out_of_the_source(tmp_path):
    bcra = opened(tmp_path)
    for day in (date(1998, 5, 31), date(2011, 4, 30)):
        with pytest.raises(fa.NoDataError, match="from 2010-11-30 to 2011-03-31"):
            bcra.load_snapshot(day, date(2026, 10, 31))
    with pytest.raises(fa.CutoffViolationError):
        bcra.load_snapshot(MARCH, FEBRUARY)


def test_ac_008_one_byte(tmp_path):
    write(tmp_path)
    for path in [path for path in tmp_path.rglob("*") if path.is_file() and path.suffix != ".csv"]:
        before = path.read_bytes()
        path.write_bytes(before + b" ")
        with pytest.raises(SourceFileError, match="is not the file of the table"):
            BcraConnector(tmp_path, repo_collateral=False, tables=tmp_path)
        path.write_bytes(before)
    BcraConnector(tmp_path, repo_collateral=False, tables=tmp_path)


def test_ac_019_the_group_is_never_guessed(tmp_path):
    march = EDITIONS["201103"]
    missing = {bank: text for bank, text in march.items() if bank != "00515"}
    without = opened(tmp_path / "missing", editions=EDITIONS | {"201103": missing})
    with pytest.raises(MonthRejectedError, match="NO_GROUP 00448"):
        without.load_snapshot(MARCH, MARCH)
    unknown = opened(tmp_path / "unknown", editions=EDITIONS | {"201103": march | {"00300": "Bancos Digitales"}})
    with pytest.raises(SourceFileError, match="Bancos Digitales"):
        unknown.load_snapshot(MARCH, MARCH)
    # In January that edition does not exist.
    assert len(unknown.load_snapshot(JANUARY, JANUARY).institutions) == 2


def test_ac_021_saved_and_read(tmp_path):
    bcra = opened(tmp_path / "source")
    bcra.save_month(tmp_path / "panel", MARCH, MARCH)
    with pytest.raises(MonthRejectedError):
        bcra.save_month(tmp_path / "panel", FEBRUARY, MARCH)
    assert {path.name for path in (tmp_path / "panel").iterdir()} == {"201103.json", "201103.report.json"}
    read = InstitutionMarginSnapshot.from_json((tmp_path / "panel/201103.json").read_bytes())
    assert read == bcra.load_snapshot(MARCH, MARCH)
    assert json.loads((tmp_path / "panel/201103.report.json").read_bytes())["group_edition"] == "2011-03-31"


def another_future(seed):
    """January, with everything after it written again: more banks, other groups and other exits."""
    rng = random.Random(seed)
    banks = [f"{number:05d}" for number in rng.sample(range(500, 9000), k=9)] + ["44077", "00011"]
    later = [f"{bank} 2011{rng.randint(2, 12):02d} 121003 {rng.randint(-99, 10**9)}" for bank in banks]
    return {
        "crisis": CRISIS.partition("00011 201102")[0] + " ".join(later),
        "editions": {"201012": EDITIONS["201012"], "201102": {"00011": "?"}},
        "exits": {"44077": f"2011-02-{rng.randint(1, 28):02d}", "00300": "2011-02-01"} if seed % 2 else {},
    }


def test_ac_022_another_future(tmp_path):
    january = opened(tmp_path / "before").load_month(JANUARY, JANUARY)
    for seed in range(20):
        other = opened(tmp_path / str(seed), **another_future(seed)).load_month(JANUARY, JANUARY)
        assert other.report == january.report
        assert other.snapshot.institutions == january.snapshot.institutions


def test_ac_023_a_leak_that_this_future_shows(tmp_path):
    class HowManyMonths(BcraConnector):
        def load_month(self, period_date, cutoff_date):
            return super().load_month(period_date, cutoff_date), len(self._months)

    found = set()
    for seed in range(5):
        write(tmp_path / str(seed), **another_future(seed))
        leaky = HowManyMonths(tmp_path / str(seed), repo_collateral=False, tables=tmp_path / str(seed))
        found.add(leaky.load_month(JANUARY, JANUARY)[1])
    assert len(found) > 1


@pytest.mark.parametrize(
    ("account", "amount", "field"),
    [("131711", -4, "private_credit"), ("321309", 4, "interbank_liabilities_total"), ("131442", -4, "interbank_assets")],
)
def test_ac_006_and_ac_007_around_the_limits(tmp_path, account, amount, field):
    # With 8.010 of assets and 1.510 of equity, 4 is small for the first and not for the second: 3,775 is the limit.
    def system(changed):
        return f"""00011 201101 111015 8000 00011 201101 161003 10 00011 201101 311711 -6500 00011 201101 {account} {changed}
        00300 201101 111015 500 00300 201101 311711 -300"""

    three = amount * 3 // 4
    month = opened(tmp_path / "small", crisis=system(three)).load_month(JANUARY, JANUARY)
    assert [note.amount for note in month.report.adjustments] == [3]
    large = opened(tmp_path / "large", crisis=system(amount))
    with pytest.raises(MonthRejectedError, match=f"NEGATIVE_AMOUNT 00011: {field}.* is -4"):
        large.load_month(JANUARY, JANUARY)


def test_ac_011_where_it_comes_from(tmp_path):
    snapshot = opened(tmp_path).load_snapshot(MARCH, MARCH)
    assert snapshot.source.sha256 == hashlib.sha256((tmp_path / "raw/bcra/202610d.7z").read_bytes()).hexdigest()
    assert (snapshot.source.retrieved_on, snapshot.currency, snapshot.amount_unit) == (date(2026, 12, 29), "ARS", 1000)


def test_ac_001_to_ac_003_a_document_that_does_not_close(tmp_path):
    opened(tmp_path / "source").save_month(tmp_path, MARCH, MARCH)
    document = json.loads((tmp_path / "201103.json").read_bytes())
    document["institutions"][0]["equity"] += 1
    document["institutions"][2]["liquid_assets"] += 1
    data = json.dumps(document).encode()
    with pytest.raises(ValueError, match=r"(?s)IDENTITY_MISMATCH 00011.*HOLDINGS_EXCEED_ASSETS 00448"):
        InstitutionMarginSnapshot.from_json(data)


def test_ac_024_without_any_file():
    month = SyntheticConnector(seed=3, institutions=12).load_snapshot(MARCH, MARCH)
    assert InstitutionMarginSnapshot.from_json(month.to_json()) == month


def test_the_first_example_of_the_readme():
    text = (Path(__file__).parents[1] / "README.md").read_text(encoding="utf-8")
    names = {}
    exec(re.search(r"```python\n(.*?)```", text, re.DOTALL).group(1), names)
    assert len(names["snapshot"].institutions) == 20
