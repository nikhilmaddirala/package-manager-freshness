from datetime import datetime, timezone
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from package_manager_freshness.core import (
    ProjectDecision,
    ProjectRepository,
    Observation,
    Repository,
    Transition,
    UpstreamRelease,
    analyze,
    build_unadopted_releases,
    build_transitions,
    merge_release_candidates,
    select_projects,
    select_repositories,
    summarize,
    version_aliases,
)


UTC = timezone.utc


def timestamp(hour: int) -> datetime:
    return datetime(2026, 1, 1, hour, tzinfo=UTC)


class SelectionTests(unittest.TestCase):
    def test_version_aliases_strip_only_numeric_downstream_revisions(self):
        self.assertEqual(
            version_aliases("1:1.2.3-4.fc40"),
            ("1:1.2.3-4.fc40", "1.2.3-4.fc40", "1.2.3"),
        )
        self.assertEqual(version_aliases("1.2.3-rc1"), ("1.2.3-rc1",))

    def test_release_clock_precedence_fills_missing_versions(self):
        github = [
            UpstreamRelease("demo", "1.0.0", None, "github_release_missing_timestamp"),
            UpstreamRelease("demo", "1.1.0", timestamp(1), "github_release"),
        ]
        pypi = [
            UpstreamRelease("demo", "1.0.0", timestamp(2), "pypi_release"),
            UpstreamRelease("demo", "1.1.0", timestamp(2), "pypi_release"),
        ]
        merged = merge_release_candidates(github, pypi)
        by_version = {item.version: item for item in merged}
        self.assertEqual(by_version["1.0.0"].provenance, "pypi_release")
        self.assertEqual(by_version["1.1.0"].provenance, "github_release")

    def test_top_100_then_rolling_filter(self):
        repositories = [
            Repository("nix_stable_26_05", 1000),
            Repository("nix_unstable", 900),
            Repository("pypi", 800),
            Repository("homebrew", 700),
            Repository("mystery", 600),
        ]
        decisions = select_repositories(repositories)
        selected = {item.repository.name for item in decisions if item.selected}
        self.assertEqual(selected, {"nix_unstable", "homebrew"})

    def test_project_threshold_rounds_up(self):
        selected = [f"repo-{index}" for index in range(8)]
        relations = [
            ProjectRepository("enough", "repo-0"),
            ProjectRepository("enough", "repo-1"),
            ProjectRepository("almost", "repo-0"),
        ]
        decisions = select_projects(relations, selected)
        by_name = {item.project: item for item in decisions}
        self.assertTrue(by_name["enough"].selected)
        self.assertFalse(by_name["almost"].selected)
        self.assertEqual(by_name["enough"].threshold, 2)


class AnalysisTests(unittest.TestCase):
    def setUp(self):
        self.projects = [
            ProjectDecision("demo", ("homebrew", "nix_unstable"), True, 1, "test")
        ]
        self.releases = [
            UpstreamRelease("demo", "v1.0.0", timestamp(1), "github_release"),
            UpstreamRelease("demo", "1.1.0", None, "unknown"),
        ]
        self.cutoff = timestamp(10)

    def test_percentiles_use_explicit_transition_lags(self):
        transitions = [
            Transition("demo", "homebrew", "0.9.0", "1.0.0", timestamp(4)),
            Transition("demo", "nix_unstable", "0.9.0", "1.0.0", timestamp(3)),
            Transition("demo", "nix_unstable", "1.0.0", "1.1.0", timestamp(2)),
        ]
        measurements = analyze(self.projects, self.releases, transitions, self.cutoff)
        summaries = {
            row["repository"]: row
            for row in summarize(measurements, ["homebrew", "nix_unstable"])
        }
        homebrew = summaries["homebrew"]
        self.assertEqual(homebrew["p50_lag_hours"], 3.0)
        self.assertEqual(homebrew["scored_transitions"], 1)
        self.assertEqual(homebrew["unscored_transitions"], 0)
        self.assertEqual(summaries["nix_unstable"]["package_manager_transitions"], 2)
        self.assertEqual(summaries["nix_unstable"]["scored_transitions"], 1)
        self.assertEqual(summaries["nix_unstable"]["unscored_transitions"], 1)

    def test_window_is_on_transition_and_unadopted_upstream_gets_no_lag(self):
        transitions = [
            Transition("demo", "homebrew", "0.9.0", "1.0.0", timestamp(4)),
        ]
        measurements = analyze(
            self.projects, self.releases, transitions, self.cutoff, start=timestamp(2)
        )
        self.assertEqual(len(measurements), 1)
        item = measurements[0]
        self.assertEqual(item.status, "scored")
        self.assertEqual(item.from_version, "0.9.0")
        self.assertEqual(item.to_version, "1.0.0")
        self.assertEqual(item.lag_hours, 3.0)

    def test_negative_lag_is_unscored(self):
        transitions = [
            Transition(
                "demo",
                "homebrew",
                "0.9.0",
                "1.0.0",
                timestamp(0).replace(minute=59, second=30),
            ),
        ]
        measurements = analyze(self.projects, self.releases[:1], transitions, self.cutoff)
        item = next(item for item in measurements if item.repository == "homebrew")
        self.assertEqual(item.status, "unscored")
        self.assertEqual(item.reason, "package-manager transition precedes upstream timestamp")
        self.assertIsNone(item.lag_hours)

    def test_unadopted_releases_are_reported_separately(self):
        releases = [
            UpstreamRelease("demo", "1.0.0", timestamp(1), "github_release"),
            UpstreamRelease("demo", "1.1.0", timestamp(5), "github_release"),
        ]
        transitions = [
            Transition("demo", "homebrew", "0.9.0", "1.0.0", timestamp(4)),
        ]
        unadopted = build_unadopted_releases(
            self.projects, releases, transitions, timestamp(2), self.cutoff
        )
        self.assertEqual(
            [(item.repository, item.version) for item in unadopted],
            [("homebrew", "1.1.0"), ("nix_unstable", "1.1.0")],
        )
        summary = summarize(
            analyze(self.projects, releases, transitions, self.cutoff, timestamp(2)),
            ["homebrew", "nix_unstable"],
            unadopted,
        )
        by_repository = {row["repository"]: row for row in summary}
        self.assertEqual(by_repository["homebrew"]["unadopted_releases"], 1)

    def test_observation_stream_yields_explicit_transitions(self):
        observations = [
            Observation("demo", "homebrew", "0.9.0", timestamp(0), source_revision="1"),
            Observation("demo", "homebrew", "0.9.0", timestamp(1), source_revision="2"),
            Observation("demo", "homebrew", "1.0.0", timestamp(3), source_revision="3"),
            Observation("demo", "homebrew", "1.0.0", timestamp(4), source_revision="4"),
            Observation("demo", "homebrew", "1.1.0", timestamp(5), "ignored", source_revision="5"),
            Observation("demo", "nix_unstable", "0.9.0", timestamp(0), source_revision="6"),
            Observation("demo", "nix_unstable", "1.0.0", timestamp(2), source_revision="7"),
        ]
        transitions = build_transitions(
            self.projects, observations, timestamp(2), self.cutoff
        )
        self.assertEqual(
            [(item.repository, item.from_version, item.to_version) for item in transitions],
            [("homebrew", "0.9.0", "1.0.0"), ("nix_unstable", "0.9.0", "1.0.0")],
        )
        self.assertEqual(transitions[0].source_revision, "3")
        self.assertIn("repology.org/project/demo/versions", transitions[0].source_url)


if __name__ == "__main__":
    unittest.main()
