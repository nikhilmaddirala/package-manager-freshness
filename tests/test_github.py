import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from package_manager_freshness.github import (  # noqa: E402
    choose_canonical_repository,
    find_github_repositories,
    find_github_repository,
)


class GitHubResolutionTests(unittest.TestCase):
    def test_github_source_resolution_is_unique_only_when_unambiguous(self):
        self.assertEqual(
            find_github_repository("https://github.com/example/project/releases"),
            "example/project",
        )
        self.assertEqual(find_github_repository("example/project"), "example/project")
        self.assertIsNone(
            find_github_repository(
                ["https://github.com/example/one", "https://github.com/example/two"]
            )
        )
        self.assertEqual(
            find_github_repositories(
                {
                    "links": [
                        "https://github.com/example/one",
                        "https://github.com/example/one/issues",
                    ]
                }
            ),
            ["example/one"],
        )

    def test_empty_source_metadata_has_no_false_positive(self):
        self.assertEqual(find_github_repositories(""), [])
        self.assertIsNone(find_github_repository(""))

    def test_project_name_breaks_upstream_candidate_ties(self):
        self.assertEqual(
            choose_canonical_repository(
                "neovim",
                ["Homebrew/homebrew-core", "NixOS/nixpkgs", "neovim/neovim"],
            ),
            "neovim/neovim",
        )
        self.assertIsNone(
            choose_canonical_repository(
                "demo", ["example/demo", "other/demo"]
            )
        )
