#!/usr/bin/env python3
"""Turn extracted Repology tables into the analyzer's normalized inputs.

The SQL dump stores repository and metapackage references as integer IDs.
This step resolves those IDs once and emits the two small, stable inputs used
by ``freshness.py``:

* ``project-repositories.tsv``: project presence by repository
* ``observations.tsv``: first-class single-version observations, still
  deduplicated later by selection/audit code so the raw evidence remains
  inspectable. These rows are not transitions and are not used to invent an
  ``X -> Y`` package-manager change.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from package_manager_freshness.github import find_github_repositories  # noqa: E402


def rows(path: Path):
    with path.open(newline="", encoding="utf-8") as handle:
        yield from csv.DictReader(handle, delimiter="\t")


def write_rows(path: Path, fieldnames: list[str], values, delimiter: str = "\t"):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, delimiter=delimiter)
        writer.writeheader()
        writer.writerows(values)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repositories", type=Path, required=True)
    parser.add_argument("--metapackages", type=Path, required=True)
    parser.add_argument("--repo-metapackages", type=Path, required=True)
    parser.add_argument("--links", type=Path)
    parser.add_argument("--packages", type=Path)
    parser.add_argument("--repository-events", type=Path, required=True)
    parser.add_argument("--repository-events-archive", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    repository_names = {row["id"]: row["name"] for row in rows(args.repositories)}
    metapackage_projects = {
        row["id"]: row["effname"] for row in rows(args.metapackages)
    }

    relations = set()
    all_projects = set()
    relation_rows = 0
    skipped_relations = 0
    for row in rows(args.repo_metapackages):
        relation_rows += 1
        repository = repository_names.get(row.get("repository_id", ""))
        project = row.get("effname") or metapackage_projects.get(
            row.get("metapackage_id", "")
        )
        if project:
            all_projects.add(project)
        if repository and project:
            relations.add((project, repository))
        else:
            skipped_relations += 1
    write_rows(
        args.output / "project-repositories.tsv",
        ["effname", "repository"],
        ({"effname": project, "repository": repository}
         for project, repository in sorted(relations)),
    )

    project_github = {}
    if args.links and args.packages:
        link_urls = {row["id"]: row["url"] for row in rows(args.links)}
        for row in rows(args.packages):
            project = row.get("effname")
            if not project or row.get("shadow") == "t":
                continue
            try:
                package_links = json.loads(row.get("links") or "[]")
            except json.JSONDecodeError:
                package_links = []
            for link in package_links:
                if isinstance(link, list) and len(link) >= 2:
                    url = link_urls.get(str(link[1]))
                    if url:
                        repositories = find_github_repositories(url)
                        if repositories:
                            project_github.setdefault(project, set()).update(repositories)
    source_rows = []
    for project in sorted(all_projects):
        repositories = project_github.get(project, set())
        ordered_repositories = sorted(repositories)
        github = ordered_repositories[0] if len(ordered_repositories) == 1 else ""
        source_rows.append(
            {
                "project": project,
                "github_repository": github,
                "metadata": json.dumps(ordered_repositories, separators=(",", ":")),
            }
        )
    write_rows(
        args.output / "source-candidates.csv",
        ["project", "github_repository", "metadata"],
        source_rows,
        delimiter=",",
    )
    print(f"projects with GitHub source candidates: {sum(bool(row['github_repository']) for row in source_rows)}")

    event_paths = [args.repository_events]
    if args.repository_events_archive:
        event_paths.append(args.repository_events_archive)
    observations = []
    for event_path in event_paths:
        for row in rows(event_path):
            repository = repository_names.get(row.get("repository_id", ""))
            project = metapackage_projects.get(row.get("metapackage_id", ""))
            if not repository or not project:
                continue
            data = row.get("data") or "{}"
            try:
                payload = json.loads(data)
            except json.JSONDecodeError:
                payload = {}
            version = payload.get("version") if isinstance(payload, dict) else None
            if not version:
                continue
            observations.append(
                {
                    "project": project,
                    "repository": repository,
                    "version": version,
                    "observed_at": row["ts"],
                    "event_type": row.get("type") or "",
                    "resolution_seconds": 600,
                    "source_revision": row.get("id") or "",
                }
            )
    write_rows(
        args.output / "observations.tsv",
        [
            "project", "repository", "version", "observed_at", "event_type",
            "resolution_seconds", "source_revision",
        ],
        observations,
    )
    (args.output / "normalization_stats.json").write_text(
        json.dumps(
            {
                "relation_rows": relation_rows,
                "distinct_project_repository_relations": len(relations),
                "skipped_relations": skipped_relations,
                "projects": len(all_projects),
                "observations": len(observations),
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    print(f"project/repository relations: {len(relations)}")
    print(f"observations: {len(observations)}")


if __name__ == "__main__":
    main()
