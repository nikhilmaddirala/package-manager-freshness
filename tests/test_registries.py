import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from package_manager_freshness.registries import (  # noqa: E402
    RegistryClient,
    native_registry_for,
)


class RegistryTests(unittest.TestCase):
    def test_native_registry_dispatch(self):
        self.assertEqual(native_registry_for("python:requests"), ("pypi", "requests"))
        self.assertEqual(native_registry_for("node:@scope/tool"), ("npm", "@scope/tool"))
        self.assertIsNone(native_registry_for("openssl"))

    def test_pypi_uses_first_non_yanked_file_timestamp(self):
        with tempfile.TemporaryDirectory() as cache:
            client = RegistryClient(cache)
            client._get_json = lambda url: {
                "releases": {
                    "1.0.0": [
                        {"upload_time_iso_8601": "2026-01-01T01:00:00Z", "yanked": False},
                        {"upload_time_iso_8601": "2026-01-01T00:00:00Z", "yanked": True},
                    ]
                }
            }
            releases = client.releases("python:demo")
        self.assertEqual(len(releases), 1)
        self.assertEqual(releases[0].provenance, "pypi_release")
        self.assertEqual(releases[0].released_at.hour, 1)

    def test_npm_ignores_created_and_modified_metadata(self):
        with tempfile.TemporaryDirectory() as cache:
            client = RegistryClient(cache)
            client._get_json = lambda url: {
                "time": {
                    "created": "2025-01-01T00:00:00Z",
                    "1.0.0": "2026-01-01T00:00:00Z",
                    "modified": "2026-01-02T00:00:00Z",
                }
            }
            releases = client.releases("node:demo")
        self.assertEqual([release.version for release in releases], ["1.0.0"])


if __name__ == "__main__":
    unittest.main()
