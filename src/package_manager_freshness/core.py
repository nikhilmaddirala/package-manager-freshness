"""Deterministic selection and transition-based freshness analysis.

The module deliberately works on small normalized records. Dump extraction,
upstream source discovery, and API clients can evolve independently while the
selection and measurement contract stays testable.
"""

from __future__ import annotations

import json
import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Iterable, Mapping
from urllib.parse import quote


UTC = timezone.utc
TOP_N = 100
COVERAGE_THRESHOLD = 0.25

REGISTRY_NAMES = {
    "pypi",
    "cran",
    "cpan",
    "rubygems",
    "npm",
    "crates_io",
    "hackage",
    "packagist",
    "nuget",
    "maven",
    "go_modules",
}

STABLE_RE = re.compile(
    r"(?i)(^|_)(stable|lts|oldstable|old_stable|frozen|leap)(_|$)"
)
VERSIONED_RE = re.compile(r"(?i)(^|_)(?:[0-9]{2,4}(?:_[0-9]{1,2})*)(?:$|_)")
DOWNSTREAM_REVISION_RE = re.compile(r"^(?P<base>.+)-(?P<revision>\d[^-]*)$")
ROLLING_RE = re.compile(
    r"(?i)(^|_)(unstable|testing|rolling|edge|current|rawhide|"
    r"tumbleweed|cooker|sisyphus|develop|development)(_|$)"
)
LATEST_ORIENTED_RE = re.compile(
    r"(?i)(^|_)(aur|homebrew|arch|gentoo|macports|freebsd|openbsd|"
    r"pkgsrc|void|guix|exherbo|ravenports|solus|spack)(_|$)"
)


def parse_datetime(value: str | datetime | None) -> datetime | None:
    if value is None or isinstance(value, datetime):
        result = value
    else:
        result = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    if result is not None and result.tzinfo is None:
        result = result.replace(tzinfo=UTC)
    return result


def normalize_version(value: str) -> str:
    """Apply only safe, source-agnostic normalization."""

    value = value.strip()
    if value[:1].lower() == "v" and len(value) > 1 and value[1].isdigit():
        value = value[1:]
    return value


def version_aliases(value: str) -> tuple[str, ...]:
    """Return exact plus safe downstream-package aliases.

    A numeric suffix after a version is the common Debian/RPM packaging
    revision form. We retain the exact value and add an alias without that
    revision; we never strip arbitrary prerelease suffixes such as ``-rc1``.
    """

    exact = normalize_version(value)
    aliases = [exact]
    candidates = [exact]
    if re.match(r"^\d+:", exact):
        candidates = [exact.split(":", 1)[1]]
    for candidate in candidates:
        if candidate not in aliases:
            aliases.append(candidate)
        match = DOWNSTREAM_REVISION_RE.match(candidate)
        if not match:
            continue
        base = match.group("base")
        if re.search(r"\d[.]\d", base) and base not in aliases:
            aliases.append(base)
    return tuple(aliases)


@dataclass(frozen=True)
class Repository:
    name: str
    newest_projects: int
    description: str = ""
    metadata: Mapping[str, object] = field(default_factory=dict)


@dataclass(frozen=True)
class RepositoryDecision:
    repository: Repository
    top100_rank: int | None
    selected: bool
    reason: str


@dataclass(frozen=True)
class ProjectRepository:
    project: str
    repository: str


@dataclass(frozen=True)
class ProjectDecision:
    project: str
    repositories: tuple[str, ...]
    selected: bool
    threshold: int
    reason: str


@dataclass(frozen=True)
class UpstreamRelease:
    project: str
    version: str
    released_at: datetime | None
    provenance: str
    source_url: str = ""
    normalized_version: str | None = None

    @property
    def normalized(self) -> str:
        return normalize_version(self.normalized_version or self.version)


@dataclass(frozen=True)
class Observation:
    project: str
    repository: str
    version: str
    observed_at: datetime
    event_type: str = "uptodate"
    resolution_seconds: int = 600
    source_revision: str = ""

    @property
    def normalized(self) -> str:
        return normalize_version(self.version)

    @property
    def aliases(self) -> tuple[str, ...]:
        return version_aliases(self.version)


@dataclass(frozen=True)
class Transition:
    """An observed package-manager change from one version to another."""

    project: str
    repository: str
    from_version: str
    to_version: str
    transition_at: datetime
    resolution_seconds: int = 600
    source_url: str = ""
    source_revision: str = ""

    @property
    def from_normalized(self) -> str:
        return normalize_version(self.from_version)

    @property
    def to_aliases(self) -> tuple[str, ...]:
        return version_aliases(self.to_version)


@dataclass(frozen=True)
class ReleaseMeasurement:
    project: str
    repository: str
    from_version: str
    to_version: str
    status: str
    reason: str
    released_at: datetime | None
    transition_at: datetime | None
    provenance: str
    lag_hours: float | None = None
    transition_source_url: str = ""
    transition_source_revision: str = ""


@dataclass(frozen=True)
class UnadoptedRelease:
    """An upstream release not observed in a repository during the window."""

    project: str
    repository: str
    version: str
    released_at: datetime
    provenance: str
    source_url: str = ""


def classify_repository(repository: Repository) -> tuple[bool, str]:
    """Return the deterministic rolling-channel decision for one repository."""

    name = repository.name.lower()
    label = f"{repository.name} {repository.description}".lower().strip()
    if name in REGISTRY_NAMES:
        return False, "canonical upstream registry"
    if STABLE_RE.search(name) or VERSIONED_RE.search(name):
        return False, "stable or versioned release channel"
    if ROLLING_RE.search(name) or ROLLING_RE.search(label) or LATEST_ORIENTED_RE.search(name):
        return True, "rolling/development channel token"
    return False, "release model ambiguous"


def select_repositories(
    repositories: Iterable[Repository], top_n: int = TOP_N
) -> list[RepositoryDecision]:
    ordered = sorted(
        repositories,
        key=lambda item: (-item.newest_projects, item.name.lower()),
    )
    top = ordered[:top_n]
    top_names = {item.name for item in top}
    decisions: list[RepositoryDecision] = []
    for rank, repository in enumerate(top, start=1):
        selected, reason = classify_repository(repository)
        decisions.append(RepositoryDecision(repository, rank, selected, reason))
    for repository in ordered[top_n:]:
        decisions.append(
            RepositoryDecision(repository, None, False, "outside top 100")
        )
    assert len(top_names) == len(top)
    return decisions


def select_projects(
    projects: Iterable[ProjectRepository], selected_repositories: Iterable[str],
    threshold: float = COVERAGE_THRESHOLD,
) -> list[ProjectDecision]:
    selected = set(selected_repositories)
    if not selected:
        return []
    required = math.ceil(len(selected) * threshold)
    by_project: dict[str, set[str]] = defaultdict(set)
    for relation in projects:
        if relation.repository in selected:
            by_project[relation.project].add(relation.repository)
    decisions = []
    for project, repositories in sorted(by_project.items()):
        names = tuple(sorted(repositories))
        is_selected = len(names) >= required
        decisions.append(
            ProjectDecision(
                project=project,
                repositories=names,
                selected=is_selected,
                threshold=required,
                reason=(
                    "meets repository coverage threshold"
                    if is_selected
                    else "below repository coverage threshold"
                ),
            )
        )
    return decisions


def _deduplicate_releases(
    releases: Iterable[UpstreamRelease],
) -> tuple[dict[tuple[str, str], UpstreamRelease], set[tuple[str, str]]]:
    grouped: dict[tuple[str, str], list[UpstreamRelease]] = defaultdict(list)
    for release in releases:
        grouped[(release.project, release.normalized)].append(release)
    unique: dict[tuple[str, str], UpstreamRelease] = {}
    ambiguous: set[tuple[str, str]] = set()
    for key, values in grouped.items():
        timestamps = {
            item.released_at for item in values if item.released_at is not None
        }
        if len(timestamps) > 1:
            ambiguous.add(key)
            unique[key] = values[0]
            continue
        unique[key] = next(
            (item for item in values if item.released_at is not None), values[0]
        )
    return unique, ambiguous


def merge_release_candidates(
    *sources: Iterable[UpstreamRelease],
) -> list[UpstreamRelease]:
    """Merge clocks by version using source precedence.

    A later source fills only a version absent from an earlier source, or a
    version for which the earlier source supplied no timestamp. Multiple
    timestamped candidates within one source are retained so the analyzer can
    mark genuinely conflicting clocks as ambiguous.
    """

    chosen: dict[tuple[str, str], list[UpstreamRelease]] = {}
    for source in sources:
        grouped: dict[tuple[str, str], list[UpstreamRelease]] = defaultdict(list)
        for release in source:
            grouped[(release.project, release.normalized)].append(release)
        for key, candidates in grouped.items():
            known = [candidate for candidate in candidates if candidate.released_at]
            replacement = known or candidates[:1]
            existing = chosen.get(key)
            if existing is None or not any(item.released_at for item in existing):
                chosen[key] = replacement
    return [release for values in chosen.values() for release in values]


def build_measurements(
    project_decisions: Iterable[ProjectDecision],
    releases: Iterable[UpstreamRelease],
    transitions: Iterable[Transition],
    cutoff: datetime,
    start: datetime | None = None,
) -> list[ReleaseMeasurement]:
    """Measure upstream lag for explicit package-manager transitions.

    The transition defines the sample.  Upstream releases are only used to
    timestamp the transition's ``to_version``.  An upstream release with no
    observed downstream transition creates no row and receives no invented lag.
    """

    selected_projects = [item for item in project_decisions if item.selected]
    release_map, ambiguous = _deduplicate_releases(releases)
    release_aliases: dict[
        tuple[str, str], list[tuple[str, UpstreamRelease]]
    ] = defaultdict(list)
    for (release_project, normalized), release in release_map.items():
        for alias in version_aliases(release.version):
            release_aliases[(release_project, alias)].append((normalized, release))
    for release_project, normalized in ambiguous:
        release = release_map[(release_project, normalized)]
        for alias in version_aliases(release.version):
            release_aliases[(release_project, alias)].append((normalized, release))

    transitions_by_project_repository: dict[
        tuple[str, str], list[Transition]
    ] = defaultdict(list)
    seen_transitions: set[tuple[object, ...]] = set()
    for transition in transitions:
        if start is not None and transition.transition_at < start:
            continue
        if transition.transition_at > cutoff:
            continue
        key = (
            transition.project,
            transition.repository,
            transition.from_normalized,
            normalize_version(transition.to_version),
            transition.transition_at,
        )
        if key in seen_transitions:
            continue
        seen_transitions.add(key)
        transitions_by_project_repository[
            (transition.project, transition.repository)
        ].append(transition)
    measurements: list[ReleaseMeasurement] = []
    for project in selected_projects:
        for repository in project.repositories:
            updates = sorted(
                transitions_by_project_repository.get(
                    (project.project, repository), []
                ),
                key=lambda item: (item.transition_at, item.to_version),
            )
            for transition in updates:
                if transition.from_normalized == normalize_version(transition.to_version):
                    measurements.append(
                        ReleaseMeasurement(
                            project.project,
                            repository,
                            transition.from_version,
                            transition.to_version,
                            "unscored",
                            "from_version and to_version are identical",
                            None,
                            transition.transition_at,
                            "",
                            transition_source_url=transition.source_url,
                            transition_source_revision=transition.source_revision,
                        )
                    )
                    continue
                matched_keys = {
                    normalized
                    for alias in transition.to_aliases
                    for normalized, _release in release_aliases.get(
                        (project.project, alias), []
                    )
                }
                if any(
                    (project.project, normalized) in ambiguous
                    for normalized in matched_keys
                ):
                    measurements.append(
                        ReleaseMeasurement(
                            project.project, repository, transition.from_version,
                            transition.to_version,
                            "unscored", "ambiguous upstream version mapping",
                            None, transition.transition_at, "",
                            transition_source_url=transition.source_url,
                            transition_source_revision=transition.source_revision,
                        )
                    )
                    continue
                matches = {
                    normalized: release
                    for alias in transition.to_aliases
                    for normalized, release in release_aliases.get(
                        (project.project, alias), []
                    )
                }
                if len(matches) > 1:
                    measurements.append(
                        ReleaseMeasurement(
                            project.project, repository, transition.from_version,
                            transition.to_version,
                            "unscored", "ambiguous upstream version mapping",
                            None, transition.transition_at, "",
                            transition_source_url=transition.source_url,
                            transition_source_revision=transition.source_revision,
                        )
                    )
                    continue
                if not matches:
                    measurements.append(
                        ReleaseMeasurement(
                            project.project, repository, transition.from_version,
                            transition.to_version,
                            "unscored", "no matching upstream release",
                            None, transition.transition_at, "",
                            transition_source_url=transition.source_url,
                            transition_source_revision=transition.source_revision,
                        )
                    )
                    continue
                release = next(iter(matches.values()))
                if release.released_at is None:
                    measurements.append(
                        ReleaseMeasurement(
                            project.project, repository, transition.from_version,
                            transition.to_version,
                            "unscored", "missing upstream timestamp",
                            None, transition.transition_at, release.provenance,
                            transition_source_url=transition.source_url,
                            transition_source_revision=transition.source_revision,
                        )
                    )
                    continue
                lag_seconds = (
                    transition.transition_at - release.released_at
                ).total_seconds()
                if lag_seconds < 0:
                    measurements.append(
                        ReleaseMeasurement(
                            project.project, repository, transition.from_version,
                            transition.to_version,
                            "unscored", "package-manager transition precedes upstream timestamp",
                            release.released_at, transition.transition_at,
                            release.provenance,
                            transition_source_url=transition.source_url,
                            transition_source_revision=transition.source_revision,
                        )
                    )
                    continue
                measurements.append(
                    ReleaseMeasurement(
                        project.project, repository, transition.from_version,
                        transition.to_version,
                        "scored", "observed",
                        release.released_at, transition.transition_at,
                        release.provenance,
                        lag_hours=lag_seconds / 3600,
                        transition_source_url=transition.source_url,
                        transition_source_revision=transition.source_revision,
                    )
                )
    return measurements


def build_transitions(
    project_decisions: Iterable[ProjectDecision],
    observations: Iterable[Observation],
    start: datetime,
    cutoff: datetime,
) -> list[Transition]:
    """Extract version changes from the Repology observation event stream.

    This is deliberately a state-change extractor, not an upstream/latest
    comparison.  For one project and repository, repeated observations of X
    followed by an observation of Y establish the observed X -> Y change.
    The first observation in the input cannot form a transition, so callers
    should provide a small history buffer before ``start``.

    ``ignored`` events are excluded because they describe a Repology filtering
    decision rather than a version available from the package repository.
    """

    ordered = sorted(
        observations,
        key=lambda item: (
            item.project,
            item.repository,
            item.observed_at,
            item.source_revision,
            item.version,
        ),
    )
    return list(iter_transitions(project_decisions, ordered, start, cutoff))


def iter_transitions(
    project_decisions: Iterable[ProjectDecision],
    observations: Iterable[Observation],
    start: datetime,
    cutoff: datetime,
) -> Iterable[Transition]:
    """Stream transitions from observations already ordered by event time."""

    selected = {
        (decision.project, repository)
        for decision in project_decisions
        if decision.selected
        for repository in decision.repositories
    }
    previous: dict[tuple[str, str], Observation] = {}
    for observation in observations:
        if (
            (observation.project, observation.repository) not in selected
            or observation.event_type == "ignored"
        ):
            continue
        key = (observation.project, observation.repository)
        prior = previous.get(key)
        if (
            prior is not None
            and prior.normalized != observation.normalized
            and start <= observation.observed_at <= cutoff
        ):
            yield Transition(
                project=observation.project,
                repository=observation.repository,
                from_version=prior.version,
                to_version=observation.version,
                transition_at=observation.observed_at,
                resolution_seconds=observation.resolution_seconds,
                source_url=(
                    "https://repology.org/project/"
                    f"{quote(observation.project, safe='')}/versions"
                ),
                source_revision=observation.source_revision,
            )
        previous[key] = observation


def build_unadopted_releases(
    project_decisions: Iterable[ProjectDecision],
    releases: Iterable[UpstreamRelease],
    transitions: Iterable[Transition],
    start: datetime,
    cutoff: datetime,
) -> list[UnadoptedRelease]:
    """List upstream releases not adopted during the study window.

    This is a separate outcome report, not a lag observation. Releases are
    considered only when their upstream timestamp is inside the fixed window;
    a later or earlier downstream transition is outside this report.
    """

    selected_projects = [item for item in project_decisions if item.selected]
    release_map, _ambiguous = _deduplicate_releases(releases)
    releases_by_project: dict[str, list[UpstreamRelease]] = defaultdict(list)
    for release in release_map.values():
        releases_by_project[release.project].append(release)
    adopted: dict[tuple[str, str], set[str]] = defaultdict(set)
    for transition in transitions:
        if transition.transition_at < start or transition.transition_at > cutoff:
            continue
        adopted[(transition.project, transition.repository)].update(
            transition.to_aliases
        )

    result: list[UnadoptedRelease] = []
    for project in selected_projects:
        project_releases = [
            release
            for release in releases_by_project.get(project.project, [])
            if release.released_at is not None
            and start <= release.released_at <= cutoff
        ]
        for repository in project.repositories:
            adopted_versions = adopted[(project.project, repository)]
            for release in project_releases:
                if not any(
                    alias in adopted_versions
                    for alias in version_aliases(release.version)
                ):
                    result.append(
                        UnadoptedRelease(
                            project.project,
                            repository,
                            release.version,
                            release.released_at,
                            release.provenance,
                            release.source_url,
                        )
                    )
    return result


def quantile(values: list[float], probability: float) -> float | None:
    if not values:
        return None
    values = sorted(values)
    position = (len(values) - 1) * probability
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return values[lower]
    weight = position - lower
    return values[lower] + (values[upper] - values[lower]) * weight


def summarize(
    measurements: Iterable[ReleaseMeasurement],
    repositories: Iterable[str] = (),
    unadopted_releases: Iterable[UnadoptedRelease] = (),
) -> list[dict[str, object]]:
    by_repository: dict[str, list[ReleaseMeasurement]] = defaultdict(list)
    for repository in repositories:
        by_repository[repository]
    for measurement in measurements:
        by_repository[measurement.repository].append(measurement)
    unadopted_by_repository: Counter[str] = Counter(
        item.repository for item in unadopted_releases
    )
    result = []
    probabilities = {"p10": 0.10, "p25": 0.25, "p50": 0.50, "p75": 0.75, "p90": 0.90}
    for repository, values in sorted(by_repository.items()):
        scored = [item for item in values if item.status == "scored"]
        lags = [item.lag_hours for item in scored if item.lag_hours is not None]
        package_manager_transitions = len(values)
        row: dict[str, object] = {
            "repository": repository,
            "package_manager_transitions": package_manager_transitions,
            "scored_transitions": len(scored),
            "unscored_transitions": sum(item.status == "unscored" for item in values),
            "unadopted_releases": unadopted_by_repository.get(repository, 0),
        }
        for label, probability in probabilities.items():
            row[f"{label}_lag_hours"] = quantile(lags, probability)
        result.append(row)
    return result


def analyze(
    project_decisions: Iterable[ProjectDecision],
    releases: Iterable[UpstreamRelease],
    transitions: Iterable[Transition],
    cutoff: datetime,
    start: datetime | None = None,
) -> list[ReleaseMeasurement]:
    """Build transition-level measurements for the selected projects."""

    return build_measurements(project_decisions, releases, transitions, cutoff, start)


def json_metadata(value: str | None) -> Mapping[str, object]:
    if not value or value == r"\N":
        return {}
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError:
        return {}
    return parsed if isinstance(parsed, dict) else {}
