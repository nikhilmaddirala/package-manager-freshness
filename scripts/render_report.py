#!/usr/bin/env python3
"""Render the validated leaderboard into a human-readable Markdown report."""

from __future__ import annotations

import argparse
import csv
import json
from collections import Counter
from pathlib import Path


def read_csv(path: Path):
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def hours(value: str | None) -> str:
    if value in (None, ""):
        return "—"
    return f"{float(value):.1f}"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--leaderboard", type=Path, required=True)
    parser.add_argument("--run-metadata", type=Path, required=True)
    parser.add_argument("--validation", type=Path, required=True)
    parser.add_argument("--repository-decisions", type=Path, required=True)
    parser.add_argument("--project-decisions", type=Path, required=True)
    parser.add_argument("--source-decisions", type=Path, required=True)
    parser.add_argument("--unadopted-releases", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    leaderboard = read_csv(args.leaderboard)
    repositories = read_csv(args.repository_decisions)
    projects = read_csv(args.project_decisions)
    sources = read_csv(args.source_decisions)
    unadopted = read_csv(args.unadopted_releases)
    metadata = json.loads(args.run_metadata.read_text(encoding="utf-8"))
    validation = json.loads(args.validation.read_text(encoding="utf-8"))

    ranked = list(leaderboard)
    ranked.sort(
        key=lambda row: (
            float(row["p50_lag_hours"])
            if row.get("p50_lag_hours")
            else float("inf"),
            row["repository"],
        )
    )
    selected_repositories = [
        row for row in repositories if row.get("selected") == "true"
    ]
    selected_projects = [row for row in projects if row.get("selected") == "true"]
    resolved_sources = [row for row in sources if row.get("status") == "resolved"]
    no_clock_sources = [
        row for row in sources if row.get("status") == "no_release_clock"
    ]
    error_sources = [row for row in sources if row.get("status") == "error"]

    lines = [
        "# Package-manager freshness report",
        "",
        f"Transition window: `{metadata.get('start')}` to `{metadata.get('cutoff')}`.",
        "",
        "This report starts with explicit package-manager transitions inside the "
        "study window. They are extracted from Repology's ordered repository "
        "event stream: a later observed Y after X establishes the observed "
        "X → Y state change. Independently resolved upstream timestamps are "
        "used only to calculate each transition's lag. It is not a measure of "
        "maintainer pull-request duration or binary-cache availability.",
        "",
        "## Run summary",
        "",
        f"- Validation gate: **{validation.get('status', 'unknown')}**.",
        f"- Top-100 repositories inspected: **{len([row for row in repositories if row.get('top100_rank')])}**.",
        f"- Selected rolling repositories: **{len(selected_repositories)}**.",
        f"- Selected projects: **{len(selected_projects)}**.",
        f"- Projects with a resolved upstream clock: **{len(resolved_sources)}**.",
        f"- Projects without a supported release clock: **{len(no_clock_sources)}**.",
        f"- Projects whose source lookup errored: **{len(error_sources)}**.",
        f"- Repositories reported: **{len(ranked)}**.",
        "",
        "## Repository comparison",
        "",
        "All lag values are hours. p50 is the median. The table is easiest to "
        "read as: how long did this repository take, for the updates where "
        "we could identify both the upstream release time and the repository "
        "transition?",
        "",
        "| Rank | Repository | p10 | p25 | p50 | p75 | p90 | Usable lags | Missing clock/match | Not adopted |",
        "|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for rank, row in enumerate(ranked, start=1):
        lines.append(
            "| {rank} | {repository} | {p10} | {p25} | {p50} | {p75} | {p90} | "
            "{scored} | {unscored} | {unadopted} |".format(
                rank=rank,
                repository=row["repository"],
                p10=hours(row.get("p10_lag_hours")),
                p25=hours(row.get("p25_lag_hours")),
                p50=hours(row.get("p50_lag_hours")),
                p75=hours(row.get("p75_lag_hours")),
                p90=hours(row.get("p90_lag_hours")),
                scored=row.get("scored_transitions", "0"),
                unscored=row.get("unscored_transitions", "0"),
                unadopted=row.get("unadopted_releases", "0"),
            )
        )
    if not ranked:
        lines.append("| — | No repository had results. | — | — | — | — | — | 0 | 0 | 0 |")

    lines.extend(
        [
            "",
            "## Interpretation constraints",
            "",
            "- The leaderboard is descriptive; repositories with few scored transitions should not be treated as directly comparable.",
            "- `Usable lags` are the transitions included in the percentile calculation.",
            "- `Missing clock/match` means we saw the repository change, but could not reliably connect it to an upstream release timestamp; those rows are excluded from the percentiles.",
            "- `Not adopted` means an upstream release occurred during the window but no matching repository transition was observed.",
            "- A single Repology version observation is not treated as proof of an X → Y transition; the report requires an earlier X followed by a later Y.",
            "- Source lookup errors are retained in `source-decisions.csv`; they are not silently treated as successful clocks.",
            "- The complete machine-readable results remain in `leaderboard.csv`, `measurements.csv`, `transitions.tsv`, `unadopted-releases.csv`, and `source-decisions.csv` beside this report.",
            "",
            "## Upstream releases not seen in a repository",
            "",
            "These are upstream releases published during the study window for which no matching repository transition was observed during the same window. They are not assigned a lag value.",
            "",
            "| Repository | Releases not seen |",
            "|---|---:|",
            *[
                f"| {repository} | {count} |"
                for repository, count in sorted(
                    Counter(row["repository"] for row in unadopted).items()
                )
            ],
            "",
        ]
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    main()
