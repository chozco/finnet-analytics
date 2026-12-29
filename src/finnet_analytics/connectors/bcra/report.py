"""What goes with a month of the BCRA, and what can be wrong with it."""

from datetime import date

from pydantic import BaseModel, ConfigDict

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


class SourceFileError(ValueError):
    """A file is missing, is not the one of the table, or says something that the connector does not know."""


class MonthRejectedError(ValueError):
    """The balance sheets of a month cannot be used. `reasons` has all of them, and each one starts with its code."""

    def __init__(self, month: str, reasons: tuple[str, ...]) -> None:
        super().__init__("\n".join([f"{month} cannot be used", *reasons]))
        self.month = month
        self.reasons = reasons
