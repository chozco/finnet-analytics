"""Balance sheets made up from a seed, to try the package without the files of any regulator."""

import hashlib
import random
from datetime import date

from finnet_analytics.connectors.groups import GROUPS
from finnet_analytics.contracts import InstitutionBalance, InstitutionMarginSnapshot, SnapshotSource
from finnet_analytics.cutoff import require_period

# Three in each group, which is what the summary of the engine needs to publish one.
_FEWEST = 3 * len(GROUPS)


class SyntheticConnector:
    """A system that does not exist. The same seed and the same month always give the same balance sheets.

    It is not a model of a banking system: each month is drawn on its own, and none follows from the one before.
    """

    def __init__(self, *, seed: int, institutions: int) -> None:
        if institutions < _FEWEST:
            raise ValueError(f"institutions must be {_FEWEST} or more: it is {institutions}")
        self._seed = seed
        self._institutions = institutions

    def load_snapshot(self, period_date: date, cutoff_date: date) -> InstitutionMarginSnapshot:
        """The balance sheets of a month. As in every connector, one after the cutoff is a `CutoffViolationError`."""
        require_period(period_date, cutoff_date)
        # A generator for each month: with only one, asking for another month first would change this one.
        recipe = f"finnet-analytics synthetic, seed {self._seed}, {self._institutions} institutions, {period_date}"
        rng = random.Random(recipe)
        # Four that lend, four that borrow, and so on: every group has some of each.
        banks = [_bank(rng, borrows=index // len(GROUPS) % 2 == 1) for index in range(self._institutions)]
        _lend_what_was_borrowed(banks)
        return InstitutionMarginSnapshot(
            schema_version="1.1",
            period_date=period_date,
            currency="ARS",
            amount_unit=1000,
            identity_tolerance=1e-06,
            source=SnapshotSource(
                name="synthetic",
                reference=recipe,
                retrieved_on=period_date,
                sha256=hashlib.sha256(recipe.encode()).hexdigest(),
            ),
            institutions=tuple(
                InstitutionBalance(
                    institution_id=f"S{index:04d}",
                    institution_group=GROUPS[index % len(GROUPS)],
                    **{name: float(amount) for name, amount in _closed(rng, bank).items()},
                )
                for index, bank in enumerate(banks)
            ),
        )


def _part(rng: random.Random, total: int, low: float, high: float) -> int:
    return int(total * rng.uniform(low, high))


def _bank(rng: random.Random, *, borrows: bool) -> dict[str, int]:
    """The assets of a bank, and what it borrowed. Every part fits in its total because of the shares."""
    assets = int(rng.lognormvariate(18, 1.2)) + 1_000_000
    cash = _part(rng, assets, 0.10, 0.30)
    government = _part(rng, assets, 0.05, 0.15)
    pesos_in_reserve = _part(rng, cash, 0.3, 0.5)
    dollars_in_cash = _part(rng, cash, 0.1, 0.4)
    dollars_in_reserve = _part(rng, dollars_in_cash, 0.2, 0.9)
    return {
        "external_assets": assets,
        "interbank_liabilities_total": _part(rng, assets, 0.01, 0.05) if borrows else 0,
        "liquid_assets": cash,
        "sovereign_securities": government,
        "central_bank_securities": _part(rng, assets, 0.0, 0.1),
        "private_credit": _part(rng, assets, 0.2, 0.4),
        "public_sector_loans": _part(rng, assets, 0.0, 0.04),
        "central_bank_reserves": pesos_in_reserve + dollars_in_reserve,
        "foreign_currency_liquid_assets": dollars_in_cash,
        "foreign_currency_central_bank_reserves": dollars_in_reserve,
        "sovereign_securities_at_cost": _part(rng, government, 0.0, 0.8),
        "central_bank_puts": _part(rng, government, 0.0, 0.5),
    }


def _lend_what_was_borrowed(banks: list[dict[str, int]]) -> None:
    """Whoever does not borrow lends, by size. The last one gives what the rounding left."""
    left = sum(bank["interbank_liabilities_total"] for bank in banks)
    lenders = [bank for bank in banks if not bank["interbank_liabilities_total"]]
    size = sum(bank["external_assets"] for bank in lenders)
    borrowed = left
    for bank in banks:
        bank["interbank_assets_total"] = 0
    for bank in lenders[:-1]:
        bank["interbank_assets_total"] = borrowed * bank["external_assets"] // size
        left -= bank["interbank_assets_total"]
    lenders[-1]["interbank_assets_total"] = left


def _closed(rng: random.Random, bank: dict[str, int]) -> dict[str, int]:
    """The same bank with its equity and its deposits, so that the balance sheet closes."""
    equity = _part(rng, bank["external_assets"], 0.06, 0.15)
    owed = bank["external_assets"] + bank["interbank_assets_total"] - bank["interbank_liabilities_total"] - equity
    deposits = _part(rng, owed, 0.7, 0.9)
    return bank | {
        "equity": equity,
        "external_deposits": deposits,
        "other_liabilities": owed - deposits,
        "foreign_currency_deposits": _part(rng, deposits, 0.1, 0.3),
    }
