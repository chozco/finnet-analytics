"""`InstitutionMarginSnapshot` 1.1: the balance sheets of a whole system at the end of one month.

The canonical copy is the JSON Schema of the logbook, in `contracts/`, and its text. These types check both: the shape,
which is the fields, their types and their signs; and the rules between fields, such as the balance identity.
"""

import re
import sys
from calendar import monthrange
from collections import Counter
from collections.abc import Iterator, Mapping
from datetime import date
from typing import Annotated, Literal, Self

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    ValidationInfo,
    field_validator,
    model_validator,
)
from pydantic_core import PydanticCustomError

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


def _rounding(size: float) -> float:
    """What adding a few amounts of this size may lose. It is the allowance of `finnet-core`."""
    return 8 * sys.float_info.epsilon * abs(size)


def problems_of_a_bank(amounts: Mapping[str, float], *, tolerance: float) -> list[tuple[str, str]]:
    """The rules of the contract that look at one institution: 1, 2, 5, 6 and 7. Each problem is its code and what it is.

    It is apart from the types so that a connector can say everything that is wrong with a bank that is not valid. A
    total below 0 is a problem of its own, and nothing is compared with it.
    """
    holdings = (
        amounts["liquid_assets"]
        + amounts["sovereign_securities"]
        + amounts["central_bank_securities"]
        + amounts["private_credit"]
        + amounts["public_sector_loans"]
    )
    dollars_in_reserve = amounts["foreign_currency_central_bank_reserves"]
    dollars_in_cash = amounts["foreign_currency_liquid_assets"]
    # The dollars at the central bank are in both amounts, and count once.
    cash = (amounts["central_bank_reserves"] - dollars_in_reserve) + dollars_in_cash
    parts = [
        ("HOLDINGS_EXCEED_ASSETS", "by", holdings, amounts["external_assets"]),
        *(
            ("PART_EXCEEDS_TOTAL", f"{name} by", part, total)
            for name, part, total in [
                ("foreign_currency_deposits", amounts["foreign_currency_deposits"], amounts["external_deposits"]),
                (
                    "sovereign_securities_at_cost",
                    amounts["sovereign_securities_at_cost"],
                    amounts["sovereign_securities"],
                ),
                (
                    "foreign_currency_central_bank_reserves",
                    dollars_in_reserve,
                    min(amounts["central_bank_reserves"], dollars_in_cash),
                ),
                ("liquid_assets", cash, amounts["liquid_assets"]),
            ]
        ),
    ]
    problems = [
        (code, f"{what} {part - total}")
        for code, what, part, total in parts
        if total >= 0 and part > total + _rounding(total)
    ]

    assets = amounts["external_assets"] + amounts["interbank_assets_total"]
    liabilities = (
        amounts["external_deposits"] + amounts["other_liabilities"] + amounts["interbank_liabilities_total"]
    )
    gap = assets - liabilities - amounts["equity"]
    if abs(gap) > tolerance + _rounding(assets + liabilities + abs(amounts["equity"])):
        problems.append(("IDENTITY_MISMATCH", f"assets and liabilities differ by {gap}"))
    return problems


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

    A document that breaks a rule of the contract is not built. The error has one line for each problem, and each line
    starts with the code of the contract: `IDENTITY_MISMATCH`, `HOLDINGS_EXCEED_ASSETS`, `PART_EXCEEDS_TOTAL` or
    `DUPLICATE_INSTITUTION`.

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

    @model_validator(mode="after")
    def _follows_the_rules(self) -> Self:
        if problems := list(self._problems()):
            raise PydanticCustomError("contract_rule", "{problems}", {"problems": "\n".join(problems)})
        return self

    def _problems(self) -> Iterator[str]:
        for bank, times in Counter(bank.institution_id for bank in self.institutions).items():
            if times > 1:
                yield f"DUPLICATE_INSTITUTION {bank} on {self.period_date}: {times} times"
        for bank in self.institutions:
            for code, what in problems_of_a_bank(dict(bank), tolerance=self.identity_tolerance):
                yield f"{code} {bank.institution_id} on {self.period_date}: {what}"

    @classmethod
    def from_json(cls, data: bytes) -> Self:
        """Reads one document. A `pydantic.ValidationError` says every field that is wrong."""
        return cls.model_validate_json(data)

    def to_json(self) -> bytes:
        """Writes the document in UTF-8, as the engine reads it."""
        return self.model_dump_json().encode()
