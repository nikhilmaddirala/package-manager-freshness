"""Small public GitHub Releases client used by the upstream-clock resolver."""

from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path
from typing import Mapping
from urllib.request import Request, urlopen

from .core import UpstreamRelease, normalize_version, parse_datetime


GITHUB_URL_RE = re.compile(
    r"https?://(?:www\.)?github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)"
)
GITHUB_REPOSITORY_RE = re.compile(
    r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$"
)


def find_github_repositories(value: object) -> list[str]:
    """Find unique owner/repository URLs in nested Repology metadata."""

    found: list[str] = []

    def visit(nested_value: object) -> None:
        if isinstance(nested_value, str):
            normalized = nested_value.strip().removesuffix(".git")
            if GITHUB_REPOSITORY_RE.fullmatch(normalized):
                if normalized not in found:
                    found.append(normalized)
                return
            for match in GITHUB_URL_RE.finditer(nested_value):
                repository = f"{match.group(1)}/{match.group(2).removesuffix('.git')}"
                if repository not in found:
                    found.append(repository)
            return
        if isinstance(nested_value, Mapping):
            for nested in nested_value.values():
                visit(nested)
            return
        if isinstance(nested_value, (list, tuple)):
            for nested in nested_value:
                visit(nested)

    visit(value)
    return found


def find_github_repository(value: object) -> str | None:
    """Find one owner/repository URL when the input is unambiguous."""

    repositories = find_github_repositories(value)
    return repositories[0] if len(repositories) == 1 else None


def choose_canonical_repository(project: str, candidates: list[str]) -> str | None:
    """Choose an unambiguous upstream-looking candidate when possible.

    Repology often exposes both the upstream repository and package-manager
    source repositories. An exact repository-name match to the Repology
    project is a safe, deterministic tie-breaker; all other ambiguous sets
    remain unresolved rather than guessing.
    """

    unique = list(dict.fromkeys(candidates))
    if len(unique) == 1:
        return unique[0]
    project_name = project.rsplit(":", 1)[-1].lower()
    project_token = re.sub(r"[^a-z0-9]+", "", project_name)
    exact = [
        repository
        for repository in unique
        if re.sub(r"[^a-z0-9]+", "", repository.rsplit("/", 1)[-1].lower())
        == project_token
    ]
    return exact[0] if len(exact) == 1 else None


class GitHubReleaseClient:
    def __init__(self, cache_dir: str | Path, token: str | None = None):
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.token = token or os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
        if not self.token:
            try:
                self.token = subprocess.run(
                    ["gh", "auth", "token"],
                    check=True,
                    capture_output=True,
                    text=True,
                    timeout=5,
                ).stdout.strip()
            except (FileNotFoundError, subprocess.CalledProcessError, subprocess.TimeoutExpired):
                self.token = None

    def _get_json(self, url: str) -> object:
        cache_file = self.cache_dir / (url.replace("/", "_").replace(":", "") + ".json")
        if cache_file.exists():
            parsed = json.loads(cache_file.read_text())
            if isinstance(parsed, dict) and parsed.get("message"):
                raise RuntimeError(f"GitHub API: {parsed['message']}")
            return parsed
        headers = {"Accept": "application/vnd.github+json", "User-Agent": "package-manager-freshness"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        request = Request(url, headers=headers)
        with urlopen(request, timeout=30) as response:
            payload = response.read().decode("utf-8")
        cache_file.write_text(payload)
        parsed = json.loads(payload)
        if isinstance(parsed, dict) and parsed.get("message"):
            raise RuntimeError(f"GitHub API: {parsed['message']}")
        return parsed

    def releases(self, project: str, repository: str) -> list[UpstreamRelease]:
        releases: list[UpstreamRelease] = []
        for page in range(1, 11):
            url = f"https://api.github.com/repos/{repository}/releases?per_page=100&page={page}"
            payload = self._get_json(url)
            if not isinstance(payload, list) or not payload:
                break
            for item in payload:
                if not isinstance(item, dict) or item.get("draft"):
                    continue
                version = str(item.get("tag_name") or "").strip()
                published_at = item.get("published_at")
                if not version:
                    continue
                releases.append(
                    UpstreamRelease(
                        project=project,
                        version=version,
                        normalized_version=normalize_version(version),
                        released_at=parse_datetime(published_at),
                        provenance=(
                            "github_release"
                            if published_at
                            else "github_release_missing_timestamp"
                        ),
                        source_url=item.get("html_url", ""),
                    )
                )
            if len(payload) < 100:
                break
        return releases
