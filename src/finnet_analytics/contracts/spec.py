"""`StressSpec` 1.1: everything that defines a run, except the balance sheets.

The canonical copy is the JSON Schema of the logbook, in `contracts/`. These types reject what it rejects, also when
what is wrong is two fields together. What needs the balance sheets, such as a group that is not there, the engine says.
"""

from typing import Annotated, Any, Literal, Self

from pydantic import BaseModel, Discriminator, Field, Tag, ValidationInfo, model_validator

from finnet_analytics.contracts._shape import (
    SHAPE,
    AtLeastOne,
    Day,
    Positive,
    Ratio,
    Share,
    Text,
    _Document,
    broken_rule,
)


class _Part(BaseModel):
    model_config = SHAPE

    @model_validator(mode="before")
    @classmethod
    def _says_what_it_is(cls, value: Any, info: ValidationInfo) -> Any:
        """In Python the class already says it, and its name has a default. In a document it has to be written."""
        if info.mode == "json" and isinstance(value, dict):
            for name, field in cls.model_fields.items():
                if not field.is_required() and name not in value:
                    raise ValueError(f"{name} is missing")
        return value


# Who gets a shock


class Everyone(_Part):
    scope: Literal["all"] = "all"


class OneGroup(_Part):
    scope: Literal["group"] = "group"
    institution_group: Text


class OneInstitution(_Part):
    scope: Literal["institution"] = "institution"
    institution_id: Text


Target = Annotated[Everyone | OneGroup | OneInstitution, Field(discriminator="scope")]


# The six shocks


class ExternalAssetLoss(_Part):
    """A share of the external assets is lost."""

    type: Literal["external_asset_loss"] = "external_asset_loss"
    target: Target
    fraction: Share


class ExternalAssetAmountLoss(_Part):
    """The same shock, as an amount and for one institution. In the unit of the balance sheets."""

    type: Literal["external_asset_loss"] = "external_asset_loss"
    target: OneInstitution
    amount: Positive


class PrivateCreditLoss(_Part):
    """A share of the private credit is not paid back."""

    type: Literal["private_credit_loss"] = "private_credit_loss"
    target: Target
    fraction: Share


class SecurityHaircut(_Part):
    """Public debt is worth less, for everybody who holds it."""

    type: Literal["security_haircut"] = "security_haircut"
    fraction: Share
    include_public_sector_loans: bool


class CentralBankHaircut(_Part):
    """The debt of the central bank is worth less, repos included. What is left is still cash."""

    type: Literal["central_bank_haircut"] = "central_bank_haircut"
    fraction: Share


class DepositWithdrawal(_Part):
    """A share of the deposits leaves. It has to be paid, and it may force a sale."""

    type: Literal["deposit_withdrawal"] = "deposit_withdrawal"
    target: Target
    fraction: Share
    currency: Literal["local", "foreign", "all"]
    reserve_release: Literal["proportional", "full"]


class InterbankFundingCut(_Part):
    """A share of the interbank loans is not renewed. Whoever borrowed has to pay it back."""

    type: Literal["interbank_funding_cut"] = "interbank_funding_cut"
    target: Target
    fraction: Share


def _which_shock(value: Any) -> str | None:
    """The type of a shock, and whether it is an amount: the only one that has two forms."""
    is_document = isinstance(value, dict)
    kind = value.get("type") if is_document else getattr(value, "type", None)
    has_amount = "amount" in value if is_document else hasattr(value, "amount")
    return f"{kind} with an amount" if has_amount and kind == "external_asset_loss" else kind


Shock = Annotated[
    Annotated[ExternalAssetLoss, Tag("external_asset_loss")]
    | Annotated[ExternalAssetAmountLoss, Tag("external_asset_loss with an amount")]
    | Annotated[PrivateCreditLoss, Tag("private_credit_loss")]
    | Annotated[SecurityHaircut, Tag("security_haircut")]
    | Annotated[CentralBankHaircut, Tag("central_bank_haircut")]
    | Annotated[DepositWithdrawal, Tag("deposit_withdrawal")]
    | Annotated[InterbankFundingCut, Tag("interbank_funding_cut")],
    Discriminator(_which_shock),
]


# Which networks, and how much a price falls


class Sparse(_Part):
    """Many networks with few links. The density counts only the ones between active banks, and 0 asks for the fewest."""

    method: Literal["sparse"] = "sparse"
    target_density: Ratio


class Dense(_Part):
    """The network where everybody lends to everybody. There is only one."""

    method: Literal["dense"] = "dense"


Network = Annotated[Sparse | Dense, Field(discriminator="method")]


class PerFractionSold(_Part):
    """If everything were sold, the price would fall by this."""

    per_fraction_sold: Ratio


class PerUsdSold(_Part):
    """How much the price falls for each dollar sold, and how many units of the currency a dollar costs."""

    per_usd_sold: Positive
    exchange_rate: Positive


PriceImpact = PerFractionSold | PerUsdSold


class StressSpec(_Document):
    """A run. With the same balance sheets and the same version of the engine, it always gives the same."""

    schema_version: Literal["1.1"]
    snapshot_date: Day
    seed: Annotated[int, Field(ge=0, le=2**64 - 1)]
    ensemble_size: AtLeastOne
    network: Network
    other_liabilities_rank: Literal["pari_passu", "senior"]
    shocks: tuple[Shock, ...]
    price_impact: PriceImpact | None
    exercise_central_bank_puts: bool | None
    tolerance: Annotated[float, Field(gt=0, le=1e-6)]
    max_iterations: AtLeastOne

    @model_validator(mode="after")
    def _follows_the_rules(self) -> Self:
        problems = []
        with_a_price = SecurityHaircut | DepositWithdrawal | InterbankFundingCut
        uses_a_price = any(isinstance(shock, with_a_price) for shock in self.shocks)
        for name in ("price_impact", "exercise_central_bank_puts"):
            is_there = getattr(self, name) is not None
            if uses_a_price and not is_there:
                problems.append(f"{name}: a shock needs it, and it is empty")
            if is_there and not uses_a_price:
                problems.append(f"{name}: no shock uses it, and it has to be empty")
        if isinstance(self.network, Dense) and self.ensemble_size != 1:
            problems.append(f"ensemble_size: there is one dense network, and not {self.ensemble_size}")
        if problems:
            raise broken_rule(problems)
        return self
