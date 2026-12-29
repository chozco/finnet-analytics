"""`InstitutionMarginSnapshot` 1.1: the balance sheets of a whole system at the end of one month.

The canonical copy is the JSON Schema of the logbook, in `contracts/`. These types check its shape: the fields, their
types and their signs. **They do not check yet the seven rules between fields**, such as the balance identity: those
arrive with the first connector.
"""

import re
from calendar import monthrange
from datetime import date
from typing import Annotated, Literal, Self

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, ValidationInfo, field_validator

# An error says which field is wrong, and not the amount that a bank had there.
# A bank is checked again when it goes into a document, because `model_copy` checks nothing.
_SHAPE = ConfigDict(
    strict=True, extra="forbid", frozen=True, hide_input_in_errors=True, revalidate_instances="always"
)


def _day_as_written(value: object, info: ValidationInfo) -> object:
    """In a document, a date is YYYY-MM-DD. pydantic alone also takes "0", as seconds since 1970."""
    if info.mode != "json" or not isinstance(value, str):
        return value
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        raise ValueError("a date is written YYYY-MM-DD")
    return date.fromisoformat(value)


_Text = Annotated[str, Field(min_length=1)]
_Finite = Annotated[float, Field(allow_inf_nan=False)]
_Day = Annotated[date, BeforeValidator(_day_as_written)]
_Amount = Annotated[float, Field(ge=0, allow_inf_nan=False)]


class SnapshotSource(BaseModel):
    """Where the balance sheets came from, so that the same bytes can be found again."""

    model_config = _SHAPE

    name: _Text
    reference: _Text
    retrieved_on: _Day
    sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class InstitutionBalance(BaseModel):
    """The balance sheet of one institution, in the unit of its document. Only `equity` can be negative."""

    model_config = _SHAPE

    institution_id: _Text
    institution_group: _Text
    external_assets: _Amount
    interbank_assets_total: _Amount
    external_deposits: _Amount
    other_liabilities: _Amount
    interbank_liabilities_total: _Amount
    equity: _Finite
    liquid_assets: _Amount
    sovereign_securities: _Amount
    central_bank_securities: _Amount
    private_credit: _Amount
    public_sector_loans: _Amount
    central_bank_reserves: _Amount
    foreign_currency_liquid_assets: _Amount
    foreign_currency_central_bank_reserves: _Amount
    foreign_currency_deposits: _Amount
    sovereign_securities_at_cost: _Amount
    central_bank_puts: _Amount


class InstitutionMarginSnapshot(BaseModel):
    """The balance sheets of every institution of a system at `period_date`, the last day of a month.

    To change something, build another one: `model_copy` does not check what it is given.
    """

    model_config = _SHAPE

    schema_version: Literal["1.1"]
    period_date: _Day
    currency: Annotated[str, Field(pattern=r"^[A-Z]{3}$")]
    amount_unit: Annotated[int, Field(ge=1)]
    identity_tolerance: _Amount
    source: SnapshotSource
    # A tuple: a list could still be changed inside a frozen type.
    institutions: Annotated[tuple[InstitutionBalance, ...], Field(min_length=2)]

    @field_validator("period_date")
    @classmethod
    def _is_the_end_of_a_month(cls, day: date) -> date:
        if day.day != monthrange(day.year, day.month)[1]:
            raise ValueError(f"{day} is not the last day of its month")
        return day

    @classmethod
    def from_json(cls, data: bytes) -> Self:
        """Reads one document. A `pydantic.ValidationError` says every field that is wrong."""
        return cls.model_validate_json(data)

    def to_json(self) -> bytes:
        """Writes the document in UTF-8, as the engine reads it."""
        return self.model_dump_json().encode()
