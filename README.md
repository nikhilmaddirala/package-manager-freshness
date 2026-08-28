# Package-manager freshness

How quickly do rolling package repositories adopt upstream releases?

This project measures the time between an upstream release and a package
repository's observed update from version `X` to version `Y`. It measures
package-repository update lag—not pull-request duration, build time,
binary-cache availability, or installation availability.

## Reproduce the checked-in example

The fixed-cutoff example uses a small synthetic fixture. It contains no
private dump, credential, cache, or network dependency:

```sh
python3 -m unittest discover -s tests -v
python3 scripts/reproduce_sample.py --check
```

The resulting report is [examples/fixed-cutoff/report.md](examples/fixed-cutoff/report.md).
Its inputs and expected machine-readable outputs are kept beside it so the
example is auditable without treating synthetic values as live measurements.

## Full-data workflow

Full-data acquisition is an explicit external step. The extraction and
normalization scripts accept Repology exports and produce stable inputs for
the analyzer, while the GitHub and native-registry clients use opt-in local
caches. See [docs/data-provenance.md](docs/data-provenance.md) for source,
timestamp, cache, and retention requirements.

The project does not publish the previous local acquisition dump or present a
local snapshot as universal truth. A full run must record its cutoff, source
revisions or URLs, selection decisions, release-clock provenance, validation
gate, and generated audit outputs.

## How the study works

```text
select the top 100 Repology repositories
        ↓
keep rolling/development repositories
        ↓
keep projects present in at least 25% of them
        ↓
derive observed X → Y transitions
        ↓
match Y to upstream release timestamps
        ↓
summarize lag distributions
```

The selection, matching, interval, censoring, and output rules are defined in
[docs/methodology.md](docs/methodology.md).

## Project layout

```text
README.md                         public quickstart and scope
docs/methodology.md               study definition and reproducibility rules
docs/data-provenance.md           full-data source and retention contract
examples/fixed-cutoff/            synthetic inputs and reproducible report
scripts/                          extraction, analysis, and report commands
src/package_manager_freshness/    reusable analysis logic
tests/                            automated checks
```

## License

The code and documentation are released under the MIT License. Fixture data
is synthetic and marked as such in its provenance metadata.
