from __future__ import annotations

from datetime import date
from typing import Protocol
from pydantic import BaseModel, Field


class InstitutionMarginSnapshot(BaseModel):
    period_date: date
    institution_id: str
    institution_group: str
    external_assets: float = Field(ge=0.0)
    external_deposits: float = Field(ge=0.0)
    interbank_assets_total: float = Field(ge=0.0)
    interbank_liabilities_total: float = Field(ge=0.0)
    sovereign_securities: float = Field(default=0.0, ge=0.0)
    equity: float


class RegulatoryConnector(Protocol):
    """Adapter contract for public banking datasets (BCRA .7z, FDIC Call Reports, synthetic benchmarks)."""

    def load_snapshot(self, period_date: date) -> list[InstitutionMarginSnapshot]: ...
