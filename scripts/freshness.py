#!/usr/bin/env python3
"""CLI for repository selection, GitHub release resolution, and analysis."""

from __future__ import annotations

import argparse
import csv
import json
import math
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from package_manager_freshness.core import (  # noqa: E402
    ProjectDecision,
    ProjectRepository,
    Repository,
    Observation,
    Transition,
    UpstreamRelease,
    analyze,
    build_transitions,
    build_unadopted_releases,
    json_metadata,
    merge_release_candidates,
    normalize_version,
    parse_datetime,
    select_projects,
    select_repositories,
    summarize,
)
from package_manager_freshness.github import (  # noqa: E402
    GitHubReleaseClient,
    choose_canonical_repository,
    find_github_repositories,
)
from package_manager_freshness.registries import (  # noqa: E402
    RegistryClient,
    native_registry_for,
)


def read_rows(path: Path, delimiter: str = "\t"):
    with path.open(newline="", encoding="utf-8") as handle:
        yield from csv.DictReader(handle, delimiter=delimiter)


def write_rows(path: Path, rows, fieldnames, delimiter: str = ","):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=fieldnames,
            delimiter=delimiter,
            lineterminator="\n",
        )
        writer.writeheader()
        writer.writerows(rows)


def load_repositories(path: Path) -> tuple[list[Repository], dict[str, str]]:
    result = []
    ids = {}
    for row in read_rows(path):
        newest = row.get("num_metapackages_newest") or row.get("newest_projects") or "0"
        repository = Repository(
            name=row["name"],
            newest_projects=int(newest),
            description=row.get("desc") or row.get("description") or "",
            metadata=json_metadata(row.get("metadata")),
        )
        result.append(repository)
        if row.get("id"):
            ids[row["id"]] = repository.name
    return result, ids


def command_select(args):
    repositories, repository_ids = load_repositories(Path(args.repositories))
    decisions = select_repositories(repositories)
    selected = [item.repository.name for item in decisions if item.selected]
    relations = []
    for row in read_rows(Path(args.project_repositories)):
        repository = row.get("repository") or repository_ids.get(row.get("repository_id", ""))
        if row.get("effname") and repository:
            relations.append(ProjectRepository(row["effname"], repository))
    project_decisions = select_projects(relations, selected)
    output = Path(args.output)
    output.mkdir(parents=True, exist_ok=True)
    write_rows(
        output / "repository_decisions.csv",
        [
            {
                "top100_rank": item.top100_rank or "",
                "repository": item.repository.name,
                "newest_projects": item.repository.newest_projects,
                "selected": str(item.selected).lower(),
                "reason": item.reason,
            }
            for item in decisions
        ],
        ["top100_rank", "repository", "newest_projects", "selected", "reason"],
    )
    write_rows(
        output / "project_decisions.csv",
        [
            {
                "project": item.project,
                "repository_count": len(item.repositories),
                "repositories": ",".join(item.repositories),
                "threshold": item.threshold,
                "selected": str(item.selected).lower(),
                "reason": item.reason,
            }
            for item in project_decisions
        ],
        ["project", "repository_count", "repositories", "threshold", "selected", "reason"],
    )
    print(f"selected repositories: {len(selected)}")
    print(f"selected projects: {sum(item.selected for item in project_decisions)}")


def load_releases(path: Path) -> list[UpstreamRelease]:
    return [
        UpstreamRelease(
            project=row["project"],
            version=row["version"],
            normalized_version=row.get("normalized_version") or None,
            released_at=parse_datetime(row.get("released_at")),
            provenance=row.get("provenance") or "unknown",
            source_url=row.get("source_url") or "",
        )
        for row in read_rows(path, delimiter=",")
    ]


def load_transitions(path: Path) -> list[Transition]:
    """Load explicit X -> Y package-manager changes from a trusted source."""

    return [
        Transition(
            project=row["project"],
            repository=row["repository"],
            from_version=row["from_version"],
            to_version=row["to_version"],
            transition_at=parse_datetime(row["transition_at"]),
            resolution_seconds=int(row.get("resolution_seconds") or 600),
            source_url=row.get("source_url") or "",
            source_revision=row.get("source_revision") or "",
        )
        for row in read_rows(path)
    ]


def load_observations(
    path: Path, selected_pairs: set[tuple[str, str]] | None = None
) -> list[Observation]:
    observations = []
    for row in read_rows(path):
        if selected_pairs and (row["project"], row["repository"]) not in selected_pairs:
            continue
        observations.append(
            Observation(
                project=row["project"],
                repository=row["repository"],
                version=row["version"],
                observed_at=parse_datetime(row["observed_at"]),
                event_type=row.get("event_type") or "",
                resolution_seconds=int(row.get("resolution_seconds") or 600),
                source_revision=row.get("source_revision") or "",
            )
        )
    return observations


def load_project_decisions(path: Path) -> list[ProjectDecision]:
    return [
        ProjectDecision(
            project=row["project"],
            repositories=tuple(filter(None, row["repositories"].split(","))),
            selected=row["selected"].lower() == "true",
            threshold=int(row["threshold"]),
            reason=row["reason"],
        )
        for row in read_rows(path, delimiter=",")
    ]


def command_analyze(args):
    validation = json.loads(Path(args.validation).read_text(encoding="utf-8"))
    if validation.get("status") != "passed":
        raise SystemExit(f"validation did not pass: {args.validation}")
    project_decisions = load_project_decisions(Path(args.project_decisions))
    cutoff = parse_datetime(args.cutoff)
    start = parse_datetime(args.start) if args.start else None
    releases = load_releases(Path(args.releases))
    transitions = load_transitions(Path(args.transitions))
    measurements = analyze(
        project_decisions,
        releases,
        transitions,
        cutoff=cutoff,
        start=start,
    )
    output = Path(args.output)
    output.mkdir(parents=True, exist_ok=True)
    write_rows(
        output / "measurements.csv",
        [
            {
                "project": item.project,
                "repository": item.repository,
                "from_version": item.from_version,
                "to_version": item.to_version,
                "status": item.status,
                "reason": item.reason,
                "released_at": item.released_at.isoformat() if item.released_at else "",
                "transition_at": item.transition_at.isoformat() if item.transition_at else "",
                "provenance": item.provenance,
                "lag_hours": item.lag_hours if item.lag_hours is not None else "",
                "transition_source_url": item.transition_source_url,
                "transition_source_revision": item.transition_source_revision,
            }
            for item in measurements
        ],
        ["project", "repository", "from_version", "to_version", "status", "reason",
         "released_at", "transition_at", "provenance", "lag_hours",
         "transition_source_url", "transition_source_revision"],
    )
    selected_repositories = sorted(
        {
            repository
            for item in project_decisions
            if item.selected
            for repository in item.repositories
        }
    )
    unadopted_releases = build_unadopted_releases(
        project_decisions, releases, transitions, start, cutoff
    )
    write_rows(
        output / "unadopted-releases.csv",
        [
            {
                "project": item.project,
                "repository": item.repository,
                "version": item.version,
                "released_at": item.released_at.isoformat(),
                "provenance": item.provenance,
                "source_url": item.source_url,
            }
            for item in unadopted_releases
        ],
        ["project", "repository", "version", "released_at", "provenance", "source_url"],
    )
    summaries = summarize(measurements, selected_repositories, unadopted_releases)
    write_rows(output / "leaderboard.csv", summaries, list(summaries[0]) if summaries else ["repository"])
    (output / "run_metadata.json").write_text(
        json.dumps(
            {
                "start": start.isoformat() if start else None,
                "cutoff": cutoff.isoformat(),
                "project_decisions": len(project_decisions),
                "selected_projects": sum(item.selected for item in project_decisions),
                "transitions": len(measurements),
                "transition_source": "repology_observation_stream",
                "transition_resolution_seconds": 600,
                "unadopted_releases": len(unadopted_releases),
                "repositories": len(summaries),
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    print(f"measurements: {len(measurements)}")
    print(f"unadopted releases: {len(unadopted_releases)}")
    print(f"repositories: {len(summaries)}")


def command_transitions(args):
    """Convert a time-ordered observation stream into explicit X -> Y rows."""

    project_decisions = load_project_decisions(Path(args.project_decisions))
    start = parse_datetime(args.start)
    cutoff = parse_datetime(args.cutoff)
    selected_pairs = {
        (decision.project, repository)
        for decision in project_decisions
        if decision.selected
        for repository in decision.repositories
    }
    observations = load_observations(Path(args.observations), selected_pairs)
    transitions = build_transitions(project_decisions, observations, start, cutoff)
    write_rows(
        Path(args.output),
        [
            {
                "project": item.project,
                "repository": item.repository,
                "from_version": item.from_version,
                "to_version": item.to_version,
                "transition_at": item.transition_at.isoformat(),
                "resolution_seconds": item.resolution_seconds,
                "source_url": item.source_url,
                "source_revision": item.source_revision,
            }
            for item in transitions
        ],
        [
            "project", "repository", "from_version", "to_version",
            "transition_at", "resolution_seconds", "source_url",
            "source_revision",
        ],
        delimiter="\t",
    )
    print(f"transitions: {len(transitions)}")


def command_validate(args):
    errors = []
    repository_rows = list(read_rows(Path(args.repository_decisions), delimiter=","))
    ranks = sorted(
        int(row["top100_rank"])
        for row in repository_rows
        if row.get("top100_rank")
    )
    if ranks != list(range(1, 101)):
        errors.append("repository manifest does not contain exactly ranks 1..100")
    selected_repositories = {
        row["repository"]
        for row in repository_rows
        if row.get("selected", "").lower() == "true"
    }
    if not selected_repositories:
        errors.append("no rolling repositories selected")

    project_rows = list(read_rows(Path(args.project_decisions), delimiter=","))
    expected_threshold = max(1, math.ceil(len(selected_repositories) * 0.25))
    for row in project_rows:
        if int(row["threshold"]) != expected_threshold:
            errors.append(f"threshold mismatch for project {row['project']}")
            break
        project_repositories = set(filter(None, row["repositories"].split(",")))
        if not project_repositories <= selected_repositories:
            errors.append(f"project {row['project']} references unselected repository")
            break
    selected_projects = {
        row["project"]
        for row in project_rows
        if row.get("selected", "").lower() == "true"
    }
    if not project_rows or not selected_projects:
        errors.append("project selection produced no selected projects")

    source_rows = list(read_rows(Path(args.source_decisions), delimiter=","))
    source_projects = {row["project"] for row in source_rows}
    missing_sources = selected_projects - source_projects
    if missing_sources:
        errors.append(f"missing source decisions for {len(missing_sources)} projects")

    release_rows = list(read_rows(Path(args.releases), delimiter=","))
    allowed_provenance = {
        "github_release",
        "github_release_missing_timestamp",
        "pypi_release",
        "npm_release",
        "rubygems_release",
        "crates_io_release",
        "github_tag",
        "structured_feed",
        "repology_upstream",
        "synthetic_fixture",
    }
    invalid_provenance = {
        row.get("provenance", "") for row in release_rows
    } - allowed_provenance
    if invalid_provenance:
        errors.append(f"unknown release provenance: {sorted(invalid_provenance)}")

    transition_rows = list(read_rows(Path(args.transitions)))
    for row in transition_rows:
        if not row.get("from_version") or not row.get("to_version"):
            errors.append("transition is missing from_version or to_version")
            break
        if normalize_version(row["from_version"]) == normalize_version(row["to_version"]):
            errors.append("transition has identical from_version and to_version")
            break
        if not row.get("transition_at"):
            errors.append("transition is missing transition_at")
            break
        try:
            if parse_datetime(row["transition_at"]) is None:
                errors.append("transition has an invalid transition_at")
                break
        except ValueError:
            errors.append("transition has an invalid transition_at")
            break

    result = {
        "status": "passed" if not errors else "failed",
        "errors": errors,
        "top100_rows": len(ranks),
        "selected_repositories": len(selected_repositories),
        "projects": len(project_rows),
        "selected_projects": len(selected_projects),
        "release_rows": len(release_rows),
        "transition_rows": len(transition_rows),
    }
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))
    if errors:
        raise SystemExit(1)


def command_resolve_github(args):
    client = GitHubReleaseClient(args.cache)
    releases = []
    decisions = []
    candidates = {
        row["project"]: row
        for row in read_rows(Path(args.projects), delimiter=",")
    }
    if args.project_decisions:
        projects = []
        for row in read_rows(Path(args.project_decisions), delimiter=","):
            if row.get("selected", "").lower() == "true":
                projects.append(candidates.get(row["project"], {"project": row["project"]}))
    else:
        projects = list(candidates.values())
    for row in projects:
        metadata = row.get("metadata") or row.get("source_metadata") or ""
        try:
            metadata = json.loads(metadata)
        except json.JSONDecodeError:
            pass
        repositories = find_github_repositories(row.get("github_repository") or metadata)
        repository = choose_canonical_repository(row["project"], repositories)
        if not repository:
            decisions.append(
                {
                    "project": row["project"],
                    "github_repository": "",
                    "status": "unresolved",
                    "reason": (
                        "ambiguous GitHub repository candidates"
                        if len(repositories) > 1
                        else "no GitHub repository found in source metadata"
                    ),
                }
            )
            continue
        decisions.append(
            {
                "project": row["project"],
                "github_repository": repository,
                "status": "resolved",
                "reason": "GitHub repository metadata match",
            }
        )
        releases.extend(client.releases(row["project"], repository))
    output = Path(args.output)
    write_rows(
        output,
        [
            {
                "project": item.project,
                "version": item.version,
                "normalized_version": item.normalized,
                "released_at": item.released_at.isoformat() if item.released_at else "",
                "provenance": item.provenance,
                "source_url": item.source_url,
            }
            for item in releases
        ],
        ["project", "version", "normalized_version", "released_at", "provenance", "source_url"],
    )
    write_rows(
        output.with_name("source-decisions.csv"),
        decisions,
        ["project", "github_repository", "status", "reason"],
    )
    print(f"GitHub releases: {len(releases)}")


def selected_project_rows(projects_path: Path, decisions_path: str | None):
    candidates = {
        row["project"]: row
        for row in read_rows(projects_path, delimiter=",")
    }
    if not decisions_path:
        return list(candidates.values())
    return [
        candidates.get(row["project"], {"project": row["project"]})
        for row in read_rows(Path(decisions_path), delimiter=",")
        if row.get("selected", "").lower() == "true"
    ]


def command_resolve_upstream(args):
    github = GitHubReleaseClient(args.github_cache)
    registry = RegistryClient(args.registry_cache)
    def resolve_one(row):
        project = row["project"]
        metadata = row.get("metadata") or row.get("source_metadata") or ""
        try:
            metadata = json.loads(metadata)
        except json.JSONDecodeError:
            pass
        repositories = find_github_repositories(row.get("github_repository") or metadata)
        github_repository = choose_canonical_repository(project, repositories) or ""
        native = native_registry_for(project)
        selected_releases = []
        selected_source = ""
        errors = []

        if github_repository:
            try:
                selected_releases = github.releases(project, github_repository)
                if selected_releases:
                    selected_source = "github_release"
            except Exception as error:  # keep the batch auditable and moving
                errors.append(f"GitHub: {type(error).__name__}: {error}")

        registry_releases = []
        if native:
            try:
                registry_releases = registry.releases(project)
            except Exception as error:  # keep the batch auditable and moving
                errors.append(f"registry: {type(error).__name__}: {error}")

        selected_releases = merge_release_candidates(
            selected_releases, registry_releases
        )
        if selected_releases:
            selected_source = "+".join(
                sorted({release.provenance for release in selected_releases})
            )

        if selected_releases:
            status = "resolved"
            reason = "; ".join(errors) if errors else "release clock resolved"
        elif errors:
            status = "error"
            reason = "; ".join(errors)
        else:
            status = "no_release_clock"
            reason = "no supported upstream release source returned releases"
        return selected_releases, {
            "project": project,
            "github_repository": github_repository,
            "github_candidates": "|".join(repositories),
            "registry": native[0] if native else "",
            "source": selected_source,
            "release_count": len(selected_releases),
            "status": status,
            "reason": reason,
        }

    projects = selected_project_rows(Path(args.projects), args.project_decisions)
    with ThreadPoolExecutor(max_workers=args.workers) as executor:
        results = list(executor.map(resolve_one, projects))
    releases = [release for result, _ in results for release in result]
    decisions = [decision for _, decision in results]

    output = Path(args.output)
    write_rows(
        output,
        [
            {
                "project": item.project,
                "version": item.version,
                "normalized_version": item.normalized,
                "released_at": item.released_at.isoformat() if item.released_at else "",
                "provenance": item.provenance,
                "source_url": item.source_url,
            }
            for item in releases
        ],
        ["project", "version", "normalized_version", "released_at", "provenance", "source_url"],
    )
    write_rows(
        output.with_name("source-decisions.csv"),
        decisions,
        [
            "project", "github_repository", "github_candidates", "registry", "source",
            "release_count", "status", "reason",
        ],
    )
    print(f"upstream releases: {len(releases)}")
    print(f"resolved projects: {sum(item['status'] == 'resolved' for item in decisions)}")


def parser():
    root = argparse.ArgumentParser()
    sub = root.add_subparsers(dest="command", required=True)
    select = sub.add_parser("select")
    select.add_argument("--repositories", required=True)
    select.add_argument("--project-repositories", required=True)
    select.add_argument("--output", required=True)
    select.set_defaults(func=command_select)
    analyze_parser = sub.add_parser("analyze")
    analyze_parser.add_argument("--project-decisions", required=True)
    analyze_parser.add_argument("--releases", required=True)
    analyze_parser.add_argument(
        "--transitions", required=True,
        help="CSV/TSV with project, repository, from_version, to_version, transition_at",
    )
    analyze_parser.add_argument("--validation", required=True)
    analyze_parser.add_argument("--cutoff", required=True)
    analyze_parser.add_argument("--start", required=True)
    analyze_parser.add_argument("--output", required=True)
    analyze_parser.set_defaults(func=command_analyze)
    transitions_parser = sub.add_parser(
        "transitions",
        help="derive X -> Y changes from the Repology observation event stream",
    )
    transitions_parser.add_argument("--project-decisions", required=True)
    transitions_parser.add_argument("--observations", required=True)
    transitions_parser.add_argument("--start", required=True)
    transitions_parser.add_argument("--cutoff", required=True)
    transitions_parser.add_argument("--output", required=True)
    transitions_parser.set_defaults(func=command_transitions)
    validate = sub.add_parser("validate")
    validate.add_argument("--repository-decisions", required=True)
    validate.add_argument("--project-decisions", required=True)
    validate.add_argument("--source-decisions", required=True)
    validate.add_argument("--releases", required=True)
    validate.add_argument(
        "--transitions", required=True,
        help="CSV/TSV with explicit package-manager transitions",
    )
    validate.add_argument("--output", required=True)
    validate.set_defaults(func=command_validate)
    github = sub.add_parser("resolve-github")
    github.add_argument(
        "--projects",
        required=True,
        help="CSV: project plus github_repository or JSON source metadata",
    )
    github.add_argument(
        "--project-decisions",
        help="Optional selection manifest; resolve only selected projects",
    )
    github.add_argument("--cache", required=True)
    github.add_argument("--output", required=True)
    github.set_defaults(func=command_resolve_github)
    upstream = sub.add_parser("resolve-upstream")
    upstream.add_argument(
        "--projects",
        required=True,
        help="CSV: project plus GitHub candidate and/or source metadata",
    )
    upstream.add_argument(
        "--project-decisions",
        help="Optional selection manifest; resolve only selected projects",
    )
    upstream.add_argument("--github-cache", required=True)
    upstream.add_argument("--registry-cache", required=True)
    upstream.add_argument("--workers", type=int, default=8)
    upstream.add_argument("--output", required=True)
    upstream.set_defaults(func=command_resolve_upstream)
    return root


if __name__ == "__main__":
    arguments = parser().parse_args()
    arguments.func(arguments)
