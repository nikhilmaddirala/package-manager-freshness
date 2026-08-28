"""Cached native-registry release clocks.

These adapters use publication timestamps supplied by the package's canonical
registry. They intentionally return normalized ``UpstreamRelease`` records so
the lag analyzer does not need to know which registry produced the clock.
"""

from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import quote
from urllib.request import Request, urlopen

from .core import UpstreamRelease, parse_datetime


REGISTRY_PREFIXES = {
    "python": "pypi",
    "node": "npm",
    "ruby": "rubygems",
    "rust": "crates_io",
}


def native_registry_for(project: str) -> tuple[str, str] | None:
    prefix, separator, name = project.partition(":")
    registry = REGISTRY_PREFIXES.get(prefix.lower()) if separator else None
    if not registry or not name:
        return None
    return registry, name


class RegistryClient:
    def __init__(self, cache_dir: str | Path):
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)

    def _get_json(self, url: str) -> object:
        cache_file = self.cache_dir / (quote(url, safe="") + ".json")
        if cache_file.exists():
            return json.loads(cache_file.read_text(encoding="utf-8"))
        request = Request(
            url,
            headers={
                "Accept": "application/json",
                "User-Agent": "package-manager-freshness",
            },
        )
        with urlopen(request, timeout=30) as response:
            payload = response.read().decode("utf-8")
        cache_file.write_text(payload, encoding="utf-8")
        return json.loads(payload)

    def releases(self, project: str) -> list[UpstreamRelease]:
        resolved = native_registry_for(project)
        if resolved is None:
            return []
        registry, name = resolved
        if registry == "pypi":
            return self._pypi(project, name)
        if registry == "npm":
            return self._npm(project, name)
        if registry == "rubygems":
            return self._rubygems(project, name)
        if registry == "crates_io":
            return self._crates(project, name)
        return []

    def _pypi(self, project: str, name: str) -> list[UpstreamRelease]:
        url = f"https://pypi.org/pypi/{quote(name, safe='')}/json"
        payload = self._get_json(url)
        if not isinstance(payload, dict):
            return []
        result = []
        for version, files in (payload.get("releases") or {}).items():
            if not isinstance(files, list):
                continue
            timestamps = [
                parse_datetime(file.get("upload_time_iso_8601") or file.get("upload_time"))
                for file in files
                if isinstance(file, dict) and not file.get("yanked")
            ]
            timestamps = [timestamp for timestamp in timestamps if timestamp]
            if timestamps:
                result.append(
                    UpstreamRelease(
                        project,
                        str(version),
                        min(timestamps),
                        "pypi_release",
                        f"https://pypi.org/project/{quote(name, safe='')}/{quote(str(version), safe='')}/",
                    )
                )
        return result

    def _npm(self, project: str, name: str) -> list[UpstreamRelease]:
        url = f"https://registry.npmjs.org/{quote(name, safe='@/')}"
        payload = self._get_json(url)
        if not isinstance(payload, dict):
            return []
        times = payload.get("time") or {}
        if not isinstance(times, dict):
            return []
        return [
            UpstreamRelease(
                project,
                str(version),
                parse_datetime(timestamp),
                "npm_release",
                f"https://www.npmjs.com/package/{quote(name, safe='@/')}/v/{quote(str(version), safe='')}",
            )
            for version, timestamp in times.items()
            if version not in {"created", "modified"} and parse_datetime(timestamp)
        ]

    def _rubygems(self, project: str, name: str) -> list[UpstreamRelease]:
        url = f"https://rubygems.org/api/v1/versions/{quote(name, safe='')}.json"
        payload = self._get_json(url)
        if not isinstance(payload, list):
            return []
        return [
            UpstreamRelease(
                project,
                str(item["number"]),
                parse_datetime(item.get("created_at")),
                "rubygems_release",
                f"https://rubygems.org/gems/{quote(name, safe='')}/versions/{quote(str(item['number']), safe='')}",
            )
            for item in payload
            if isinstance(item, dict)
            and item.get("number")
            and parse_datetime(item.get("created_at"))
            and not item.get("prerelease")
        ]

    def _crates(self, project: str, name: str) -> list[UpstreamRelease]:
        result = []
        for page in range(1, 11):
            url = (
                f"https://crates.io/api/v1/crates/{quote(name, safe='')}/versions"
                f"?per_page=100&page={page}"
            )
            payload = self._get_json(url)
            if not isinstance(payload, dict):
                break
            versions = payload.get("versions") or []
            for item in versions:
                if not isinstance(item, dict) or item.get("yanked"):
                    continue
                timestamp = parse_datetime(item.get("created_at"))
                if timestamp and item.get("num"):
                    result.append(
                        UpstreamRelease(
                            project,
                            str(item["num"]),
                            timestamp,
                            "crates_io_release",
                            f"https://crates.io/crates/{quote(name, safe='')}/{quote(str(item['num']), safe='')}",
                        )
                    )
            if len(versions) < 100:
                break
        return result
