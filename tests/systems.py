"""Small systems whose curves were done by hand, and what the tests of the runs share."""

from dataclasses import dataclass, field
from datetime import date

from documents import FIXTURES

from finnet_analytics.contracts import (
    DepositWithdrawal,
    Everyone,
    InstitutionBalance,
    InstitutionMarginSnapshot,
    InterbankFundingCut,
    PerFractionSold,
    PrivateCreditLoss,
    SecurityHaircut,
)
from finnet_analytics.cutoff import require_period
from finnet_analytics.runners import Scenario, Settings

OCTOBER = date(2026, 10, 31)
THREE_BANKS = InstitutionMarginSnapshot.from_json((FIXTURES / "institution-margin-snapshot.example.json").read_bytes())
SETTINGS = Settings(
    seed=42, ensemble_size=20, target_density=0.04, other_liabilities_rank="pari_passu", tolerance=1e-9,
    max_iterations=10_000,
)  # fmt: skip
TWO_IMPACTS = (PerFractionSold(per_fraction_sold=0.1), PerFractionSold(per_fraction_sold=0.6))

CREDIT = Scenario(
    name="credit", growing=(PrivateCreditLoss(target=Everyone(), fraction=1.0),), exercise_central_bank_puts=None
)
HAIRCUT = Scenario(
    name="haircut",
    growing=(SecurityHaircut(fraction=1.0, include_public_sector_loans=False),),
    exercise_central_bank_puts=True,
)
WITHDRAWAL = Scenario(
    name="withdrawal",
    growing=(
        DepositWithdrawal(target=Everyone(), fraction=1.0, currency="local", reserve_release="proportional"),
    ),
    exercise_central_bank_puts=False,
)
CUT = Scenario(
    name="cut", growing=(InterbankFundingCut(target=Everyone(), fraction=1.0),), exercise_central_bank_puts=False
)


@dataclass
class OneMonth:
    """A connector that has one month, and counts how many times it is asked for."""

    snapshot: InstitutionMarginSnapshot = THREE_BANKS
    asked: list[date] = field(default_factory=list)

    def load_snapshot(self, period_date: date, cutoff_date: date) -> InstitutionMarginSnapshot:
        require_period(period_date, cutoff_date)
        self.asked.append(period_date)
        return self.snapshot


def a_bank(name: str, *, group: str = "g", **amounts: float) -> InstitutionBalance:
    """A bank with 0 in everything that is not said."""
    nothing = {field: 0.0 for field in InstitutionBalance.model_fields if not field.startswith("institution_")}
    return InstitutionBalance(institution_id=name, institution_group=group, **nothing | amounts)


def a_system(*banks: InstitutionBalance) -> InstitutionMarginSnapshot:
    return InstitutionMarginSnapshot(**dict(THREE_BANKS) | {"institutions": banks})


# U owes 20 to V and has 10 less than it owes. V has equity of 2: in the network it does not pay already before a shock,
# and if somebody else paid that loan it would fall with a loss of 2 over its credit of 40.
A4 = a_system(
    a_bank("U", external_assets=80.0, external_deposits=70.0, interbank_liabilities_total=20.0, equity=-10.0,
           private_credit=10.0),
    a_bank("V", external_assets=50.0, interbank_assets_total=20.0, external_deposits=68.0, equity=2.0,
           private_credit=40.0),
    a_bank("W", external_assets=100.0, external_deposits=80.0, equity=20.0, private_credit=50.0),
)  # fmt: skip
