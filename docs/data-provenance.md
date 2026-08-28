# Data provenance

The public boundary separates reusable analysis from full-data acquisition.

## Checked-in example

`examples/fixed-cutoff/` is a synthetic, rights-safe regression fixture. Its
repository names, versions, timestamps, release clocks, and source URLs use
example values and are not claims about live package repositories. The
`synthetic_fixture` provenance value makes that boundary machine-readable.

The expected report is generated from the fixture and must remain byte-for-byte
reproducible with `python3 scripts/reproduce_sample.py --check`.

## External full-data runs

A full run may use the following external sources:

1. Repology repository statistics and repository-event exports for repository
   selection and observed package state transitions.
2. GitHub Releases or tags for upstream release clocks when a canonical
   upstream repository is resolved without ambiguity.
3. Native registry publication metadata for packages whose canonical upstream
   clock is the registry itself.

For every run, record:

- an inclusive UTC start and cutoff;
- the source URL, export timestamp, or source revision for each input;
- repository-selection and upstream-source decisions;
- the timestamp method and URL for every scored release clock;
- the validation artifact and any manual audit sample; and
- the generated output filenames and their hashes if the run is retained.

## Caches and sensitive inputs

API responses and Repology dumps can be large or contain local operational
context. Keep them in an untracked, access-controlled acquisition directory.
Do not commit credentials, authorization headers, caches, private dumps, or
machine-specific paths. The resolver caches are an optimization only; deleting
them must not change the analysis result when the same source inputs are
available.

## Interpretation boundary

An unscored transition remains in the audit output when its upstream clock is
missing, ambiguous, or inconsistent. An upstream release with no observed
repository transition is reported as unadopted rather than assigned a guessed
lag. Neither result supports a claim about all package versions or all users.
