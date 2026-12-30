"""Reads the three sources of the BCRA, after checking that every file is the one of the table."""

import csv
import hashlib
from calendar import monthrange
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import polars as pl

from finnet_analytics.connectors.bcra.report import SourceFileError
from finnet_analytics.contracts import SnapshotSource

# Reference CSV tables shipped inside the package (`bcra-codes.csv`, `bcra-exits.csv`, `bcra-files.csv`).
TABLES = Path(__file__).parent / "tables"


@dataclass(frozen=True)
class _Sources:
    """The three sources whole. Whoever uses them cuts them at a date first."""

    balances: pl.DataFrame  # institution_id, period_date, account, amount
    editions: pl.DataFrame  # period_date, institution_id, description
    exits: pl.DataFrame  # exit_date, institution_id
    origin: SnapshotSource


def _read_sources(data: Path, tables: Path) -> _Sources:
    """Reads `raw/bcra/` and `interim/bcra/`, inside `data`. No amount is read until every file was checked."""
    files = _rows(tables / "bcra-files.csv")
    for file in files:
        _check(data / "raw" / "bcra" / file["archive"], file["archive_sha256"])
        _check(_member(data, file), file["member_sha256"])

    (balances,) = (file for file in files if file["kind"] == "balances")
    code = {row["code_in_edition"]: row["institution_id"] for row in _rows(tables / "bcra-codes.csv")}
    editions = [
        (_month_end(file["edition"]), code.get(bank, bank), description)
        for file in files
        if file["kind"] == "groups"
        for bank, description in _banks_of(_member(data, file), int(file["group_column"]))
    ]
    exits = [(date.fromisoformat(row["exit_date"]), row["institution_id"]) for row in _rows(tables / "bcra-exits.csv")]
    return _Sources(
        balances=_balances(_member(data, balances)),
        editions=pl.DataFrame(
            editions,
            schema={"period_date": pl.Date, "institution_id": pl.String, "description": pl.String},
            orient="row",
        ),
        exits=pl.DataFrame(exits, schema={"exit_date": pl.Date, "institution_id": pl.String}, orient="row"),
        origin=SnapshotSource(
            name="BCRA, Información de Entidades Financieras, balhist.txt",
            reference=balances["url"],
            retrieved_on=date.fromisoformat(balances["retrieved_on"]),
            sha256=balances["archive_sha256"],
        ),
    )


def _must_be_there(path: Path) -> None:
    if not path.is_file():
        raise SourceFileError(f"{path} is missing")


def _rows(table: Path) -> list[dict[str, str]]:
    _must_be_there(table)
    with table.open(encoding="utf-8", newline="") as text:
        return list(csv.DictReader(text))


def _member(data: Path, file: dict[str, str]) -> Path:
    """What was taken out of a compressed file, under the folder of its edition."""
    return data / "interim" / "bcra" / file["edition"] / file["member"]


def _check(path: Path, sha256: str) -> None:
    _must_be_there(path)
    with path.open("rb") as content:
        found = hashlib.file_digest(content, "sha256").hexdigest()
    if found != sha256:
        raise SourceFileError(f"{path} is not the file of the table: its SHA-256 is {found}")


def _balances(path: Path) -> pl.DataFrame:
    """Every account of every bank and month. An asset is positive, and a liability negative.

    An empty cell or a repeated row would come out as another figure, and the balance sheet would still close: the
    equity is what is left. The fingerprint only says that the file is the one of the table.
    """
    # The code of a bank is text: `00007` is not 7.
    columns = {"institution_id": pl.String, "month": pl.String, "account": pl.Int32, "amount": pl.Int64}
    period_date = pl.col("month").str.to_date("%Y%m").dt.month_end().alias("period_date")
    try:
        table = pl.read_csv(
            path, separator="\t", has_header=False, new_columns=list(columns), schema_overrides=list(columns.values())
        ).select("institution_id", period_date, "account", "amount")
    except pl.exceptions.PolarsError as error:
        raise SourceFileError(f"{path} cannot be read: {error}") from error
    if empty := sum(table.null_count().row(0)) + (table["institution_id"] == "").sum():
        raise SourceFileError(f"{path} has empty cells: {empty}")
    if repeated := table.height - table.select("institution_id", "period_date", "account").unique().height:
        raise SourceFileError(f"{path} has the same account of a bank and month more than once: {repeated}")
    return table


def _banks_of(path: Path, column: int) -> Iterator[tuple[str, str]]:
    """The code of each bank of an edition, and the words of the BCRA for its group.

    A name may have quotation marks inside, and nobody escapes them: `"CAJA "CUENCA" LIMITADA"`. So the line is separated
    by its tabs, and not read as CSV.
    """
    for line in path.read_bytes().decode("latin-1").split("\n"):
        cells = [cell.removeprefix('"').removesuffix('"').strip() for cell in line.rstrip("\r").split("\t")]
        # The rows whose code starts with `A` are groups, and not banks.
        if cells == [""] or cells[0].startswith("A"):
            continue
        if len(cells) < column:
            raise SourceFileError(f"{path} has a row of {len(cells)} columns, and the group is in the {column}")
        yield cells[0], cells[column - 1]


def _month_end(month: str) -> date:
    year, number = int(month[:4]), int(month[4:])
    return date(year, number, monthrange(year, number)[1])
