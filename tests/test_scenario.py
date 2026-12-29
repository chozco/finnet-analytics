"""What a scenario says, and what it asks for: its sizes and its price impacts."""

import math

import pytest
from pydantic import ValidationError
from systems import CREDIT, CUT, HAIRCUT, SETTINGS, TWO_IMPACTS, WITHDRAWAL

from finnet_analytics.contracts import (
    CentralBankHaircut,
    DepositWithdrawal,
    Everyone,
    ExternalAssetAmountLoss,
    ExternalAssetLoss,
    InterbankFundingCut,
    OneInstitution,
    PerFractionSold,
    PerUsdSold,
    PrivateCreditLoss,
    SecurityHaircut,
)
from finnet_analytics.runners import Scenario, Settings
from finnet_analytics.runners.scenario import _checked_impacts, _checked_sizes

EVERYONE = Everyone()
LOSS = PrivateCreditLoss(target=EVERYONE, fraction=0.5)
CENTRAL_BANK = CentralBankHaircut(fraction=0.5)
PUBLIC_DEBT = SecurityHaircut(fraction=1.0, include_public_sector_loans=True)
RUN = DepositWithdrawal(target=EVERYONE, fraction=0.5, currency="all", reserve_release="full")
FUNDING = InterbankFundingCut(target=EVERYONE, fraction=1.0)
ASSETS = ExternalAssetLoss(target=EVERYONE, fraction=0.2)
AMOUNT = ExternalAssetAmountLoss(target=OneInstitution(institution_id="B1"), amount=10.0)


def scenario(*growing, fixed=(), puts=None):
    return Scenario(name="x", growing=growing, fixed=fixed, exercise_central_bank_puts=puts)


def test_ac_009_what_grows_and_what_does_not():
    both = scenario(PUBLIC_DEBT, RUN, fixed=(LOSS,), puts=True)
    haircut, withdrawal, loss = both.at(0.3)
    assert (haircut.fraction, withdrawal.fraction, loss.fraction) == (0.3, 0.15, 0.5)
    assert haircut.include_public_sector_loans is True
    assert (withdrawal.currency, withdrawal.reserve_release) == ("all", "full")
    assert both.at(1.0) == (PUBLIC_DEBT, RUN, LOSS)


@pytest.mark.parametrize("shock", [LOSS, CENTRAL_BANK, PUBLIC_DEBT, RUN, FUNDING, ASSETS])
def test_ac_009_every_shock_grows(shock):
    puts = None if shock in (LOSS, CENTRAL_BANK, ASSETS) else True
    (grown,) = scenario(shock, puts=puts).at(0.5)
    assert type(grown) is type(shock)
    assert grown.fraction == shock.fraction / 2


def test_ec_001_an_amount():
    (grown,) = scenario(AMOUNT).at(0.3)
    assert grown == ExternalAssetAmountLoss(target=AMOUNT.target, amount=3.0)


def test_ac_010_the_sizes():
    assert _checked_sizes([0.01, 0.5, 1]) == (0.01, 0.5, 1.0)
    assert _checked_sizes((1.0,)) == (1.0,)


@pytest.mark.parametrize(
    ("sizes", "problem"),
    [
        ([], "one or more"),
        ([0.0, 0.5], "above 0 and up to 1, and not 0.0"),
        ([-0.1], "and not -0.1"),
        ([0.5, 1.01], "and not 1.01"),
        ([math.nan], "and not nan"),
        ([True], "and not True"),
        (["0.5"], "and not '0.5'"),
        ([0.5, 0.5], "without repeating"),
        ([0.5, 0.4], "from the smallest to the largest"),
    ],
)
def test_ac_010_sizes_that_are_not(sizes, problem):
    with pytest.raises(ValueError, match=problem):
        _checked_sizes(sizes)


ONE, TWO = TWO_IMPACTS[:1], TWO_IMPACTS


# Every row of the table of the data model, section 3. The fixed shocks count as much as the ones that grow.
@pytest.mark.parametrize(
    ("asks", "fewest", "without_network", "cuts"),
    [
        (scenario(RUN, puts=True), 2, True, False),
        (scenario(LOSS, fixed=(RUN,), puts=True), 2, True, False),
        (scenario(PUBLIC_DEBT, RUN, puts=True), 2, True, False),
        (scenario(FUNDING, puts=True), 2, False, True),
        (scenario(LOSS, fixed=(FUNDING,), puts=False), 2, False, True),
        (scenario(PUBLIC_DEBT, puts=False), 1, True, False),
        (scenario(PUBLIC_DEBT, CENTRAL_BANK, puts=False), 1, True, False),
        (scenario(LOSS, fixed=(PUBLIC_DEBT,), puts=False), 1, True, False),
        (scenario(ASSETS), 0, False, False),
        (scenario(AMOUNT), 0, False, False),
        (scenario(PUBLIC_DEBT, fixed=(ASSETS,), puts=True), 1, False, False),
        (scenario(LOSS), 0, True, False),
        (scenario(CENTRAL_BANK), 0, True, False),
    ],
)
def test_ac_011_the_price_impacts(asks, fewest, without_network, cuts):
    assert (asks.why_not_without_network is None) is without_network
    assert asks.cuts_interbank_funding is cuts
    if fewest == 0:
        assert _checked_impacts(asks, ()) == (None,)
        with pytest.raises(ValueError, match="takes no price impact"):
            _checked_impacts(asks, ONE)
        return
    assert _checked_impacts(asks, TWO) == TWO
    for impacts in ((), ONE)[:fewest]:
        with pytest.raises(ValueError, match=f"needs {fewest} price impacts or more, and has {len(impacts)}"):
            _checked_impacts(asks, impacts)
    if fewest == 1:
        assert _checked_impacts(asks, ONE) == ONE


def test_ac_011_all_different():
    dollars = PerUsdSold(per_usd_sold=1e-13, exchange_rate=1.0)
    assert len(_checked_impacts(WITHDRAWAL, [dollars, *TWO])) == 3
    with pytest.raises(ValueError, match="repeated"):
        _checked_impacts(WITHDRAWAL, [dollars, *TWO, PerUsdSold(per_usd_sold=1e-13, exchange_rate=1.0)])
    with pytest.raises(ValueError, match="repeated"):
        _checked_impacts(HAIRCUT, [PerFractionSold(per_fraction_sold=1), PerFractionSold(per_fraction_sold=1.0)])


@pytest.mark.parametrize("wrong", [None, 0.6, {"per_fraction_sold": 0.6}, "0.6"])
def test_ac_011_an_impact_that_is_not(wrong):
    # A dictionary would run, count as another impact and break the table.
    for impacts in ([ONE[0], wrong], [wrong, *TWO]):
        with pytest.raises(ValueError, match="is a PerFractionSold or a PerUsdSold, and not"):
            _checked_impacts(WITHDRAWAL, impacts)


def test_ac_010_ac_011_from_any_collection():
    assert _checked_sizes(size / 4 for size in range(1, 5)) == (0.25, 0.5, 0.75, 1.0)
    assert _checked_impacts(WITHDRAWAL, iter(TWO)) == TWO


def test_ac_011_why_two():
    with pytest.raises(ValueError, match="cut needs 2 .*may force a sale, and nobody measured"):
        _checked_impacts(CUT, ONE)


def test_ec_002_nothing_that_grows():
    with pytest.raises(ValidationError, match="growing"):
        scenario()
    with pytest.raises(ValidationError, match="growing"):
        scenario(fixed=(LOSS,))


def test_ac_011_the_puts_go_with_the_price():
    with pytest.raises(ValidationError, match="and it is empty"):
        scenario(RUN)
    with pytest.raises(ValidationError, match="no shock uses the price"):
        scenario(LOSS, puts=False)
    assert CREDIT.exercise_central_bank_puts is None


@pytest.mark.parametrize("name", list(Settings.model_fields))
def test_ac_010_the_settings_have_no_default(name):
    values = {key: value for key, value in dict(SETTINGS).items() if key != name}
    with pytest.raises(ValidationError, match=name):
        Settings(**values)
