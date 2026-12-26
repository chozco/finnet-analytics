# `finnet-analytics`

Python regulatory balance-sheet pipelines, mandatory `cutoff_date` anti-leakage guards, and Monte Carlo ensemble statistics driving `finnet-core`.

## Responsibilities

1. **Regulatory adapters (`connectors.py`)**: Clean ingestion from public central-bank balance sheets (e.g. BCRA monthly snapshots, FDIC Call Reports, synthetic benchmarks) into canonical `InstitutionMarginSnapshot` schemas.
2. **Temporal integrity (`cutoff.py`)**: Mandatory `cutoff_date` parameter across all normalizations, historical standardizations, and threshold calibrations.
3. **Ensemble evaluation**: Confidence intervals (95 % bands), group-level aggregations (avoiding individual commercial bank judgments), and baseline comparisons.

## Tests

```powershell
pytest
```

## License & Citation

Licensed under the **Apache License, Version 2.0** (see [`LICENSE`](LICENSE)).  
Redistributions in source or binary form must retain the attribution notices in [`NOTICE`](NOTICE) per Section 4(d) of the License.  
If you use or build upon this software in research, benchmarks, or derivative tools, please cite it using the metadata in [`CITATION.cff`](CITATION.cff).
