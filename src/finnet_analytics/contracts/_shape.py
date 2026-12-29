"""What the documents of the three contracts share: how a date and a number are written, and that nothing changes them."""

import re
from datetime import date
from typing import Annotated, Self

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, ValidationInfo
from pydantic_core import PydanticCustomError

# An error says which field is wrong, and not the amount that a bank had there.
# A bank is checked again when it goes into a document, because `model_copy` checks nothing.
SHAPE = ConfigDict(
    strict=True, extra="forbid", frozen=True, hide_input_in_errors=True, revalidate_instances="always"
)


def _day_as_written(value: object, info: ValidationInfo) -> object:
    """In a document, a date is YYYY-MM-DD. pydantic alone also takes "0", as seconds since 1970."""
    if info.mode != "json" or not isinstance(value, str):
        return value
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        raise ValueError("a date is written YYYY-MM-DD")
    return date.fromisoformat(value)


Text = Annotated[str, Field(min_length=1)]
Finite = Annotated[float, Field(allow_inf_nan=False)]
Day = Annotated[date, BeforeValidator(_day_as_written)]
Amount = Annotated[float, Field(ge=0, allow_inf_nan=False)]
Positive = Annotated[float, Field(gt=0, allow_inf_nan=False)]
Ratio = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]
Share = Annotated[float, Field(gt=0, le=1, allow_inf_nan=False)]
Count = Annotated[int, Field(ge=0)]
AtLeastOne = Annotated[int, Field(ge=1)]
Sha256 = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


def broken_rule(problems: list[str]) -> PydanticCustomError:
    """The error of a document whose fields are right one by one, and not together. One line for each problem."""
    return PydanticCustomError("contract_rule", "{problems}", {"problems": "\n".join(problems)})


class _Document(BaseModel):
    """A whole document of a contract."""

    model_config = SHAPE

    @classmethod
    def from_json(cls, data: bytes) -> Self:
        """Reads one document. A `pydantic.ValidationError` says every field that is wrong."""
        return cls.model_validate_json(data)

    def to_json(self) -> bytes:
        """Writes the document in UTF-8, as the engine reads it and writes it."""
        return self.model_dump_json().encode()
