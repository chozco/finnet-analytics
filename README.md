# `finnet-analytics`

Regulatory balance sheets for `finnet-core`, cut at a date so that no result looks ahead. It takes balance sheets, of the central bank of Argentina from 1998 to 2026 or made up from a seed, runs a scenario over them at every size, and says from which size the system breaks and from which one the network matters.

## Installation

```bash
pip install finnet-analytics
```

Precompiled `finnet-core` binary wheels are installed automatically on Linux, macOS, and Windows (Python >= 3.12); no Rust compiler is needed.

## Get the balance sheets of a month

Without any file, made up from a seed:

```python
from datetime import date

from finnet_analytics.connectors import SyntheticConnector

connector = SyntheticConnector(seed=7, institutions=20)
snapshot = connector.load_snapshot(date(2024, 3, 31), date(2024, 3, 31))
snapshot.to_json()  # what the engine reads
```

The first date is the month, and the second one the cutoff: nothing after it is used.

## Find the shock that breaks a system

This is [`examples/frontier.py`](https://github.com/chozco/finnet-analytics/blob/main/examples/frontier.py). It needs no files:

```python
from datetime import date

from finnet_analytics.connectors import SyntheticConnector
from finnet_analytics.contracts import Everyone, PrivateCreditLoss
from finnet_analytics.runners import Scenario, Settings, run_curve
from finnet_analytics.summaries import Measure, curve_table, frontier

month = date(2024, 3, 31)
credit = Scenario(
    name="loss of private credit",
    growing=(PrivateCreditLoss(target=Everyone(), fraction=1.0),),  # as it is at size 1
    exercise_central_bank_puts=None,
)
settings = Settings(
    seed=42,
    ensemble_size=200,
    target_density=0.1,
    other_liabilities_rank="pari_passu",
    tolerance=1e-9,
    max_iterations=10_000,
)
curve = run_curve(
    SyntheticConnector(seed=7, institutions=20),
    credit,
    month,
    month,  # the cutoff: nothing after it is used
    sizes=[size / 100 for size in range(1, 101)],
    price_impacts=(),
    settings=settings,
)

for question, measure, at_least in [
    ("the first default", Measure.DEFAULTS, 1),
    ("half of the equity", Measure.TOTAL_LOSS, 0.5),
    ("the network adds a default", Measure.DEFAULTS_ADDED_BY_NETWORK, 1),
]:
    (found,) = frontier(curve, month, measure=measure, at_least=at_least, line="sparse", group=None)
    ends = f"{found.p97_5.size} to {found.p02_5.size}"
    print(f"{question}: {found.median.size} ({ends}), and goes back: {found.median.falls_back}")

print(curve_table(curve, month).height, "figures in the table")
```

```text
the first default: 0.2 (0.2 to 0.2), and goes back: False
half of the equity: 0.16 (0.16 to 0.16), and goes back: False
the network adds a default: 0.38 (0.38 to 0.38), and goes back: True
9700 figures in the table
```

**A scenario** has shocks that grow, written as they are at size 1, and shocks that are fixed. A haircut of 1 and a withdrawal of 0.5 are 30 % and 15 % at size 0.3. The shocks are the six of `finnet_analytics.contracts`.

**Each size runs in three lines:**

| Line | What it is |
|---|---|
| `sparse` | the networks of the ensemble. Who lends to whom is not known, so there are many |
| `dense` | the only network where everybody lends to everybody |
| `no_network` | the same banks, where the interbank loans are with somebody outside who always pays |

**The frontier** is the first size of the grid that reaches a threshold, for the median and for the two ends of the band, and whether a larger size is below it again. There is no search by halves: what the network adds goes up and down with the shock, because with a very large one the banks fall by themselves.

**What to know before publishing one:**

- **The defaults added by the network may be negative.** A bank that already did not pay before the shock, because somebody did not pay it, does not count as a default in the network. Without network it is paid, and it may fall with the shock.
- **With a cut of interbank funding there is no total loss.** What is sold changes from network to network, and the median of a sum is not the sum of the medians. Asking for it is a `NotAvailableError`, and each channel can be read alone. There is no line without network either: there would be nothing to cut. The same happens to that line with a loss of external assets.
- **A scenario that may force a sale needs two price impacts or more**, and there is a frontier for each one. Nobody measured how much the price of Argentine public debt falls when banks sell, and the result depends on it.
- **The band is over the networks.** It is not a confidence interval, and it says nothing about the data nor about the price.

`run(snapshot, spec, cutoff_date)` runs a single `StressSpec`, as it is written.

## The BCRA

The balance sheets come from one file of the central bank of Argentina, and the group of each bank from 25 editions of the same publication. They are 391 MB, and git does not have them. In PowerShell:

```powershell
$table = "src\finnet_analytics\connectors\bcra\tables\bcra-files.csv"
New-Item -ItemType Directory -Force data\raw\bcra | Out-Null
Import-Csv $table | ForEach-Object {
  $file = "data\raw\bcra\$($_.archive)"
  if (-not (Test-Path $file)) { curl.exe -sS --fail -A "Mozilla/5.0" -o $file $_.url }
}
uv run --script tools\extract_bcra.py
```

Each file is compared with its fingerprint. If the BCRA changed one, it stops.

```python
from pathlib import Path

from finnet_analytics.connectors import BcraConnector

bcra = BcraConnector(Path("data"), repo_collateral=False)
month = bcra.load_month(date(2018, 1, 31), date(2018, 1, 31))
month.snapshot  # 76 banks
month.report.absent  # 00303, whose last balance is of December 2017
bcra.save_month(Path("data/interim/panel"), date(2018, 1, 31), date(2018, 1, 31))
```

`repo_collateral` says if the securities that a bank received in repos are counted as its own. It has no default, because until 2017 it changes the results. The files have the same names in both cases: save each one in its folder.

**The report** says every adjustment, the banks that did not report and their weight, the edition of the groups, and the gap between the loans given and taken.

**A month may be rejected**, with a `MonthRejectedError` that says every reason. From June 1998 to October 2026, 319 of 341 months come out, and all of them since 2011. The rest are rejected because the banks that did not report weighed more than 1 % of the assets or 5 % of the loans, or because an amount is negative beyond a small limit.

**What to say when these figures are published:**

- They are the revised data, and not what was known at that date. In 26 editions, the first version of a month had the equity of the system up to 2 % away from the revised one, and the equity of one bank up to 43 %. October 2026, the last month, is still a first version.
- Banco Nación is between 50 and 65 % of the public banks. Whoever publishes that group is almost publishing one bank.
- Before December 2010 there are no groups: every bank is "Sin clasificar".

## Cut a panel at a date

A panel is a `polars.DataFrame` with a `period_date` column: the last day of the month of each row.

```python
from datetime import date

import polars as pl

from finnet_analytics import filter_up_to_cutoff, window_up_to_cutoff

panel = pl.DataFrame(
    {
        "period_date": [date(2019, 6, 30), date(2019, 7, 31), date(2019, 8, 31)],
        "deposits": [100.0, 102.0, 71.0],
    }
)

filter_up_to_cutoff(panel, date(2019, 7, 31))  # June and July
window_up_to_cutoff(panel, date(2019, 7, 31), months=1)  # July
```

`cutoff_date` has no default. What would give a wrong answer in silence is an error:

| Error | When |
|---|---|
| `InvalidPeriodError` | there is no `period_date`, it is not a date, it is empty, or it is not the last day of its month |
| `NoDataError` | nothing on or before the cutoff, or a month missing in a window |
| `CutoffViolationError` | a month after the cutoff is asked for, with `require_period` |

## What is inside

Each folder uses only those before it.

| Folder | What it has |
|---|---|
| `contracts` | the three documents of the engine, 1.1: `InstitutionMarginSnapshot`, `StressSpec` and `EnsembleContagionSummary` |
| `cutoff` | the functions above |
| `connectors` | `RegulatoryConnector`, the interface of every source, with `BcraConnector` and `SyntheticConnector` |
| `runners` | `run`, one stress test, and `run_curve`, a scenario at every size |
| `summaries` | `frontier` and `curve_table`, what a curve answers |

## Work on it

It needs [`uv`](https://docs.astral.sh/uv/), which brings Python 3.12 and the versions of `uv.lock`:

```powershell
uv sync --locked
uv run pytest --cov
```

It fails below 90 % covered, lines and branches together.

**A new function that takes or returns a panel or balance sheets, or asks for a month,** takes a `cutoff_date`, has its types written, and adds its case to `CASES` in `tests/test_lookahead.py`, or to `CASES_WITH_FILES` if it reads files. That test alters at random everything after the cutoff and asks for the same output. Without the case, the tests fail.

The three reference tables of `connectors/bcra/tables/` carry verified SHA-256 fingerprints and are checked by the test suite.

The tests with the real files run only with `FINNET_DATA_DIR`, and compare with more if `FINNET_PANEL_DIR`, `FINNET_TOTALS` and `FINNET_SPEC` are there. See `tests/test_bcra_panel.py`.

## License & Citation

Licensed under the **Apache License, Version 2.0** (see [`LICENSE`](https://github.com/chozco/finnet-analytics/blob/main/LICENSE)).
Redistributions in source or binary form must retain the attribution notices in [`NOTICE`](https://github.com/chozco/finnet-analytics/blob/main/NOTICE) per Section 4(d) of the License.
If you use or build upon this software in research, benchmarks, or derivative tools, please cite it using the metadata in [`CITATION.cff`](https://github.com/chozco/finnet-analytics/blob/main/CITATION.cff).
