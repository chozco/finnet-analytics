"""The group of each bank: the one that the BCRA had published by that month."""

from datetime import date

import polars as pl
import pytest

from finnet_analytics.connectors.bcra import SourceFileError
from finnet_analytics.connectors.bcra.groups import _WORDS, _groups

NATIONAL, FOREIGN = "Bancos Locales de Capital Nacional", "BANCOS LOCALES DE CAPITAL EXTRANJERO"

# 00034 changes, and 00158 opens in January 2021.
EDITIONS = [
    (date(2010, 12, 31), "00034", NATIONAL),
    (date(2020, 12, 31), "00034", FOREIGN),
    (date(2021, 1, 31), "00034", FOREIGN),
    (date(2021, 1, 31), "00158", FOREIGN),
    (date(2021, 12, 31), "00034", FOREIGN),
    (date(2021, 12, 31), "00158", NATIONAL),
]


def groups_on(day: date, rows=EDITIONS):
    # In another order: the one of the files is not to be trusted.
    table = pl.DataFrame(rows[::-1], schema=["period_date", "institution_id", "description"], orient="row")
    return _groups(table, day)


@pytest.mark.parametrize(
    ("day", "edition", "group"),
    [
        (date(2010, 12, 31), date(2010, 12, 31), "Privados nacionales"),
        (date(2011, 1, 31), date(2010, 12, 31), "Privados nacionales"),
        (date(2020, 11, 30), date(2010, 12, 31), "Privados nacionales"),
        (date(2020, 12, 31), date(2020, 12, 31), "Privados extranjeros"),
        (date(2026, 10, 31), date(2021, 12, 31), "Privados extranjeros"),
    ],
)
def test_ac_016_the_last_edition_on_or_before_the_month(day, edition, group):
    found, groups = groups_on(day)
    assert found == edition
    assert groups["00034"] == group


def test_ac_016_a_bank_that_opens():
    # The edition of December would say national: it is the future.
    assert "00158" not in groups_on(date(2020, 12, 31))[1]
    assert groups_on(date(2021, 1, 31))[1]["00158"] == "Privados extranjeros"
    assert groups_on(date(2021, 11, 30))[1]["00158"] == "Privados extranjeros"
    assert groups_on(date(2021, 12, 31))[1]["00158"] == "Privados nacionales"


def test_ac_017_there_is_no_edition_that_early():
    assert groups_on(date(2010, 11, 30)) == (None, {})


# The twelve institutional group labels published across BCRA editions, including uppercase forms from older editions.
TEXTS = {
    "Públicos": ["BANCOS PÚBLICOS", "Bancos Públicos Nacionales", "Bancos Públicos Provinciales"],
    "Privados nacionales": [
        "Bancos Locales de Capital Nacional",
        "BANCOS PRIVADOS S.A. DE CAPITAL NACIONAL",
        "Bancos Privados Cooperativos",
    ],
    "Privados extranjeros": [
        "Bancos Locales de Capital Extranjero",
        "Bancos Sucursales de Entidades Financieras del Ext",
    ],
    "No bancarias": [
        "COMPAÑÍAS FINANCIERAS DE CAPITAL NACIONAL",
        "Compañías Financieras de Capital Extranjero",
        "Compañías Financieras Locales de Capital Extranjer",
        "CAJAS DE CRÉDITO",
    ],
}


def test_ac_016_the_twelve_texts():
    rows = [(group, text) for group, texts in TEXTS.items() for text in texts]
    assert len(rows) == len(_WORDS) == 12
    day = date(2010, 12, 31)
    _, groups = groups_on(day, [(day, str(number), text) for number, (_, text) in enumerate(rows)])
    assert groups == {str(number): group for number, (group, _) in enumerate(rows)}


def test_ac_019_a_bank_twice_in_an_edition():
    rows = [*EDITIONS, (date(2020, 12, 31), "00034", NATIONAL)]
    with pytest.raises(SourceFileError, match="2020-12-31 has 00034 more than once"):
        groups_on(date(2020, 12, 31), rows)
    assert groups_on(date(2020, 11, 30), rows)[1] == {"00034": "Privados nacionales"}


def test_ac_019_a_text_that_is_not_known():
    rows = [*EDITIONS, (date(2021, 12, 31), "00007", "Bancos Digitales")]
    with pytest.raises(SourceFileError, match="2021-12-31 says 'Bancos Digitales' of 00007"):
        groups_on(date(2022, 1, 31), rows)
    # The one of a later edition does not matter yet.
    assert groups_on(date(2021, 11, 30), rows)[0] == date(2021, 1, 31)
