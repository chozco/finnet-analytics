"""What goes with a month of the BCRA, and what can be wrong with it."""

from dataclasses import dataclass
from datetime import date
from typing import Self

from pydantic import BaseModel, ConfigDict

from finnet_analytics.contracts import InstitutionMarginSnapshot

_FROZEN = ConfigDict(strict=True, extra="forbid", frozen=True)


class Adjustment(BaseModel):
    """What was changed in the balance sheet of a bank, and by how much, in thousands of pesos.

    The rules are `NET_SECURITIES`, `CASH_TO_LIABILITIES`, `CREDIT_TO_ZERO` and `CALL_RECLASSIFIED`.
    """

    model_config = _FROZEN

    institution_id: str
    rule: str
    amount: float


class AbsentInstitution(BaseModel):
    """A bank that did not report, with what it had in its last balance sheet, in thousands of pesos."""

    model_config = _FROZEN

    institution_id: str
    last_period: date
    assets: float
    loans_given: float
    loans_taken: float


class MonthReport(BaseModel):
    """What was done to a month, and what was missing in it. It is saved next to its balance sheets."""

    model_config = _FROZEN

    period_date: date
    repo_collateral: bool
    group_edition: date | None
    absent: tuple[AbsentInstitution, ...]
    absent_share_of_assets: float
    absent_share_of_loans_given: float
    absent_share_of_loans_taken: float
    # What was given less what was taken, over what was taken. Nobody took anything: there is no gap to speak of.
    interbank_gap: float | None
    interbank_gap_flagged: bool
    adjustments: tuple[Adjustment, ...]

    def to_json(self) -> bytes:
        return self.model_dump_json(indent=2).encode()


@dataclass(frozen=True)
class BcraMonth:
    """The balance sheets of a month, as the engine reads them, and their report."""

    snapshot: InstitutionMarginSnapshot
    report: MonthReport


class SourceFileError(ValueError):
    """A file is missing, is not the one of the table, or says something that the connector does not know."""


class MonthRejectedError(ValueError):
    """The balance sheets of a month cannot be used. `reasons` has all of them, and each one starts with its code."""

    def __init__(self, month: str, reasons: tuple[str, ...]) -> None:
        super().__init__("\n".join([f"{month} cannot be used", *reasons]))
        self.month = month
        self.reasons = reasons

    def __reduce__(self) -> tuple[type[Self], tuple[str, tuple[str, ...]]]:
        # Python would build it again from the text alone, and a run in several processes would break.
        return type(self), (self.month, self.reasons)
