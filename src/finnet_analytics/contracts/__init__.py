"""The types of the contracts between the repositories."""

from finnet_analytics.contracts.snapshot import InstitutionBalance, InstitutionMarginSnapshot, SnapshotSource
from finnet_analytics.contracts.spec import (
    CentralBankHaircut,
    Dense,
    DepositWithdrawal,
    Everyone,
    ExternalAssetAmountLoss,
    ExternalAssetLoss,
    InterbankFundingCut,
    OneGroup,
    OneInstitution,
    PerFractionSold,
    PerUsdSold,
    PriceImpact,
    PrivateCreditLoss,
    SecurityHaircut,
    Shock,
    Sparse,
    StressSpec,
)
from finnet_analytics.contracts.summary import Band, EnsembleContagionSummary, GroupSummary

__all__ = [
    "Band",
    "CentralBankHaircut",
    "Dense",
    "DepositWithdrawal",
    "EnsembleContagionSummary",
    "Everyone",
    "ExternalAssetAmountLoss",
    "ExternalAssetLoss",
    "GroupSummary",
    "InstitutionBalance",
    "InstitutionMarginSnapshot",
    "InterbankFundingCut",
    "OneGroup",
    "OneInstitution",
    "PerFractionSold",
    "PerUsdSold",
    "PriceImpact",
    "PrivateCreditLoss",
    "SecurityHaircut",
    "Shock",
    "SnapshotSource",
    "Sparse",
    "StressSpec",
]
