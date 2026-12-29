# `finnet-analytics`

Regulatory balance sheets for `finnet-core`, cut at a date so that no result looks ahead. It is being built: today it has the temporal cutoff and the type of the contract. The connector of the BCRA, the runs and their summaries come next.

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
| `contracts` | `InstitutionMarginSnapshot` 1.1, the balance sheets that the engine reads |
| `cutoff` | the functions above |
| `connectors` | `RegulatoryConnector`, the interface of every source. No source yet |
| `runners`, `summaries` | nothing yet |

## Work on it

It needs [`uv`](https://docs.astral.sh/uv/), which brings Python 3.12 and the versions of `uv.lock`.

```powershell
uv sync --locked
uv run pytest --cov
```

It fails below 90 % covered, lines and branches together.

**A new function that takes or returns a panel or balance sheets, or asks for a month,** takes a `cutoff_date`, has its types written, and adds its case to `CASES` in `tests/test_lookahead.py`. That test alters at random everything after the cutoff and asks for the same output. Without the case, the tests fail.

## License & Citation

Licensed under the **Apache License, Version 2.0** (see [`LICENSE`](LICENSE)).
Redistributions in source or binary form must retain the attribution notices in [`NOTICE`](NOTICE) per Section 4(d) of the License.
If you use or build upon this software in research, benchmarks, or derivative tools, please cite it using the metadata in [`CITATION.cff`](CITATION.cff).
