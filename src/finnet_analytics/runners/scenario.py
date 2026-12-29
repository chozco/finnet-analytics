"""A scenario, which says what grows and what does not, and the settings of its runs. They have no date."""

from collections.abc import Sequence
from typing import Annotated, Literal, Self

from pydantic import BaseModel, Field, model_validator

from finnet_analytics.contracts import (
    DepositWithdrawal,
    ExternalAssetAmountLoss,
    ExternalAssetLoss,
    InterbankFundingCut,
    PriceImpact,
    SecurityHaircut,
    Shock,
)
from finnet_analytics.contracts._shape import SHAPE, AtLeastOne, Ratio, Text, broken_rule


class Scenario(BaseModel):
    """What happens to a system, at any size.

    The shocks of `growing` are written as they are at size 1, and the size multiplies them. The ones of `fixed` are the
    same at every size. `exercise_central_bank_puts` is needed if a shock uses the price of public debt, and is empty if
    none does.
    """

    model_config = SHAPE

    name: Text
    growing: Annotated[tuple[Shock, ...], Field(min_length=1)]
    fixed: tuple[Shock, ...] = ()
    exercise_central_bank_puts: bool | None

    @model_validator(mode="after")
    def _says_what_it_needs(self) -> Self:
        if self.uses_a_price and self.exercise_central_bank_puts is None:
            raise broken_rule(["exercise_central_bank_puts: a shock uses the price of public debt, and it is empty"])
        if not self.uses_a_price and self.exercise_central_bank_puts is not None:
            raise broken_rule(["exercise_central_bank_puts: no shock uses the price of public debt"])
        return self

    def at(self, size: float) -> tuple[Shock, ...]:
        """The shocks of a run at that size."""
        return (*(_multiplied(shock, size) for shock in self.growing), *self.fixed)

    @property
    def may_force_a_sale(self) -> bool:
        """Deposits or interbank loans have to be paid back. Who does not have enough cash sells."""
        return self._has(DepositWithdrawal, InterbankFundingCut)

    @property
    def uses_a_price(self) -> bool:
        """The contract asks for a price impact, also if nobody sells."""
        return self.may_force_a_sale or self._has(SecurityHaircut)

    @property
    def cuts_interbank_funding(self) -> bool:
        """What is sold depends on who lent to whom, so the losses of each channel cannot be added."""
        return self._has(InterbankFundingCut)

    @property
    def why_not_without_network(self) -> str | None:
        """Which shock does not let the scenario be run without network. Nothing, if it can be."""
        if self.cuts_interbank_funding:
            return "without network there is no interbank funding to cut"
        if self._has(ExternalAssetLoss, ExternalAssetAmountLoss):
            return "without network the interbank loans are external assets, and external_asset_loss would hit them"
        return None

    def _has(self, *kinds: type) -> bool:
        return any(isinstance(shock, kinds) for shock in (*self.growing, *self.fixed))


class Settings(BaseModel):
    """What every run of a curve shares. Nothing has a default: what the program chose would look like a decision."""

    model_config = SHAPE

    seed: Annotated[int, Field(ge=0, le=2**64 - 1)]
    ensemble_size: AtLeastOne
    target_density: Ratio
    other_liabilities_rank: Literal["pari_passu", "senior"]
    tolerance: Annotated[float, Field(gt=0, le=1e-6)]
    max_iterations: AtLeastOne


def _multiplied(shock: Shock, size: float) -> Shock:
    name = "amount" if isinstance(shock, ExternalAssetAmountLoss) else "fraction"
    # Built again, and not copied: `model_copy` checks nothing.
    return type(shock)(**dict(shock) | {name: getattr(shock, name) * size})


def _checked_sizes(sizes: Sequence[float]) -> tuple[float, ...]:
    sizes = tuple(sizes)
    if not sizes:
        raise ValueError("sizes is empty: a curve needs one or more")
    numbers = [isinstance(size, int | float) and not isinstance(size, bool) for size in sizes]
    if wrong := [size for size, is_number in zip(sizes, numbers, strict=True) if not (is_number and 0 < size <= 1)]:
        raise ValueError(f"a size is a number above 0 and up to 1, and not {wrong[0]!r}")
    if any(size >= following for size, following in zip(sizes, sizes[1:], strict=False)):
        raise ValueError("the sizes go from the smallest to the largest, without repeating")
    return tuple(float(size) for size in sizes)


def _checked_impacts(scenario: Scenario, impacts: Sequence[PriceImpact]) -> tuple[PriceImpact | None, ...]:
    """The impacts of a curve, or an empty one if the scenario does not use the price."""
    impacts = tuple(impacts)
    # A dictionary with the same fields would run, and it could change afterwards.
    if wrong := [impact for impact in impacts if not isinstance(impact, PriceImpact)]:
        raise ValueError(f"a price impact is a PerFractionSold or a PerUsdSold, and not {wrong[0]!r}")
    if not scenario.uses_a_price:
        if impacts:
            raise ValueError(f"{scenario.name} does not use the price of public debt: it takes no price impact")
        return (None,)
    fewest = 2 if scenario.may_force_a_sale else 1
    if len(impacts) < fewest:
        why = "it may force a sale, and nobody measured how much the price falls" if fewest == 2 else "it uses a price"
        raise ValueError(f"{scenario.name} needs {fewest} price impacts or more, and has {len(impacts)}: {why}")
    if any(impact in impacts[:place] for place, impact in enumerate(impacts)):
        raise ValueError("a price impact is repeated")
    return impacts
