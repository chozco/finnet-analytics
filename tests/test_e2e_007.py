"""Plan 007 from end to end, only with what is public: a source with made-up data, read as a connector would be."""

import random
import re
from datetime import date
from pathlib import Path

import polars as pl
import pytest

import finnet_analytics as fa
from finnet_analytics.connectors import RegulatoryConnector
from finnet_analytics.contracts import InstitutionBalance, InstitutionMarginSnapshot, SnapshotSource

ROOT = Path(__file__).parents[1]
MONTHS = pl.select(pl.date_range(date(2018, 1, 1), date(2019, 12, 1), "1mo").dt.month_end()).to_series().to_list()


class MadeUp:
    """A source of three banks whose group is the one that they had last, as far as it is known."""

    def __init__(self, table: pl.DataFrame):
        self.table = table

    def load_snapshot(self, period_date: date, cutoff_date: date) -> InstitutionMarginSnapshot:
        fa.require_period(period_date, cutoff_date)
        known = fa.filter_up_to_cutoff(self.table, cutoff_date).sort("period_date", maintain_order=True)
        group = dict(known.select("bank", "group").iter_rows())
        nothing = dict.fromkeys(InstitutionBalance.model_fields, 0.0)
        return InstitutionMarginSnapshot(
            schema_version="1.1",
            period_date=period_date,
            currency="ARS",
            amount_unit=1000,
            identity_tolerance=0.0,
            source=SnapshotSource(name="made up", reference="none", retrieved_on=date(2026, 12, 28), sha256="0" * 64),
            institutions=tuple(
                InstitutionBalance(
                    **nothing
                    | {"institution_id": bank, "institution_group": group[bank], "external_assets": x, "equity": x}
                )
                for _, bank, _, x in known.filter(pl.col("period_date") == period_date).iter_rows()
            ),
        )


def table(rng: random.Random) -> pl.DataFrame:
    rows = [(m, f"B{b}", rng.choice("XY"), rng.uniform(1, 9)) for m in MONTHS for b in range(3)]
    return pl.DataFrame(rows, schema=["period_date", "bank", "group", "amount"], orient="row")


def test_ac_001_ac_005_ac_006_a_year_of_an_unordered_panel():
    whole = table(random.Random(1)).sample(fraction=1.0, shuffle=True, seed=1)
    year = fa.window_up_to_cutoff(whole, date(2019, 3, 15), months=12)
    assert sorted(set(year["period_date"])) == MONTHS[2:14]
    assert year.height == 36
    with pytest.raises(fa.NoDataError):
        fa.filter_up_to_cutoff(whole, date(2017, 12, 31))
    with pytest.raises(fa.NoDataError, match="2018-07-31"):
        fa.window_up_to_cutoff(whole.filter(pl.col("period_date") != MONTHS[6]), date(2019, 3, 15), months=12)


def test_ac_007_ac_008_ac_015_a_connector_does_not_look_ahead():
    changed = 0
    for seed in range(50):
        rng = random.Random(seed)
        before = table(rng)
        cutoff = rng.choice(MONTHS[:-1])
        later = pl.col("period_date") > cutoff
        after = before.with_columns(
            pl.when(later).then(pl.lit("Z")).otherwise("group").alias("group"),
            pl.when(later).then(pl.col("amount") * -7).otherwise("amount").alias("amount"),
        )
        sources: list[RegulatoryConnector] = [MadeUp(before), MadeUp(after)]
        first, second = (source.load_snapshot(MONTHS[0], cutoff).to_json() for source in sources)
        assert first == second
        changed += first != MadeUp(after).load_snapshot(MONTHS[0], MONTHS[-1]).to_json()
        with pytest.raises(fa.CutoffViolationError):
            sources[0].load_snapshot(MONTHS[MONTHS.index(cutoff) + 1], cutoff)
    # With another cutoff the same alteration is seen: it is not that the source never changes.
    assert changed == 50


def test_ac_011_what_a_connector_gives_can_be_read_again():
    snapshot = MadeUp(table(random.Random(2))).load_snapshot(MONTHS[3], MONTHS[3])
    assert InstitutionMarginSnapshot.from_json(snapshot.to_json()) == snapshot


def test_the_example_of_the_readme_gives_what_it_says():
    examples = re.findall(r"```python\n(.*?)```", (ROOT / "README.md").read_text(encoding="utf-8"), re.DOTALL)
    (code,) = (example for example in examples if "window_up_to_cutoff" in example)
    names = {}
    exec(code, names)
    panel = names["panel"]
    assert fa.filter_up_to_cutoff(panel, date(2019, 7, 31))["deposits"].to_list() == [100.0, 102.0]
    assert fa.window_up_to_cutoff(panel, date(2019, 7, 31), months=1)["deposits"].to_list() == [102.0]
