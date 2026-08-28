"""Core package-manager freshness analysis primitives."""

from .core import (
    Observation,
    ProjectRepository,
    Repository,
    Transition,
    UnadoptedRelease,
    UpstreamRelease,
    analyze,
    merge_release_candidates,
    select_projects,
    select_repositories,
    version_aliases,
)

__all__ = [
    "Observation",
    "ProjectRepository",
    "Repository",
    "Transition",
    "UnadoptedRelease",
    "UpstreamRelease",
    "analyze",
    "merge_release_candidates",
    "select_projects",
    "select_repositories",
    "version_aliases",
]
