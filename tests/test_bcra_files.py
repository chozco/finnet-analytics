"""The files of the BCRA: they are the ones of the table, and they are read as they are written."""

import csv
import hashlib
import tomllib
from datetime import date
from pathlib import Path

import pytest
from bcra_files import FOREIGN, NATIONAL, NON_BANK, ORIGIN, PUBLIC, write_files

from finnet_analytics.connectors.bcra import SourceFileError
from finnet_analytics.connectors.bcra.files import TABLES, _read_sources

ROOT = Path(__file__).parents[1]
BALANCES = [("00007", "201102", 111015, 25), ("00007", "201102", 311711, -25), ("44090", "202402", 121003, 3)]


def test_ac_008_the_sources_are_read(tmp_path):
    folders = write_files(
        tmp_path,
        BALANCES,
        {"201012": [("00007", PUBLIC), ("00515", FOREIGN)], "201112": [("00007", NATIONAL)]},
        exits=[("44090", "2024-06-03")],
        codes=[("00515", "00131")],
    )
    sources = _read_sources(*folders)
    assert sources.balances.rows() == [
        ("00007", date(2011, 2, 28), 111015, 25),
        ("00007", date(2011, 2, 28), 311711, -25),
        ("44090", date(2024, 2, 29), 121003, 3),
    ]
    assert sources.editions.rows() == [
        (date(2010, 12, 31), "00007", PUBLIC),
        (date(2010, 12, 31), "00131", FOREIGN),
        (date(2011, 12, 31), "00007", NATIONAL),
    ]
    assert sources.exits.rows() == [(date(2024, 6, 3), "44090")]
    assert sources.origin.reference == ORIGIN
    assert sources.origin.retrieved_on == date(2026, 12, 29)
    assert sources.origin.sha256 == hashlib.sha256(b"compressed 209912").hexdigest()


FILES = [
    "raw/bcra/209912d.7z",
    "interim/bcra/209912/Entfin/balances.txt",
    "raw/bcra/201012d.7z",
    "interim/bcra/201012/Entfin/groups.txt",
]


@pytest.mark.parametrize("file", FILES)
def test_ac_008_another_file_is_an_error(tmp_path, file):
    data, tables = write_files(tmp_path, BALANCES, {"201012": [("00007", PUBLIC)]})
    path = data / file
    original = path.read_bytes()

    path.write_bytes(original[:-1] + bytes([original[-1] ^ 1]))
    with pytest.raises(SourceFileError, match="is not the file of the table") as error:
        _read_sources(data, tables)
    assert str(path) in str(error.value)

    path.unlink()
    with pytest.raises(SourceFileError, match="is missing") as error:
        _read_sources(data, tables)
    assert str(path) in str(error.value)

    path.write_bytes(original)
    assert _read_sources(data, tables).balances.height == 3


def test_ec_006_quotation_marks_and_accents(tmp_path):
    # The maker writes a name with quotation marks and an ñ in every row.
    folders = write_files(tmp_path, BALANCES, {"201012": [("65203", NON_BANK)]}, group_column=40)
    assert "CAÑADA".encode("latin-1") in (folders.data / FILES[3]).read_bytes()
    assert _read_sources(*folders).editions.rows() == [(date(2010, 12, 31), "65203", NON_BANK)]


def test_ec_007_the_rows_of_groups_are_left_out(tmp_path):
    folders = write_files(tmp_path, BALANCES, {"201012": [("AA110", PUBLIC), ("00007", PUBLIC), ("A1000", "")]})
    assert _read_sources(*folders).editions["institution_id"].to_list() == ["00007"]


def test_ac_008_a_row_without_the_column_of_the_group(tmp_path):
    folders = write_files(tmp_path, BALANCES, {"201012": [("00007", PUBLIC)]}, group_column=47)
    table = folders.tables / "bcra-files.csv"
    table.write_text(table.read_text(encoding="utf-8").replace(",47\n", ",48\n"), encoding="utf-8")
    with pytest.raises(SourceFileError, match="a row of 47 columns, and the group is in the 48"):
        _read_sources(*folders)


# The fingerprints of the tables of the logbook, in `knowledge/Connectors/`.
FROM_THE_LOGBOOK = {
    "bcra-codes.csv": "a0335b214d69cf9f0781292e9e16858afb06f62880588561b712ff5ffa5b2fb2",
    "bcra-exits.csv": "08bab8ccdee8cac9fe7b9942877654e2123d1062ed85846fecff94afdbf47dd5",
    "bcra-files.csv": "8ad6e6e6f981fcc0de263de599c13be297ed70bca61b929b75ca5cfe8601c82b",
}


def test_ac_008_the_tables_are_those_of_the_logbook():
    found = {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in TABLES.iterdir()}
    assert found == FROM_THE_LOGBOOK


def test_ac_008_the_tables_are_in_the_wheel():
    manifest = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    patterns = manifest["tool"]["setuptools"]["package-data"]["finnet_analytics.connectors.bcra"]
    assert {path for pattern in patterns for path in TABLES.parent.glob(pattern)} == set(TABLES.iterdir())


def test_ac_008_the_tables_say_what_they_should():
    def read(name):
        with (TABLES / name).open(encoding="utf-8", newline="") as text:
            return list(csv.DictReader(text))

    files = read("bcra-files.csv")
    assert [file["edition"] for file in files if file["kind"] == "balances"] == ["202610"]
    december = {f"{year}12" for year in range(2010, 2026)}
    opened = {"201210", "201308", "201606", "201804", "201809", "201909", "202001", "202009", "202101"}
    assert {file["edition"] for file in files if file["kind"] == "groups"} == december | opened
    exits = read("bcra-exits.csv")
    assert len({row["institution_id"] for row in exits}) == len(exits) == 93
    assert [(row["code_in_edition"], row["institution_id"]) for row in read("bcra-codes.csv")] == [("00515", "00131")]
