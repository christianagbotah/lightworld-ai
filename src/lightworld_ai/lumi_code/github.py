"""GitHub repository integration interfaces for Lumi Code.

READ-ONLY, DISABLED BY DEFAULT, NO SECRETS:

  * When enabled by an operator (``LIGHTWORLD_GITHUB_INTEGRATION_ENABLED``),
    the import interface fetches PUBLIC repository METADATA from the
    GitHub REST API (unauthenticated): name, description, default branch,
    primary language, stars. Nothing is written to GitHub, no tokens are
    accepted or stored, and private repositories are impossible (no
    credentials exist on this path).
  * Source fetching (repository archives/tarballs) is NOT implemented:
    until a content-import path exists the interface imports metadata only
    and says so.

Patch export (:func:`export_project_patch`) is fully local and always
available - it produces a git-style patch the operator can apply to a real
checkout OUTSIDE the platform (no push, no network).
"""
from __future__ import annotations

import re

GITHUB_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
MAX_METADATA_RESPONSE_BYTES = 1_000_000


class GitHubIntegrationUnavailable(Exception):
    """The integration is disabled or the request is invalid (honest)."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def normalize_repo(repo: str) -> str:
    """Accept 'owner/repo' or a public github.com URL; return 'owner/repo'."""
    value = repo.strip()
    if value.startswith("https://github.com/") or value.startswith(
        "http://github.com/"
    ):
        value = value.split("github.com/", 1)[1]
    value = value.strip("/")
    if not GITHUB_REPO_RE.match(value):
        raise GitHubIntegrationUnavailable(
            "repository must be in the form 'owner/repo' (public GitHub "
            "repositories only; this integration carries no credentials)"
        )
    return value


async def fetch_public_repo_metadata(repo: str) -> dict[str, object]:
    """Read-only public metadata via the unauthenticated GitHub REST API."""
    import httpx

    full = normalize_repo(repo)
    url = f"https://api.github.com/repos/{full}"
    try:
        async with httpx.AsyncClient(
            timeout=15.0, follow_redirects=True
        ) as client:
            response = await client.get(
                url,
                headers={
                    "Accept": "application/vnd.github+json",
                    "User-Agent": "lightworld-ai-code-workspace",
                },
            )
    except httpx.HTTPError as exc:
        raise GitHubIntegrationUnavailable(
            f"GitHub API unreachable: {exc}"
        ) from exc
    if response.status_code == 404:
        raise GitHubIntegrationUnavailable(
            f"public repository {full!r} not found (private repositories "
            "are impossible on this credential-free path)"
        )
    if response.status_code == 403:
        raise GitHubIntegrationUnavailable(
            "GitHub API rate limit reached for the unauthenticated path; "
            "retry later"
        )
    if response.status_code != 200:
        raise GitHubIntegrationUnavailable(
            f"GitHub API returned HTTP {response.status_code}"
        )
    payload = response.json()
    return {
        "repo": full,
        "name": payload.get("name", ""),
        "description": str(payload.get("description", ""))[:512],
        "default_branch": payload.get("default_branch", ""),
        "primary_language": payload.get("language", "") or "",
        "stars": int(payload.get("stargazers_count") or 0),
        "license": (payload.get("license") or {}).get("spdx_id", "")
        if isinstance(payload.get("license"), dict)
        else "",
        "source_content_imported": False,
        "note": (
            "Public metadata only (credential-free, read-only). Repository "
            "content import is not implemented; no code was fetched."
        ),
    }


def export_project_patch(files: list[tuple[str, str]]) -> dict[str, object]:
    """Local git-style patch export (always available, fully offline)."""
    from lightworld_ai.lumi_code.diffs import project_patch

    return project_patch(files)
