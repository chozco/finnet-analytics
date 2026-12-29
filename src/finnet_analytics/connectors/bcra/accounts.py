"""Which accounts of the BCRA go to each amount of the contract. Only lists: the arithmetic is in `balances.py`.

It is the mapping of the logbook, `knowledge/Connectors/bcra-entidades-financieras.md`, section 7, in its order. A code
written here is the start of the codes that it takes: 13 takes every loan, and 131442 only one account.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Accounts:
    """The accounts that start with one of `starts`, except those that start with one of `without`."""

    starts: tuple[int, ...]
    without: tuple[int, ...] = ()


ASSETS = Accounts((1, 21, 22, 23))
LIABILITIES = Accounts((3,))
DEPOSITS = Accounts((31,), without=(3114, 3115, 3154, 3155, 3182, 3192))
FOREIGN_CURRENCY_DEPOSITS = Accounts((315, 316, 319), without=(3154, 3155, 3192))

# The interbank network is the call, with its interest (ADR-Connectors-0001).
LOANS_GIVEN = Accounts((131442, 135442, 131443, 131444, 135443, 135444, 131506, 135506))
LOANS_TAKEN = Accounts((321309, 325309, 321221, 325221, 321310, 325310, 321311, 325311))

# The cash and the branches abroad are looked at by the net amount of these five (ADR-Connectors-0002, rule 8).
_FROM_115 = (115, 116, 117, 118, 119)
PESOS_IN_RESERVE = Accounts((111015, 111025))
OTHER_PESOS = Accounts((11,), without=(*_FROM_115, *PESOS_IN_RESERVE.starts))
DOLLARS_IN_RESERVE = Accounts((115015,))
OTHER_DOLLARS = Accounts(_FROM_115, without=DOLLARS_IN_RESERVE.starts)
BRANCHES_ABROAD = Accounts((22,))

GOVERNMENT_SECURITIES = Accounts(
    (121001, 121003, 121014, 121016, 121035, 121040, 121090, 121091, 121092, 121093, 121610)
    + (125001, 125003, 125004, 125016, 125035, 125042, 125090, 125610, 126003, 126009)
    # Before 2011 (ADR-Connectors-0004, rule 8).
    + (121002, 121006, 121009, 121011, 121013, 121125, 121127)
    + (125002, 125005, 125006, 125007, 125009, 125127, 125128, 125130)
)
SUBTRACTED_FROM_GOVERNMENT = Accounts(
    (121112, 121132, 121607, 125112, 125132, 125607)
    # Before 2011.
    + (121012, 121601, 121602, 121603, 121604, 125012, 125601, 125602, 125603, 125604)
)
CENTRAL_BANK_SECURITIES = Accounts(
    (121024, 121026, 121027, 121029, 121036, 121037, 121038, 121039, 121041, 121042)
    + (121056, 121057, 121058, 121059, 121060, 121061, 121062)
    + (125036, 125038, 125039, 125041, 125043, 125044, 125058)
    # Before 2011. The last two are subtracted: they come with the opposite sign.
    + (121034, 121605, 121606)
)
# Received in a repo. They are counted only if it is asked for (ADR-Connectors-0002, rule 5). 145185 is of this kind
# too, and it is never counted: the loan of that repo is already in 145129 (ADR-Connectors-0004, rule 9).
GOVERNMENT_IN_REPOS = Accounts((121015, 125008))
CENTRAL_BANK_IN_REPOS = Accounts((121025, 121028, 125037))
REPOS_WITH_THE_CENTRAL_BANK = Accounts((141143, 141144, 145129))
GOVERNMENT_AT_COST = Accounts((121016, 121091, 125016, 126009))

PRIVATE_CREDIT = Accounts((1317, 1318, 1319, 1357, 1358, 1359, 1383, 1393, 15))
PUBLIC_SECTOR_LOANS = Accounts((1311, 1312, 1313, 1351, 1352, 1353, 1381, 1391))

# Off the balance sheet.
CENTRAL_BANK_PUTS = Accounts((711035, 715035))
