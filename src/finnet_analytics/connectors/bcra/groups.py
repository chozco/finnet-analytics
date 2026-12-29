"""The group of each bank, from the last edition of the BCRA on or before a month (ADR-Connectors-0004)."""

from datetime import date

import polars as pl

from finnet_analytics.connectors.bcra.report import SourceFileError
from finnet_analytics.connectors.groups import FOREIGN, NATIONAL, NON_BANK, PUBLIC

# The words of the BCRA, in lower case. They changed between editions, and some are cut.
_WORDS = {
    "bancos públicos": PUBLIC,
    "bancos públicos nacionales": PUBLIC,
    "bancos públicos provinciales": PUBLIC,
    "bancos locales de capital nacional": NATIONAL,
    "bancos privados s.a. de capital nacional": NATIONAL,
    "bancos privados cooperativos": NATIONAL,
    "bancos locales de capital extranjero": FOREIGN,
    "bancos sucursales de entidades financieras del ext": FOREIGN,
    "compañías financieras de capital nacional": NON_BANK,
    "compañías financieras de capital extranjero": NON_BANK,
    "compañías financieras locales de capital extranjer": NON_BANK,
    "cajas de crédito": NON_BANK,
}


def _groups(editions: pl.DataFrame, period_date: date) -> tuple[date | None, dict[str, str]]:
    """The edition that rules on a month, and the group of each of its banks. Nothing, if there is none that early.

    Raises:
        SourceFileError: that edition has a bank twice, or says of it something that is not in the list.
    """
    known = editions.filter(pl.col("period_date") <= period_date)
    if known.is_empty():
        return None, {}
    edition = known["period_date"].max()
    groups = {}
    for bank, words in known.filter(pl.col("period_date") == edition).select("institution_id", "description").rows():
        if bank in groups:
            raise SourceFileError(f"the edition of {edition} has {bank} more than once")
        if words.lower() not in _WORDS:
            raise SourceFileError(f"the edition of {edition} says {words!r} of {bank}, and no group has those words")
        groups[bank] = _WORDS[words.lower()]
    return edition, groups
