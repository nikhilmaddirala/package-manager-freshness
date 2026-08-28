#!/usr/bin/env python3
"""Reproduce and optionally verify the checked-in fixed-cutoff example."""

from __future__ import annotations

import argparse
import filecmp
import subprocess
import sys
import tempfile
from contextlib import nullcontext
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
INPUT = ROOT / "examples" / "fixed-cutoff" / "input"
EXAMPLE = ROOT / "examples" / "fixed-cutoff"
EXPECTED = EXAMPLE / "expected"


def run(*arguments: str) -> None:
    subprocess.run([sys.executable, *arguments], cwd=ROOT, check=True)


def generated_files(output: Path) -> dict[Path, Path]:
    return {
        output / "selection" / "repository_decisions.csv": EXPECTED / "repository_decisions.csv",
        output / "selection" / "project_decisions.csv": EXPECTED / "project_decisions.csv",
        output / "transitions.tsv": EXPECTED / "transitions.tsv",
        output / "validation.json": EXPECTED / "validation.json",
        output / "analysis" / "measurements.csv": EXPECTED / "measurements.csv",
        output / "analysis" / "unadopted-releases.csv": EXPECTED / "unadopted-releases.csv",
        output / "analysis" / "leaderboard.csv": EXPECTED / "leaderboard.csv",
        output / "analysis" / "run_metadata.json": EXPECTED / "run_metadata.json",
        output / "report.md": EXAMPLE / "report.md",
    }


def reproduce(output: Path) -> None:
    selection = output / "selection"
    analysis = output / "analysis"
    run(
        "scripts/freshness.py", "select",
        "--repositories", str(INPUT / "repositories.tsv"),
        "--project-repositories", str(INPUT / "project-repositories.tsv"),
        "--output", str(selection),
    )
    run(
        "scripts/freshness.py", "transitions",
        "--project-decisions", str(selection / "project_decisions.csv"),
        "--observations", str(INPUT / "observations.tsv"),
        "--start", "2026-01-01T00:00:00Z",
        "--cutoff", "2026-02-01T00:00:00Z",
        "--output", str(output / "transitions.tsv"),
    )
    run(
        "scripts/freshness.py", "validate",
        "--repository-decisions", str(selection / "repository_decisions.csv"),
        "--project-decisions", str(selection / "project_decisions.csv"),
        "--source-decisions", str(INPUT / "source-decisions.csv"),
        "--releases", str(INPUT / "upstream-releases.csv"),
        "--transitions", str(output / "transitions.tsv"),
        "--output", str(output / "validation.json"),
    )
    run(
        "scripts/freshness.py", "analyze",
        "--project-decisions", str(selection / "project_decisions.csv"),
        "--releases", str(INPUT / "upstream-releases.csv"),
        "--transitions", str(output / "transitions.tsv"),
        "--validation", str(output / "validation.json"),
        "--start", "2026-01-01T00:00:00Z",
        "--cutoff", "2026-02-01T00:00:00Z",
        "--output", str(analysis),
    )
    run(
        "scripts/render_report.py",
        "--leaderboard", str(analysis / "leaderboard.csv"),
        "--run-metadata", str(analysis / "run_metadata.json"),
        "--validation", str(output / "validation.json"),
        "--repository-decisions", str(selection / "repository_decisions.csv"),
        "--project-decisions", str(selection / "project_decisions.csv"),
        "--source-decisions", str(INPUT / "source-decisions.csv"),
        "--unadopted-releases", str(analysis / "unadopted-releases.csv"),
        "--output", str(output / "report.md"),
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true", help="compare output with checked-in expected files")
    parser.add_argument("--output", type=Path, help="write generated files to this empty directory")
    args = parser.parse_args()
    if args.output:
        if args.output.exists() and any(args.output.iterdir()):
            raise SystemExit(f"output directory must be empty: {args.output}")
        args.output.mkdir(parents=True, exist_ok=True)
        context = nullcontext(args.output)
    else:
        context = tempfile.TemporaryDirectory(prefix="package-manager-freshness-")
    with context as directory:
        output = Path(directory)
        reproduce(output)
        if args.check:
            mismatches = [
                f"{actual} != {expected}"
                for actual, expected in generated_files(output).items()
                if not expected.exists() or not filecmp.cmp(actual, expected, shallow=False)
            ]
            if mismatches:
                raise SystemExit("sample output mismatch:\n" + "\n".join(mismatches))
            print("sample output matches checked-in expected files")
        else:
            print(f"sample output written to {output}")


if __name__ == "__main__":
    main()
