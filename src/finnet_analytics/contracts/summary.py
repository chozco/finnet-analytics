"""`EnsembleContagionSummary` 1.1: what the engine answers, for the system and by group. No institution is in it.

The canonical copy is the JSON Schema of the logbook, in `contracts/`, and its text says what each figure is.
"""

from typing import Annotated, Literal, Self

from pydantic import BaseModel, Field, model_validator

from finnet_analytics.contracts._shape import (
    SHAPE,
    Amount,
    AtLeastOne,
    Count,
    Day,
    Finite,
    Ratio,
    Sha256,
    Text,
    _Document,
    broken_rule,
)
from finnet_analytics.contracts.spec import StressSpec

_Fall = Annotated[float, Field(ge=-1, le=0, allow_inf_nan=False)]
_Flag = Literal[
    "ensemble_below_1000",
    "interbank_gap_above_25_percent",
    "unconverged_replicas",
    "failed_replicas",
    "insolvent_before_shock",
    "institutions_below_floor",
]


class _Part(BaseModel):
    model_config = SHAPE


class Band(_Part):
    """Three numbers over the networks: the 95 % band and its median. It is not a confidence interval."""

    p02_5: Amount
    median: Amount
    p97_5: Amount

    @model_validator(mode="after")
    def _is_in_order(self) -> Self:
        if not self.p02_5 <= self.median <= self.p97_5:
            raise broken_rule(["a band is in order: p02_5, median and p97_5"])
        return self


class RatioBand(Band):
    p02_5: Ratio
    median: Ratio
    p97_5: Ratio


class PriceBand(Band):
    """A change of price: it falls, or it stays."""

    p02_5: _Fall
    median: _Fall
    p97_5: _Fall


class RunSnapshot(_Part):
    """Which balance sheets were run."""

    period_date: Day
    sha256: Sha256


class Replicas(_Part):
    requested: AtLeastOne
    completed: AtLeastOne
    failed: Count

    @model_validator(mode="after")
    def _adds_up(self) -> Self:
        if self.completed + self.failed != self.requested:
            raise broken_rule(["the networks completed and failed are not the ones requested"])
        return self


class NetworkShape(_Part):
    active_institutions: Count
    density: RatioBand
    reciprocity: Band
    replicas_at_minimum_density: Count
    interbank_gap_ratio: Finite | None


class DirectLoss(_Part):
    """What does not depend on the network."""

    insolvent_before_shock: Count
    initial_loss_ratio: Ratio


class Liquidity(_Part):
    fire_sale_loss_ratio: RatioBand
    fire_sale_loss_ratio_at_book: RatioBand
    fraction_sold: RatioBand
    price_change: PriceBand
    puts_exercised_ratio: RatioBand
    institutions_short_of_cash: Band
    funding_cut_unpaid_ratio: RatioBand


class Contagion(_Part):
    """What the network adds."""

    debtrank_ratio: RatioBand
    defaults: Band
    any_default_share: Ratio
    unpaid_interbank_ratio: RatioBand


class GroupSummary(_Part):
    institution_group: Text
    institutions: AtLeastOne
    initial_loss_ratio: Ratio
    fire_sale_loss_ratio: RatioBand
    debtrank_ratio: RatioBand
    defaults: Band


class Convergence(_Part):
    unconverged_replicas: Count
    max_error_vs_total: Amount
    max_error_vs_own_margin: Amount
    institutions_below_floor: Count
    max_residual: Amount


class EnsembleContagionSummary(_Document):
    """The result of one run, with the run itself: with it and the balance sheets, it can be repeated."""

    schema_version: Literal["1.1"]
    engine_version: Annotated[str, Field(pattern=r"^[0-9]+\.[0-9]+\.[0-9]+(-[0-9A-Za-z.]+)?$")]
    debtrank_version: Literal["bardoscia_2015"]
    snapshot: RunSnapshot
    spec: StressSpec
    replicas: Replicas
    network: NetworkShape
    direct: DirectLoss
    liquidity: Liquidity
    contagion: Contagion
    groups: Annotated[tuple[GroupSummary, ...], Field(min_length=1)]
    convergence: Convergence
    flags: tuple[_Flag, ...]

    @model_validator(mode="after")
    def _says_each_flag_once(self) -> Self:
        if len(set(self.flags)) != len(self.flags):
            raise broken_rule(["flags: one is repeated"])
        return self
