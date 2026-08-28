# Package-manager freshness report

Transition window: `2026-01-01T00:00:00+00:00` to `2026-02-01T00:00:00+00:00`.

This report starts with explicit package-manager transitions inside the study window. They are extracted from Repology's ordered repository event stream: a later observed Y after X establishes the observed X → Y state change. Independently resolved upstream timestamps are used only to calculate each transition's lag. It is not a measure of maintainer pull-request duration or binary-cache availability.

## Run summary

- Validation gate: **passed**.
- Top-100 repositories inspected: **100**.
- Selected rolling repositories: **4**.
- Selected projects: **1**.
- Projects with a resolved upstream clock: **1**.
- Projects without a supported release clock: **0**.
- Projects whose source lookup errored: **0**.
- Repositories reported: **4**.

## Repository comparison

All lag values are hours. p50 is the median. The table is easiest to read as: how long did this repository take, for the updates where we could identify both the upstream release time and the repository transition?

| Rank | Repository | p10 | p25 | p50 | p75 | p90 | Usable lags | Missing clock/match | Not adopted |
|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | arch | 12.0 | 12.0 | 12.0 | 12.0 | 12.0 | 1 | 0 | 1 |
| 2 | nix_unstable | 24.0 | 24.0 | 24.0 | 24.0 | 24.0 | 1 | 0 | 1 |
| 3 | homebrew | 30.0 | 30.0 | 30.0 | 30.0 | 30.0 | 1 | 1 | 1 |
| 4 | gentoo | 48.0 | 48.0 | 48.0 | 48.0 | 48.0 | 1 | 0 | 1 |

## Interpretation constraints

- The leaderboard is descriptive; repositories with few scored transitions should not be treated as directly comparable.
- `Usable lags` are the transitions included in the percentile calculation.
- `Missing clock/match` means we saw the repository change, but could not reliably connect it to an upstream release timestamp; those rows are excluded from the percentiles.
- `Not adopted` means an upstream release occurred during the window but no matching repository transition was observed.
- A single Repology version observation is not treated as proof of an X → Y transition; the report requires an earlier X followed by a later Y.
- Source lookup errors are retained in `source-decisions.csv`; they are not silently treated as successful clocks.
- The complete machine-readable results remain in `leaderboard.csv`, `measurements.csv`, `transitions.tsv`, `unadopted-releases.csv`, and `source-decisions.csv` beside this report.

## Upstream releases not seen in a repository

These are upstream releases published during the study window for which no matching repository transition was observed during the same window. They are not assigned a lag value.

| Repository | Releases not seen |
|---|---:|
| arch | 1 |
| gentoo | 1 |
| homebrew | 1 |
| nix_unstable | 1 |
