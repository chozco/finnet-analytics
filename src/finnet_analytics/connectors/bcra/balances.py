"""From the accounts of a month to the amounts of the contract, with the adjustments of ADR-Connectors-0002.

Every amount is a whole number of thousands of pesos until the end, so nothing is lost in the sums.
"""

from dataclasses import dataclass, field
from functools import reduce
from operator import or_

import polars as pl

from finnet_analytics.connectors.bcra import accounts
from finnet_analytics.connectors.bcra.accounts import Accounts
from finnet_analytics.connectors.bcra.report import Adjustment

# A liability comes with a negative sign. These are the ones that are turned around.
_LIABILITIES = {
    "liabilities": accounts.LIABILITIES,
    "deposits": accounts.DEPOSITS,
    "foreign_currency_deposits": accounts.FOREIGN_CURRENCY_DEPOSITS,
    "loans_taken": accounts.LOANS_TAKEN,
}
_ASSETS = {
    "assets": accounts.ASSETS,
    "loans_given": accounts.LOANS_GIVEN,
    "pesos_in_reserve": accounts.PESOS_IN_RESERVE,
    "other_pesos": accounts.OTHER_PESOS,
    "dollars_in_reserve": accounts.DOLLARS_IN_RESERVE,
    "other_dollars": accounts.OTHER_DOLLARS,
    "branches_abroad": accounts.BRANCHES_ABROAD,
    "government": accounts.GOVERNMENT_SECURITIES,
    "subtracted_from_government": accounts.SUBTRACTED_FROM_GOVERNMENT,
    "central_bank": accounts.CENTRAL_BANK_SECURITIES,
    "government_in_repos": accounts.GOVERNMENT_IN_REPOS,
    "central_bank_in_repos": accounts.CENTRAL_BANK_IN_REPOS,
    "repos_with_the_central_bank": accounts.REPOS_WITH_THE_CENTRAL_BANK,
    "government_at_cost": accounts.GOVERNMENT_AT_COST,
    "private_credit": accounts.PRIVATE_CREDIT,
    "public_sector_loans": accounts.PUBLIC_SECTOR_LOANS,
    "central_bank_puts": accounts.CENTRAL_BANK_PUTS,
}


@dataclass
class _Balance:
    """One bank: its amounts, with the names of the contract, and what was done to get there."""

    institution_id: str
    amounts: dict[str, int] = field(default_factory=dict)
    adjustments: list[Adjustment] = field(default_factory=list)

    def note(self, rule: str, amount: int) -> None:
        self.adjustments.append(Adjustment(institution_id=self.institution_id, rule=rule, amount=float(amount)))

    @property
    def reasons(self) -> list[str]:
        """What is negative after every adjustment. The contract only lets the equity be."""
        return [
            f"NEGATIVE_AMOUNT {self.institution_id}: {name} is {amount}"
            for name, amount in self.amounts.items()
            if amount < 0 and name != "equity"
        ]


def _balances(month: pl.DataFrame, *, repo_collateral: bool) -> list[_Balance]:
    """The balance of each bank of a month, ordered by its code."""
    sums = month.group_by("institution_id").agg(_sums()).sort("institution_id")
    return [_balance(row, repo_collateral) for row in sums.iter_rows(named=True)]


def _sums() -> list[pl.Expr]:
    added = [pl.col("amount").filter(_belongs(which)).sum().alias(name) for name, which in _ASSETS.items()]
    turned = [(-pl.col("amount").filter(_belongs(which)).sum()).alias(name) for name, which in _LIABILITIES.items()]
    return added + turned


def _belongs(which: Accounts) -> pl.Expr:
    def starts_with(codes: tuple[int, ...]) -> pl.Expr:
        by_length: dict[int, list[int]] = {}
        for code in codes:
            by_length.setdefault(len(str(code)), []).append(code)
        # An account has six digits.
        return reduce(or_, [(pl.col("account") // 10 ** (6 - n)).is_in(same) for n, same in by_length.items()])

    return starts_with(which.starts) & ~starts_with(which.without) if which.without else starts_with(which.starts)


def _balance(row: dict[str, int], repo_collateral: bool) -> _Balance:
    bank = _Balance(str(row["institution_id"]))
    equity = row["assets"] - row["liabilities"]
    other_liabilities = row["liabilities"] - row["deposits"] - row["loans_taken"]

    government = row["government"] + (row["government_in_repos"] if repo_collateral else 0)
    central_bank = row["central_bank"] + (row["central_bank_in_repos"] if repo_collateral else 0)
    government += row["subtracted_from_government"]
    if government < 0:
        # What does not fit in the government goes against the central bank, as far as it goes.
        netted = min(-government, max(central_bank, 0))
        government, central_bank = government + netted, central_bank - netted
        if netted:
            bank.note("NET_SECURITIES", netted)

    # A negative group is a debt with somebody: it goes to the other side, and the assets grow by the same.
    in_debt = {
        name: -row[name]
        for name in ("pesos_in_reserve", "other_pesos", "dollars_in_reserve", "other_dollars", "branches_abroad")
        if row[name] < 0
    }
    for amount in in_debt.values():
        bank.note("CASH_TO_LIABILITIES", amount)
    assets = row["assets"] + sum(in_debt.values())
    other_liabilities += sum(in_debt.values())
    pesos_in_reserve = max(row["pesos_in_reserve"], 0)
    dollars_in_reserve = max(row["dollars_in_reserve"], 0)
    dollars = dollars_in_reserve + max(row["other_dollars"], 0)
    cash = pesos_in_reserve + max(row["other_pesos"], 0) + dollars

    private_credit = row["private_credit"]
    if private_credit < 0 and _is_small(private_credit, row["assets"], equity):
        bank.note("CREDIT_TO_ZERO", -private_credit)
        private_credit = 0

    given, taken = row["loans_given"], row["loans_taken"]
    if taken < 0 and _is_small(taken, assets, equity):
        bank.note("CALL_RECLASSIFIED", -taken)
        assets, taken = assets - taken, 0
    if given < 0 and _is_small(given, assets, equity):
        bank.note("CALL_RECLASSIFIED", -given)
        assets, other_liabilities, given = assets - given, other_liabilities - given, 0

    bank.amounts = {
        "external_assets": assets - given,
        "interbank_assets_total": given,
        "external_deposits": row["deposits"],
        "other_liabilities": other_liabilities,
        "interbank_liabilities_total": taken,
        "equity": equity,
        "liquid_assets": cash,
        "sovereign_securities": government,
        "central_bank_securities": central_bank + row["repos_with_the_central_bank"],
        "private_credit": private_credit,
        "public_sector_loans": row["public_sector_loans"],
        "central_bank_reserves": pesos_in_reserve + dollars_in_reserve,
        "foreign_currency_liquid_assets": dollars,
        "foreign_currency_central_bank_reserves": dollars_in_reserve,
        "foreign_currency_deposits": row["foreign_currency_deposits"],
        "sovereign_securities_at_cost": min(row["government_at_cost"], max(government, 0)),
        "central_bank_puts": row["central_bank_puts"],
    }
    return bank


def _is_small(negative: int, assets: int, equity: int) -> bool:
    """Within the two limits of ADR-Connectors-0002: 0.05 % of the assets and 0.25 % of the equity."""
    return -negative * 2000 <= assets and -negative * 400 <= equity
