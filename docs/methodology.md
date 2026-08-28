# Methodology

This document is the analysis contract. The checked-in
[`examples/fixed-cutoff/`](../examples/fixed-cutoff/) dataset is synthetic and
exists to exercise this contract; it is not a live package-repository census.

## Research question

When upstream publishes version `Y` after version `X`, how long does a
package repository take to make the corresponding `X → Y` update?

This measures update lag for package repositories. It is not a measure of
maintainer pull-request duration, build time, binary-cache availability, or
whether users can install the package.

## Observation window

The study uses a fixed window `[start, cutoff]`, normally the 365 days ending
at an explicitly recorded cutoff. The window applies to the package-manager
transition timestamp, not to the upstream release timestamp.

For example, if upstream released `Y` before `start` but a repository changed
from `X` to `Y` during the window, that transition is included. If upstream
released `Y` during the window but the repository never made an observed
`X → Y` transition, that upstream release creates no row.

## Repository population

The repository population is selected mechanically:

1. Read Repology's repository statistics.
2. Sort all repositories descending by `num_metapackages_newest`.
3. Take the first 100 rows.
4. Exclude canonical upstream registries.
5. Exclude stable, LTS, oldstable, frozen, and versioned release channels.
6. Retain channels whose names or descriptions identify them as unstable,
   testing, rolling, edge, current, rawhide, tumbleweed, cooker, or
   development channels, or whose repository family is inherently
   latest-oriented (for example, an unversioned Homebrew, Arch, or ports
   repository).
7. Emit every decision and its reason to a manifest.

The classifier uses token-aware matching, so `unstable` is not rejected just
because it contains the substring `stable`.

## Project population

After the repository population is frozen:

1. Enumerate Repology projects represented in the selected repositories.
2. Keep projects represented in at least 25% of selected repositories,
   rounding upward.
3. Resolve the upstream source automatically from Repology metadata.
4. Resolve an upstream release clock through the ladder below.

There is no hand-maintained project list. A project remains in the audit
corpus even when some transitions cannot be scored; those transitions are
reported as unscored rather than silently removed.

## Upstream-clock ladder

For each transition's `to_version`, use the first trustworthy matching clock:

1. GitHub Release `published_at` for the canonical upstream repository.
2. Native registry publication metadata when that registry is canonical.
3. A matching GitHub tag timestamp when no GitHub Release exists.
4. A structured upstream release feed or changelog with an unambiguous date.

Every timestamp stores its method and source URL. If no clock is available,
the transition remains in the dataset as unscored and does not contribute to
percentiles.

## Transition input

The analyzer consumes explicit package-manager transitions:

```text
project, repository, from_version, to_version, transition_at

Optional audit fields are `source_url` and `source_revision`.
```

The implementation uses Repology's repository event stream as the trusted
event stream. It groups version-bearing observations by project and repository,
orders them by event timestamp, carries forward the prior observed version,
and emits `X → Y` only when a later event changes the version. Repeated `X`
observations do not create rows, and one isolated observation of `Y` does not
create a transition. `ignored` events are excluded because they represent a
Repology filtering decision rather than a package state.

Each generated transition retains the Repology event ID as `source_revision`
and a project-version URL as `source_url`. This is an observed repository
state transition, not a source-commit timestamp; the timestamp resolution is
the Repology event resolution (normally 600 seconds). A future implementation
can replace this input with package-repository commit history without changing
the lag calculation.

For each explicit transition:

- include it when `start <= transition_at <= cutoff`;
- retain both raw versions and reject identical `from_version`/`to_version`
  pairs as invalid input;
- match only `to_version` to the upstream release clock;
- calculate `lag_hours = transition_at - released_at`;
- retain the transition as unscored when the upstream clock is missing, the
  version match is ambiguous, or the timestamps are inconsistent;
- do not create a lag row for an upstream release with no observed
  transition; list that release separately as unadopted during the window;
A transition timestamp is treated as the timestamp supplied by the source, and
all usable lags are ordinary point values in hours.

## Repository result fields

Each repository result contains:

| Field | Meaning |
| --- | --- |
| `p10_lag_hours` | 10th percentile of scored transition lags. |
| `p25_lag_hours` | 25th percentile of scored transition lags. |
| `p50_lag_hours` | Median scored transition lag. |
| `p75_lag_hours` | 75th percentile of scored transition lags. |
| `p90_lag_hours` | 90th percentile of scored transition lags. |
| `package_manager_transitions` | Observed transitions in the study window. |
| `scored_transitions` | Transitions with a trustworthy upstream timestamp and version match. |
| `unscored_transitions` | Transitions lacking a trustworthy clock or unambiguous match. |
| `unadopted_releases` | Upstream releases published in the window with no matching repository transition in the window. |

Percentiles are calculated only over scored transitions. Upstream timestamp
provenance and source links remain in the row-level measurements for audit;
they are not separate headline metrics.

## Validation gates

Before scaling:

1. Verify the top-100 selection against the Repology statistics snapshot.
2. Inspect the complete repository-classification manifest.
3. Validate the 25% project threshold against the selected repository count.
4. Audit upstream URL resolution and release-clock provenance.
5. Validate that every transition has distinct old/new versions and a
   transition timestamp.
6. Manually inspect a bounded sample of transitions, version matches, and
   source links.
7. Confirm that no repository is being used as its own upstream clock.

The `freshness.py validate` command performs the mechanical checks and writes
a JSON gate artifact. The analyzer requires that artifact to have status
`passed` before writing results. Manual source and transition inspection
remains a review step recorded alongside the run.

## Reproduction boundary

The public repository contains only the analyzer, its tests, a small synthetic
fixture, and the expected output from that fixture. Full Repology exports,
API responses, caches, and generated large reports remain external run
artifacts. They may be used locally for a dated study when their source,
cutoff, revision, and retention policy are recorded, but they are not implied
by this repository or required by its tests.
