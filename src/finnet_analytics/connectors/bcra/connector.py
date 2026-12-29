"""The connector of the BCRA: it cuts the three sources at a date, and builds one month with what is left."""

from datetime import date
from pathlib import Path

import polars as pl

from finnet_analytics.connectors.bcra import accounts
from finnet_analytics.connectors.bcra.absences import _LIMITS, _absent, _shares
from finnet_analytics.connectors.bcra.balances import _Balance, _balances, _belongs
from finnet_analytics.connectors.bcra.files import TABLES, _read_sources
from finnet_analytics.connectors.bcra.groups import _groups
from finnet_analytics.connectors.bcra.report import BcraMonth, MonthRejectedError, MonthReport
from finnet_analytics.connectors.groups import UNCLASSIFIED
from finnet_analytics.contracts import InstitutionBalance, InstitutionMarginSnapshot
from finnet_analytics.contracts.snapshot import problems_of_a_bank
from finnet_analytics.cutoff import NoDataError, require_period

# The accounts of the call are the same since then.
_FIRST_MONTH = date(1998, 6, 30)

# A month with a larger gap between what was given and what was taken runs, with a flag (ADR-Connectors-0001).
_LARGEST_GAP = 0.25

# In thousands of pesos. The amounts are whole numbers: it is for whoever reads them as decimals.
_TOLERANCE = 1e-06


class BcraConnector:
    """The balance sheets of the BCRA, from June 1998 on, one month at a time.

    `data` has the files, in `raw/bcra/` and `interim/bcra/`. `repo_collateral` says if the securities that a bank
    received in repos are counted as its own: until 2017 the results are reported in both ways.

    Raises:
        SourceFileError: a file is missing, or is not the one of the table.
    """

    def __init__(self, data: Path, *, repo_collateral: bool, tables: Path = TABLES) -> None:
        if type(repo_collateral) is not bool:
            raise TypeError(f"repo_collateral must be a bool, not {type(repo_collateral).__name__}")
        sources = _read_sources(data, tables)
        balances = sources.balances.filter(pl.col("period_date") >= _FIRST_MONTH)
        # A bank that is about to open comes with one row, its number of branches. It has not reported a balance sheet.
        of_the_balance = _belongs(accounts.ASSETS) | _belongs(accounts.LIABILITIES)
        with_a_balance = balances.filter(of_the_balance).select("period_date", "institution_id").unique()
        balances = balances.join(with_a_balance, on=["period_date", "institution_id"], how="semi")
        self._repo_collateral = repo_collateral
        self._origin = sources.origin
        self._editions = sources.editions
        self._exits = sources.exits
        self._months = {month: rows for (month,), rows in balances.partition_by("period_date", as_dict=True).items()}
        amount = pl.col("amount")
        # As they came, without adjusting: the last balance of an absent bank does not have to be a valid one.
        self._totals = balances.group_by("period_date", "institution_id").agg(
            assets=amount.filter(_belongs(accounts.ASSETS)).sum(),
            loans_given=amount.filter(_belongs(accounts.LOANS_GIVEN)).sum(),
            loans_taken=-amount.filter(_belongs(accounts.LOANS_TAKEN)).sum(),
        )

    def load_snapshot(self, period_date: date, cutoff_date: date) -> InstitutionMarginSnapshot:
        """The balance sheets of a month. It is the `snapshot` of `load_month`, with the same errors."""
        return self.load_month(period_date, cutoff_date).snapshot

    def load_month(self, period_date: date, cutoff_date: date) -> BcraMonth:
        """The balance sheets of the month that ends on `period_date`, and its report, in a run at `cutoff_date`.

        Raises:
            InvalidPeriodError, CutoffViolationError: those of `require_period`.
            NoDataError: the BCRA has nothing of that month, or it is before June 1998.
            MonthRejectedError: the month cannot be used. It says every reason, and takes no bank out.
        """
        require_period(period_date, cutoff_date)
        # The three sources are cut here, and nothing below sees what is after. An exit after the cutoff is not known.
        totals = self._totals.filter(pl.col("period_date") <= cutoff_date)
        editions = self._editions.filter(pl.col("period_date") <= cutoff_date)
        exits = self._exits.filter(pl.col("exit_date") <= cutoff_date)

        present = totals.filter(pl.col("period_date") == period_date)
        if present.is_empty():
            raise NoDataError(_what_there_is(totals, period_date, cutoff_date))
        absent = _absent(totals, exits, period_date)
        shares = _shares(absent, present)
        edition, groups = _groups(editions, period_date)
        banks = _balances(self._months[period_date], repo_collateral=self._repo_collateral)

        reasons = _too_many_absent(shares)
        reasons += [reason for bank in banks for reason in bank.reasons]
        if edition is None:
            groups = {bank.institution_id: UNCLASSIFIED for bank in banks}
        reasons += [
            f"NO_GROUP {bank.institution_id}: it is not in the edition of {edition}"
            for bank in banks
            if bank.institution_id not in groups
        ]
        reasons += [
            f"{code} {bank.institution_id}: {what}"
            for bank in banks
            for code, what in problems_of_a_bank(bank.amounts, tolerance=_TOLERANCE)
        ]
        if len(banks) < 2:
            reasons.append("TOO_FEW_INSTITUTIONS: a system has two or more")
        if reasons:
            raise MonthRejectedError(f"{period_date:%Y-%m}", tuple(reasons))
        snapshot = self._document(period_date, banks, groups)

        given = sum(bank.interbank_assets_total for bank in snapshot.institutions)
        taken = sum(bank.interbank_liabilities_total for bank in snapshot.institutions)
        gap = (given - taken) / taken if taken else None
        report = MonthReport(
            period_date=period_date,
            repo_collateral=self._repo_collateral,
            group_edition=edition,
            absent=tuple(absent),
            absent_share_of_assets=shares["assets"],
            absent_share_of_loans_given=shares["loans_given"],
            absent_share_of_loans_taken=shares["loans_taken"],
            interbank_gap=gap,
            interbank_gap_flagged=gap is not None and abs(gap) > _LARGEST_GAP,
            adjustments=tuple(note for bank in banks for note in bank.adjustments),
        )
        return BcraMonth(snapshot, report)

    def save_month(self, folder: Path, period_date: date, cutoff_date: date) -> None:
        """Writes `AAAAMM.json`, which the engine reads, and `AAAAMM.report.json`. A rejected month writes nothing.

        The names do not say `repo_collateral`, and only the report does: use a folder for each of the two ways. The
        report has amounts of banks by their code, so the folder is better one that git ignores.
        """
        month = self.load_month(period_date, cutoff_date)
        folder.mkdir(parents=True, exist_ok=True)
        written = {
            folder / f"{period_date:%Y%m}.report.json": month.report.to_json(),
            folder / f"{period_date:%Y%m}.json": month.snapshot.to_json(),
        }
        # First both with another name: if one cannot be written, there is no document without its report.
        for path, content in written.items():
            path.with_suffix(".part").write_bytes(content)
        for path in written:
            path.with_suffix(".part").replace(path)

    def _document(
        self, period_date: date, banks: list[_Balance], groups: dict[str, str]
    ) -> InstitutionMarginSnapshot:
        return InstitutionMarginSnapshot(
            schema_version="1.1",
            period_date=period_date,
            currency="ARS",
            amount_unit=1000,
            identity_tolerance=_TOLERANCE,
            source=self._origin,
            institutions=tuple(
                InstitutionBalance(
                    institution_id=bank.institution_id,
                    institution_group=groups[bank.institution_id],
                    **{name: float(amount) for name, amount in bank.amounts.items()},
                )
                for bank in banks
            ),
        )


def _too_many_absent(shares: dict[str, float]) -> list[str]:
    if all(shares[name] <= limit for name, limit in _LIMITS.items()):
        return []
    said = ", ".join(f"{share:.2%} of the {name.replace('_', ' ')}" for name, share in shares.items())
    return [f"ABSENT_INSTITUTIONS: the absent banks had {said}"]


def _what_there_is(totals: pl.DataFrame, period_date: date, cutoff_date: date) -> str:
    """It says nothing of the months after the cutoff, not even that there are."""
    if totals.is_empty():
        return f"the BCRA has nothing from {_FIRST_MONTH} to the cutoff {cutoff_date}"
    first, last = totals["period_date"].min(), totals["period_date"].max()
    return f"the BCRA has nothing of {period_date}: up to the cutoff, there is from {first} to {last}"
