"""Writes made-up files with the format of the BCRA. No amount of a real bank is here."""

import csv
import hashlib
import random
from calendar import monthrange
from collections.abc import Iterable, Mapping
from datetime import date, timedelta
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


# A made-up source, and the same one with another future. It is what the look-ahead test compares.

MONTHS = [f"{year}{month:02d}" for year, months in [(2010, (9, 13)), (2011, (1, 13))] for month in range(*months)]
WORDS = [PUBLIC, NATIONAL, FOREIGN, NON_BANK]


# What happens in the last month of a draw. Most of them come out, and the rest are rejected for each of the reasons.
KINDS = ["comes out"] * 6 + ["ABSENT_INSTITUTIONS", "NEGATIVE_AMOUNT", "HOLDINGS_EXCEED_ASSETS", "NO_GROUP", "nothing"]


class Source(NamedTuple):
    balances: list[tuple[str, str, int, int]]
    editions: dict[str, list[tuple[str, str]]]
    exits: list[tuple[str, str]]


def draw_source(seed: int) -> tuple[Source, date, str]:
    """Sixteen months of six banks, a cutoff that leaves months after it, and what happens in the last one closed.

    `00004` stops reporting before the cutoff, and in half of the draws it closes after it. `00005` opens in April 2011,
    between two Decembers, and it is in the edition of that month.
    """
    rng = random.Random(seed)
    last = rng.randrange(5, len(MONTHS) - 1)
    cutoff = _month_end(MONTHS[last]) + timedelta(days=rng.choice([0, 0, 10]))
    stops = rng.randrange(1, last)
    opens = MONTHS.index("201104")
    kind = rng.choice(KINDS)
    there = {bank: MONTHS for bank in range(4)} | {4: MONTHS[:stops], 5: MONTHS[opens:]}
    # The one that stops is small, and nobody misses it, or as large as the others.
    small = {5} if kind == "ABSENT_INSTITUTIONS" else {4, 5}
    balances = [
        row for bank, months in there.items() for month in months for row in _bank(rng, bank, month, bank in small)
    ]
    wrong = {"NEGATIVE_AMOUNT": (131711, -(10**7)), "HOLDINGS_EXCEED_ASSETS": (180001, -(10**6))}
    if kind in wrong:
        balances = [row for row in balances if row[:3] != ("00002", MONTHS[last], 131711) or kind != "NEGATIVE_AMOUNT"]
        balances.append(("00002", MONTHS[last], *wrong[kind]))
    if kind == "nothing":
        balances = [row for row in balances if row[1] != MONTHS[last]]
    rng.shuffle(balances)
    editions = {
        # The first one is always public, so that a scenario may hit that group.
        month: [(f"0000{bank}", rng.choice(WORDS) if bank else PUBLIC) for bank in banks]
        # `00001` disappears from the editions, or `00004` does as soon as it stops reporting.
        for month, banks in {
            "201012": range(5),
            "201104": [0, 1, 2, 3, 5, *([4] if stops > opens else [])],
            "201112": [0, 1, 2, 3, 5],
        }.items()
    }
    if kind == "NO_GROUP":
        editions = {month: [row for row in banks if row[0] != "00001"] for month, banks in editions.items()}
    # Closed after the cutoff, before it, or not in the table. The large one closes later, or it would not be absent.
    first_day_after = (cutoff - date(2010, 9, 30)).days + 1
    after = first_day_after + rng.randrange(200)
    days = after if kind == "ABSENT_INSTITUTIONS" else rng.choice([after, after, rng.randrange(first_day_after), None])
    exits = [] if days is None else [("00004", str(date(2010, 9, 30) + timedelta(days=days)))]
    return Source(balances, editions, exits), cutoff, kind


def _bank(rng: random.Random, bank: int, month: str, small: bool) -> list[tuple[str, str, int, int]]:
    """A balance sheet that closes. The absence of a small one is not a reason to reject a month."""
    size = rng.randint(900, 1100) * (1 if small else 1000)
    lends = bank < 2
    # The branches are now and then in debt, and there is an adjustment to write down.
    branches = rng.choice([0, 0, -1])
    return [
        (f"0000{bank}", month, account, amount)
        for account, amount in [
            (111015, 100 * size),
            (121003, 80 * size),
            (131711, 700 * size),
            (131442, 20 * size if lends else 0),
            (220001, branches * size),
            (311711, -650 * size),
            (321144, -120 * size),
            (321309, 0 if lends or bank > 3 else -20 * size),
        ]
        if amount
    ]


def alter_the_future_of(source: Source, cutoff_date: date, seed: int) -> Source:
    """The same three sources up to the cutoff, in the same order, and any other thing after it."""
    rng = random.Random(f"future {seed}")
    # From time to time there is nothing later: somebody could notice that the cutoff is the last month.
    nothing_later = rng.random() < 0.2

    def is_later(month: str) -> bool:
        return _month_end(month) > cutoff_date

    balances = []
    for bank, month, account, amount in source.balances:
        if not is_later(month):
            balances.append((bank, month, account, amount))
        elif not nothing_later and rng.random() < 0.7:
            balances.append((bank, month, account, rng.choice([amount, 0, -amount, amount * 10**4])))
    editions = {month: banks for month, banks in source.editions.items() if not is_later(month)}
    exits = [(bank, day) for bank, day in source.exits if date.fromisoformat(day) <= cutoff_date]
    if nothing_later:
        return Source(balances, editions, exits)

    # The one that was absent reports again, another one opens, and there are months that were not there.
    later = [month for month in [*MONTHS, "201201", "201506"] if is_later(month)]
    balances = [row for row in balances if row[0] != "00004" or not is_later(row[1])]
    balances += _bank(rng, 4, rng.choice(later), small=True)
    balances.append(("99999", rng.choice(later), 111015, 7))
    for month in rng.sample(later, k=min(2, len(later))):
        words = [*WORDS, "Words that nobody knows"]
        editions[month] = [(f"0000{bank}", rng.choice(words)) for bank in rng.sample(range(6), k=4)]
    for bank in rng.sample(range(6), k=rng.randint(0, 3)):
        if f"0000{bank}" not in dict(exits):
            exits.append((f"0000{bank}", str(cutoff_date + timedelta(days=rng.randint(1, 900)))))
    return Source(balances, editions, exits)


def _month_end(month: str) -> date:
    year, number = int(month[:4]), int(month[4:])
    return date(year, number, monthrange(year, number)[1])
