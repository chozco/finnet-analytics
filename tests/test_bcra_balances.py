"""From the accounts of the BCRA to the amounts of the contract. The expected values are by hand."""

from collections import defaultdict

import polars as pl
import pytest

from finnet_analytics.connectors.bcra import accounts
from finnet_analytics.connectors.bcra.accounts import Accounts
from finnet_analytics.connectors.bcra.balances import _balances

# A bank with room in every amount, so that one more account changes only what it has to.
BASE = {
    111015: 1_000_000, 111001: 1_000_000, 115015: 1_000_000, 115001: 1_000_000, 220001: 1_000_000,
    121003: 5_000_000, 121016: 1_000_000, 121024: 5_000_000, 131711: 9_000_000, 131111: 1_000_000,
    131442: 1_000_000, 145129: 1_000_000, 161003: 5_000_000,
    311711: -9_000_000, 315711: -3_000_000, 321144: -5_000_000, 321309: -1_000_000,
    711035: 1_000_000,
}  # fmt: skip


def balance_of(changes: dict[int, int], base=BASE, repo_collateral=False):
    """The balance of a bank with the accounts of the base, and more in some of them."""
    amounts = defaultdict(int, base)
    for account, amount in changes.items():
        amounts[account] += amount
    month = pl.DataFrame(
        [("00007", account, amount) for account, amount in amounts.items()],
        schema={"institution_id": pl.String, "account": pl.Int32, "amount": pl.Int64},
        orient="row",
    )
    (bank,) = _balances(month, repo_collateral=repo_collateral)
    return bank


# Copied by hand from the logbook, section 7 of the document of the BCRA, and not from `accounts.py`. Where the logbook
# has the start of a code, here there are some accounts that start like that.
FROM_THE_LOGBOOK = {
    "interbank_assets_total": "131442 135442 131443 131444 135443 135444 131506 135506",
    "interbank_liabilities_total": "321309 325309 321221 325221 321310 325310 321311 325311",
    "external_deposits": "311106 311711 312106 315711 316106 318106 319106",
    "liquid_assets": "111001 111015 111019 111025 112009 115001 115015 115020 116022 117001 118001 119001",
    "sovereign_securities": """
        121001 121003 121014 121016 121035 121040 121090 121091 121092 121093 121610 125001 125003 125004 125016 125035
        125042 125090 125610 126003 126009
        121112 121607 125112 125607 121132 125132
        121002 121006 121009 121011 121013 121125 121127 125002 125005 125006 125007 125009 125127 125128 125130
        121012 125012 121601 121602 121603 121604 125601 125602 125603 125604""",
    "central_bank_securities": """
        121024 121026 121027 121029 121036 121037 121038 121039 121041 121042 121056 121057 121058 121059 121060 121061
        121062 125036 125038 125039 125041 125043 125044 125058
        121034 121605 121606
        141143 141144 145129""",
    "private_credit": "131709 131809 131901 135709 135809 135901 138301 139301 151003 155006",
    "public_sector_loans": "131109 131209 131301 135109 135209 135301 138101 139101",
    "central_bank_reserves": "111015 111025 115015",
    "foreign_currency_liquid_assets": "115001 115015 115020 116022 117001 118001 119001",
    "foreign_currency_central_bank_reserves": "115015",
    "foreign_currency_deposits": "315711 316106 319106",
    "sovereign_securities_at_cost": "121016 121091 125016 126009",
    "central_bank_puts": "711035 715035",
}
FIELDS_OF = defaultdict(set)
for name, codes in FROM_THE_LOGBOOK.items():
    for code in codes.split():
        FIELDS_OF[int(code)].add(name)

# In no list. The first ones stay in the assets or in the debts, and the last ones are not of the balance sheet.
# Among them, private securities, repos without a name, 145185 and what was received in repos.
ONLY_IN_THE_ASSETS = [121017, 121023, 121031, 121124, 125018, 126010, 126113, 131409, 141134, 145143, 145185, 161003]
ONLY_IN_THE_ASSETS += [180001, 210003, 220003, 230001, 121015, 121025, 121028, 125008, 125037, 131600]
ONLY_IN_THE_DEBTS = [311409, 311509, 315409, 315509, 318201, 319201, 321144, 325171, 340001, 360006]
OUT_OF_THE_BALANCE = [410001, 510001, 620001, 650001, 711001, 999025]


@pytest.mark.parametrize("account", [*FIELDS_OF, *ONLY_IN_THE_ASSETS, *ONLY_IN_THE_DEBTS, *OUT_OF_THE_BALANCE])
def test_ac_004_each_account_reaches_its_field(account):
    before, after = balance_of({}).amounts, balance_of({account: -700 if account // 100000 == 3 else 700}).amounts
    expected = {name: 700 for name in FIELDS_OF[account]}
    first_two = account // 10000
    if account // 100000 == 1 or first_two in (21, 22, 23):
        expected["equity"] = 700
        if "interbank_assets_total" not in expected:
            expected["external_assets"] = 700
    if account // 100000 == 3:
        expected["equity"] = -700
        if not {"external_deposits", "interbank_liabilities_total"} & set(expected):
            expected["other_liabilities"] = 700
    assert {name: after[name] - before[name] for name in after if after[name] != before[name]} == expected
    assert_it_closes(after)


def assert_it_closes(amounts):
    assert (
        amounts["external_assets"] + amounts["interbank_assets_total"]
        == amounts["external_deposits"]
        + amounts["other_liabilities"]
        + amounts["interbank_liabilities_total"]
        + amounts["equity"]
    )


def test_ac_004_no_account_of_the_lists_is_without_its_case():
    tried = {*FIELDS_OF, *ONLY_IN_THE_ASSETS, *ONLY_IN_THE_DEBTS, *OUT_OF_THE_BALANCE}
    lists = {name: value for name, value in vars(accounts).items() if isinstance(value, Accounts)}
    assert len(lists) == 21
    for name, which in lists.items():
        for start in (*which.starts, *which.without):
            assert any(str(account).startswith(str(start)) for account in tried), (name, start)


def test_ac_004_the_banks_come_in_order_and_do_not_mix():
    rows = [("00044", 111015, 30), ("00007", 111015, 10), ("00044", 111015, 5), ("00007", 311711, -4)]
    month = pl.DataFrame(rows, schema=["institution_id", "account", "amount"], orient="row")
    banks = _balances(month, repo_collateral=False)
    assert [bank.institution_id for bank in banks] == ["00007", "00044"]
    assert [bank.amounts["equity"] for bank in banks] == [6, 35]
    assert [bank.amounts["external_deposits"] for bank in banks] == [4, 0]


@pytest.mark.parametrize("repo_collateral", [True, False])
def test_ac_005_the_certificates_are_not_added(repo_collateral):
    before = balance_of({}, repo_collateral=repo_collateral).amounts
    after = balance_of({145185: 700}, repo_collateral=repo_collateral).amounts
    assert after["central_bank_securities"] == before["central_bank_securities"]
    assert after["external_assets"] == before["external_assets"] + 700


@pytest.mark.parametrize(
    ("account", "field"),
    [
        (121015, "sovereign_securities"),
        (125008, "sovereign_securities"),
        (121025, "central_bank_securities"),
        (121028, "central_bank_securities"),
        (125037, "central_bank_securities"),
    ],
)
def test_ac_010_with_and_without_the_repos(account, field):
    before = balance_of({}).amounts
    without, with_them = (balance_of({account: 700}, repo_collateral=choice).amounts for choice in (False, True))
    assert without[field] == before[field]
    assert with_them[field] == before[field] + 700
    assert with_them["external_assets"] == without["external_assets"] == before["external_assets"] + 700


# AC-006: the adjustments


def adjustments_of(bank):
    return [(note.rule, note.amount) for note in bank.adjustments]


def test_ac_006_a_bank_that_needs_nothing():
    bank = balance_of({})
    assert bank.adjustments == []
    assert bank.reasons == []


def test_ac_006_what_is_subtracted_goes_first_against_the_government():
    # 6.000.000 of the government, less 2.000.000. It is how the account works, and not an adjustment.
    bank = balance_of({121112: -2_000_000})
    assert bank.amounts["sovereign_securities"] == 4_000_000
    assert adjustments_of(bank) == []


def test_ac_006_and_what_is_left_against_the_central_bank():
    # 6.000.000 less 6.500.000: the 500.000 left go against the 5.000.000 of the central bank. The repos are not touched.
    bank = balance_of({121132: -6_500_000})
    assert bank.amounts["sovereign_securities"] == 0
    assert bank.amounts["central_bank_securities"] == 4_500_000 + 1_000_000
    assert bank.amounts["sovereign_securities_at_cost"] == 0
    assert adjustments_of(bank) == [("NET_SECURITIES", 500_000.0)]
    assert_it_closes(bank.amounts)


@pytest.mark.parametrize(
    ("account", "less", "fields"),
    [
        # Each group had 1.000.000. What disappears of the cash is what the group had.
        (111015, 1_000_300, {"liquid_assets": 3_000_000, "central_bank_reserves": 1_000_000}),
        (111001, 1_000_300, {"liquid_assets": 3_000_000, "central_bank_reserves": 2_000_000}),
        (
            115015,
            1_000_300,
            {
                "liquid_assets": 3_000_000,
                "central_bank_reserves": 1_000_000,
                "foreign_currency_liquid_assets": 1_000_000,
                "foreign_currency_central_bank_reserves": 0,
            },
        ),
        (
            115020,
            1_000_300,
            {
                "liquid_assets": 3_000_000,
                "foreign_currency_liquid_assets": 1_000_000,
                "foreign_currency_central_bank_reserves": 1_000_000,
            },
        ),
        (220003, 1_000_300, {"liquid_assets": 4_000_000}),
    ],
)
def test_ac_006_a_negative_group_of_cash_is_a_debt(account, less, fields):
    before = balance_of({}).amounts
    bank = balance_of({account: -less})
    assert {name: bank.amounts[name] for name in fields} == fields
    assert adjustments_of(bank) == [("CASH_TO_LIABILITIES", 300.0)]
    assert bank.amounts["other_liabilities"] == before["other_liabilities"] + 300
    assert bank.amounts["external_assets"] == before["external_assets"] - 1_000_000
    assert_it_closes(bank.amounts)


def test_ac_006_an_account_below_zero_in_a_group_that_is_not():
    # 115020 takes away from the dollars in cash, on purpose: they are purchases that are not paid yet.
    bank = balance_of({115020: -400_000})
    assert bank.amounts["foreign_currency_liquid_assets"] == 1_600_000
    assert adjustments_of(bank) == []


# Assets of 20.000.000 and equity of 8.000.000: the limits are 10.000 and 20.000. With an equity of 2.000.000, 5.000.
LARGE = {111001: 11_000_000, 161003: 9_000_000, 311711: -12_000_000}
WITH_LITTLE_EQUITY = {111001: 11_000_000, 161003: 9_000_000, 311711: -18_000_000}


@pytest.mark.parametrize(
    ("base", "account", "within", "field", "rule"),
    [
        # The account itself takes away from the assets or adds to the debts, and so it moves its own limit.
        (LARGE, 131711, -9_995, "private_credit", "CREDIT_TO_ZERO"),
        (LARGE, 321309, 10_000, "interbank_liabilities_total", "CALL_RECLASSIFIED"),
        (LARGE, 131442, -9_995, "interbank_assets_total", "CALL_RECLASSIFIED"),
        (WITH_LITTLE_EQUITY, 131711, -4_987, "private_credit", "CREDIT_TO_ZERO"),
        (WITH_LITTLE_EQUITY, 321309, 5_012, "interbank_liabilities_total", "CALL_RECLASSIFIED"),
        (WITH_LITTLE_EQUITY, 131442, -4_987, "interbank_assets_total", "CALL_RECLASSIFIED"),
    ],
)
def test_ac_007_over_each_limit(base, account, within, field, rule):
    bank = balance_of({account: within}, base)
    assert bank.amounts[field] == 0
    assert adjustments_of(bank) == [(rule, abs(within))]
    assert bank.reasons == []
    assert_it_closes(bank.amounts)

    one_more = within + (1 if within > 0 else -1)
    bank = balance_of({account: one_more}, base)
    assert adjustments_of(bank) == []
    assert bank.reasons == [f"NEGATIVE_AMOUNT 00007: {field} is {-abs(one_more)}"]


def test_ac_006_where_a_reclassified_loan_goes():
    before = balance_of({}, LARGE).amounts
    # Taken with the wrong sign: somebody owes it to the bank.
    taken = balance_of({321309: 100}, LARGE).amounts
    assert taken["external_assets"] == before["external_assets"] + 100
    assert taken["other_liabilities"] == before["other_liabilities"]
    # Given with the wrong sign: the bank owes it to somebody.
    given = balance_of({131442: -100}, LARGE).amounts
    assert given["external_assets"] == before["external_assets"]
    assert given["other_liabilities"] == before["other_liabilities"] + 100


def test_ac_006_the_order():
    # The branches are 4.000.000 in debt. As they came, the assets are 20.000.000 - 4.000.000: they allow 8.000. After
    # the branches go to the other side they are 20.000.000 again, and allow 10.000.
    in_debt = LARGE | {220001: -4_000_000}
    bank = balance_of({321309: 9_000}, in_debt)
    assert adjustments_of(bank) == [("CASH_TO_LIABILITIES", 4_000_000.0), ("CALL_RECLASSIFIED", 9_000.0)]
    assert bank.amounts["external_assets"] == 20_009_000
    assert_it_closes(bank.amounts)
    # The loans given are measured there too.
    assert balance_of({131442: -9_000}, in_debt).reasons == []
    # The private credit is measured before, with the 16.000.000.
    assert balance_of({131711: -9_000}, in_debt).reasons == ["NEGATIVE_AMOUNT 00007: private_credit is -9000"]


@pytest.mark.parametrize("deposits", [-20_000_000, -25_000_000])
def test_ac_007_without_equity_nothing_is_small(deposits):
    bank = balance_of({321309: 1}, LARGE | {311711: deposits - 1})
    assert bank.amounts["equity"] <= 0
    assert bank.reasons == ["NEGATIVE_AMOUNT 00007: interbank_liabilities_total is -1"]


def test_ac_007_securities_still_negative():
    # 6.000.000 and 5.000.000, less 11.000.001.
    bank = balance_of({121607: -11_000_001})
    assert bank.amounts["central_bank_securities"] == 1_000_000
    assert bank.reasons == ["NEGATIVE_AMOUNT 00007: sovereign_securities is -1"]


def test_ac_007_securities_of_the_central_bank_that_were_negative():
    # They cannot help the government: there is nothing to go against.
    bank = balance_of({121605: -5_000_100, 121607: -6_000_200, 145129: -1_000_000})
    assert adjustments_of(bank) == []
    assert bank.reasons == [
        "NEGATIVE_AMOUNT 00007: sovereign_securities is -200",
        "NEGATIVE_AMOUNT 00007: central_bank_securities is -100",
    ]


def test_ac_007_the_repos_do_not_hide_a_negative_security():
    # -100 of the central bank and 1.000.000 in repos: the sum is positive, and the security is still wrong.
    bank = balance_of({121605: -5_000_100})
    assert bank.amounts["central_bank_securities"] == 999_900
    assert bank.reasons == ["NEGATIVE_AMOUNT 00007: central_bank_securities, without the repos, is -100"]


def test_ac_007_a_negative_government_by_itself_is_not_netted():
    # Only what is subtracted goes against the central bank: here 50 of the 80 that are missing.
    bank = balance_of({121003: -6_000_030, 121112: -50})
    assert adjustments_of(bank) == [("NET_SECURITIES", 50.0)]
    assert bank.reasons == ["NEGATIVE_AMOUNT 00007: sovereign_securities is -30"]


def test_ac_007_the_two_loans_are_measured_on_the_same_assets():
    # 20.000.000 allow 10.000. The 9.000 that the first one adds to the assets do not make room for the second.
    base = LARGE | {161003: 9_010_001, 321309: 9_000}
    assert balance_of({131442: -10_000, 161003: -1}, base).reasons == []
    assert balance_of({131442: -10_001}, base).reasons == [
        "NEGATIVE_AMOUNT 00007: interbank_assets_total is -10001"
    ]


def test_ac_007_exactly_at_the_limit_of_the_equity():
    # 4.000.000 of equity allow 10.000, which is less than the assets do.
    base = {111001: 30_000_000, 311711: -26_010_000}
    bank = balance_of({321309: 10_000}, base)
    assert bank.amounts["equity"] == 4_000_000
    assert bank.reasons == []
    bank = balance_of({321309: 10_000, 311711: -1}, base)
    assert bank.amounts["equity"] == 3_999_999
    assert bank.reasons == ["NEGATIVE_AMOUNT 00007: interbank_liabilities_total is -10000"]
