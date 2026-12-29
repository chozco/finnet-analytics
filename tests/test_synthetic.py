"""The connector with made-up data: the same seed gives the same month, and every month follows the contract."""

import hashlib
import inspect
from collections import Counter
from datetime import date

import pytest

from finnet_analytics import CutoffViolationError, InvalidPeriodError
from finnet_analytics.connectors import RegulatoryConnector, SyntheticConnector

JANUARY, FEBRUARY, MARCH = date(2024, 1, 31), date(2024, 2, 29), date(2024, 3, 31)
GROUPS = {"Públicos", "Privados nacionales", "Privados extranjeros", "No bancarias"}


def test_ac_024_the_same_seed_gives_the_same_month():
    alone = SyntheticConnector(seed=7, institutions=15).load_snapshot(MARCH, MARCH)
    connector = SyntheticConnector(seed=7, institutions=15)
    january = connector.load_snapshot(JANUARY, MARCH)
    february = connector.load_snapshot(FEBRUARY, FEBRUARY)
    assert connector.load_snapshot(MARCH, date(2024, 12, 31)).to_json() == alone.to_json()
    assert len({alone.institutions, january.institutions, february.institutions}) == 3
    another = SyntheticConnector(seed=8, institutions=15).load_snapshot(MARCH, MARCH)
    assert another.institutions != alone.institutions
    assert another.source.sha256 != alone.source.sha256


def test_ac_024_what_a_seed_gives_does_not_change():
    # Written down on 2026-12-29. If it changes, every result made with a seed changes: it is a new MINOR.
    snapshot = SyntheticConnector(seed=0, institutions=12).load_snapshot(JANUARY, JANUARY)
    assert hashlib.sha256(snapshot.to_json()).hexdigest() == "86ee4d013838622810a3f6b960afbd177a873fec37d5ab8ba89c735c2843731b"


@pytest.mark.parametrize("institutions", [12, 13, 40])
def test_ac_024_every_month_follows_the_contract(institutions):
    # To build it is to check it: the type rejects what breaks a rule. Here, what the type does not ask for.
    for seed in range(200):
        snapshot = SyntheticConnector(seed=seed, institutions=institutions).load_snapshot(MARCH, MARCH)
        assert len(snapshot.institutions) == institutions
        groups = Counter(bank.institution_group for bank in snapshot.institutions)
        assert set(groups) == GROUPS
        assert min(groups.values()) >= 3
        lent = sum(bank.interbank_assets_total for bank in snapshot.institutions)
        assert lent == sum(bank.interbank_liabilities_total for bank in snapshot.institutions) > 0
        assert all(bank.equity > 0 for bank in snapshot.institutions)
        borrowers = {bank.institution_group for bank in snapshot.institutions if bank.interbank_liabilities_total}
        lenders = {bank.institution_group for bank in snapshot.institutions if bank.interbank_assets_total}
        assert borrowers == lenders == GROUPS


def test_ac_024_it_follows_the_interface():
    asked = inspect.signature(RegulatoryConnector.load_snapshot)
    assert inspect.signature(SyntheticConnector.load_snapshot) == asked
    connector = SyntheticConnector(seed=1, institutions=12)
    with pytest.raises(CutoffViolationError):
        connector.load_snapshot(MARCH, FEBRUARY)
    with pytest.raises(InvalidPeriodError):
        connector.load_snapshot(date(2024, 3, 30), MARCH)


@pytest.mark.parametrize("institutions", [11, 0, -1])
def test_ac_024_too_few_institutions(institutions):
    with pytest.raises(ValueError, match="12 or more"):
        SyntheticConnector(seed=1, institutions=institutions)


def test_ac_024_the_seed_and_the_size_have_no_default():
    with pytest.raises(TypeError, match="seed"):
        SyntheticConnector(institutions=12)
    with pytest.raises(TypeError, match="institutions"):
        SyntheticConnector(seed=1)
