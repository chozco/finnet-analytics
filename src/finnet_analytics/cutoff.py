from __future__ import annotations

from datetime import date
from typing import Iterable, Mapping, TypeVar

T = TypeVar("T", bound=Mapping[str, object])


class CutoffViolationError(ValueError):
    """Raised when an analytical step encounters observations strictly after cutoff_date."""


def filter_up_to_cutoff(
    rows: Iterable[T],
    cutoff_date: date,
    *,
    date_field: str = "period_date",
    strict: bool = False,
) -> list[T]:
    """Enforces zero temporal look-ahead across panel transformations and threshold calibration.

    If `strict=True`, raises `CutoffViolationError` if any row in `rows` exceeds `cutoff_date`.
    Otherwise filters rows to `row[date_field] <= cutoff_date`.
    """
    if not isinstance(cutoff_date, date):
        raise TypeError("cutoff_date is mandatory and must be a datetime.date instance")

    kept: list[T] = []
    for row in rows:
        obs_date = row[date_field]
        if not isinstance(obs_date, date):
            raise TypeError(f"Expected datetime.date in field '{date_field}', got {type(obs_date)!r}")
        if obs_date > cutoff_date:
            if strict:
                raise CutoffViolationError(
                    f"Look-ahead violation: observation {obs_date.isoformat()} > cutoff {cutoff_date.isoformat()}"
                )
            continue
        kept.append(row)
    return kept
