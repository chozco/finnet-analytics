"""Writes made-up files with the format of the BCRA. No amount of a real bank is here."""

import csv
import hashlib
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import NamedTuple

FILES = (
    "edition,kind,archive,url,retrieved_on,archive_sha256,member,member_sha256,group_column".split(",")
)
ORIGIN = "https://example.org/balances.7z"

PUBLIC = "Bancos Públicos"
NATIONAL = "Bancos Locales de Capital Nacional"
FOREIGN = "Bancos Sucursales de Entidades Financieras del Ext"
NON_BANK = "Cajas de Crédito"


class Folders(NamedTuple):
    data: Path
    tables: Path


def write_files(
    folder: Path,
    balances: Iterable[tuple[str, str, int, int]],
    editions: Mapping[str, Iterable[tuple[str, str]]],
    exits: Iterable[tuple[str, str]] = (),
    codes: Iterable[tuple[str, str]] = (),
    group_column: int = 41,
) -> Folders:
    """The files of a source: rows of bank, month, account and amount; the words of the group of each bank in each
    edition; the exit of each bank; and the codes that change.
    """
    data, tables = folder / "data", folder / "tables"
    tables.mkdir(parents=True)
    text = "".join(f'"{bank}"\t"{month}"\t"{account}"\t{amount}\r\n' for bank, month, account, amount in balances)
    rows = [_write(data, "209912", "balances", text, "")]
    for month, banks in editions.items():
        lines = [_edition_row(bank, words, group_column) for bank, words in banks]
        rows.append(_write(data, month, "groups", "".join(lines), str(group_column)))
    _table(tables / "bcra-files.csv", FILES, rows)
    _table(tables / "bcra-exits.csv", ["institution_id", "name", "exit_date"], [(b, "x", day) for b, day in exits])
    _table(tables / "bcra-codes.csv", ["code_in_edition", "institution_id"], codes)
    return Folders(data, tables)


def _edition_row(bank: str, words: str, column: int) -> str:
    cells = ["x"] * 47
    cells[0], cells[1], cells[column - 1] = bank, 'CAÑADA "LA CUENCA" COOPERATIVA', words
    return "\t".join(f'"{cell}"' for cell in cells) + "\r\n"


def _write(data: Path, edition: str, kind: str, text: str, column: str) -> list[str]:
    archive = data / "raw" / "bcra" / f"{edition}d.7z"
    member = data / "interim" / "bcra" / edition / "Entfin" / f"{kind}.txt"
    for path, content in [(archive, f"compressed {edition}".encode()), (member, text.encode("latin-1"))]:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    sha256 = [hashlib.sha256(path.read_bytes()).hexdigest() for path in (archive, member)]
    url = ORIGIN if kind == "balances" else f"https://example.org/{edition}"
    return [edition, kind, archive.name, url, "2026-12-29", sha256[0], f"Entfin/{kind}.txt", sha256[1], column]


def _table(path: Path, header: list[str], rows: Iterable[Iterable[str]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as text:
        csv.writer(text, lineterminator="\n").writerows([header, *rows])
