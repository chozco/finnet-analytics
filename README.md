# `finnet-analytics`

Regulatory balance sheets for `finnet-core`, cut at a date so that no result looks ahead. It is being built: today it has the temporal cutoff, the balance sheets of the BCRA from 1998 to 2026 and a connector with made-up ones. The runs and their summaries come next.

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

## The BCRA

The balance sheets come from one file of the central bank of Argentina, and the group of each bank from 25 editions of the same publication. They are 391 MB, and git does not have them. In PowerShell:

```powershell
$table = "src\finnet_analytics\connectors\bcra\tables\bcra-files.csv"
New-Item -ItemType Directory -Force data\raw\bcra | Out-Null
Import-Csv $table | ForEach-Object {
  $file = "data\raw\bcra\$($_.archive)"
  if (-not (Test-Path $file)) { curl.exe -sS --fail -A "Mozilla/5.0" -o $file $_.url }
}
uv run --script tools\extract_bcra.py $table data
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
| `contracts` | `InstitutionMarginSnapshot` 1.1, the balance sheets that the engine reads, with the rules that they follow |
| `cutoff` | the functions above |
| `connectors` | `RegulatoryConnector`, the interface of every source, with `BcraConnector` and `SyntheticConnector` |
| `runners`, `summaries` | nothing yet |

## Work on it

It needs [`uv`](https://docs.astral.sh/uv/), which brings Python 3.12 and the versions of `uv.lock`.

```powershell
uv sync --locked
uv run pytest --cov
```

It fails below 90 % covered, lines and branches together.

**A new function that takes or returns a panel or balance sheets, or asks for a month,** takes a `cutoff_date`, has its types written, and adds its case to `CASES` in `tests/test_lookahead.py`, or to `CASES_WITH_FILES` if it reads files. That test alters at random everything after the cutoff and asks for the same output. Without the case, the tests fail.

The three tables of `connectors/bcra/tables/` are copies of the ones of the project's logbook, where they are reviewed. They are not corrected here.

The tests with the real files run only with `FINNET_DATA_DIR`, and compare with more if `FINNET_PANEL_DIR`, `FINNET_TOTALS` and `FINNET_SPEC` are there. See `tests/test_bcra_panel.py`.

## License & Citation

Licensed under the **Apache License, Version 2.0** (see [`LICENSE`](LICENSE)).
Redistributions in source or binary form must retain the attribution notices in [`NOTICE`](NOTICE) per Section 4(d) of the License.
If you use or build upon this software in research, benchmarks, or derivative tools, please cite it using the metadata in [`CITATION.cff`](CITATION.cff).
