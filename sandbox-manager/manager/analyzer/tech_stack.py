"""Detect the primary tech stack of a repository by inspecting its root files.

Supports GitHub and Bitbucket Cloud.  Results are cached in DynamoDB
(``lighthouse-tech-cache``) with a 7-day TTL so repeated polls for the same
repo do not hammer the Git provider API.
"""

from __future__ import annotations

import os
import time
from typing import Any

import boto3
import httpx
import structlog

logger = structlog.get_logger(__name__)

_CACHE_TABLE = "lighthouse-tech-cache"
_CACHE_TTL_SECONDS = 7 * 24 * 60 * 60  # 7 days


class TechStackDetector:
    """Detect tech stack from repository root contents.

    Parameters
    ----------
    http_client:
        A *shared* ``httpx.AsyncClient`` -- the caller is responsible for its
        lifecycle so connections can be reused across many detections.
    dynamodb_resource:
        Optional pre-configured ``boto3.resource("dynamodb")``.  When ``None``
        the default session is used.
    """

    def __init__(
        self,
        http_client: httpx.AsyncClient,
        dynamodb_resource: Any | None = None,
    ) -> None:
        self._http = http_client
        self._dynamo = dynamodb_resource or boto3.resource("dynamodb")
        self._cache_table = self._dynamo.Table(_CACHE_TABLE)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    async def detect(
        self,
        owner: str,
        repo: str,
        git_provider: str,
        default_branch: str = "main",
    ) -> str:
        """Return a tech-stack key (e.g. ``java-21``, ``python``, ``node``).

        Checks the DynamoDB cache first.  On a cache miss the Git provider
        API is queried and the result is written back to the cache.
        """
        repo_key = f"{owner}/{repo}"
        log = logger.bind(repo_key=repo_key, git_provider=git_provider)

        # --- cache lookup ---
        cached = self._get_cached(repo_key)
        if cached is not None:
            log.info("tech_stack_cache_hit", tech_stack=cached)
            return cached

        # --- live detection ---
        try:
            root_files = await self._list_root_files(
                owner, repo, git_provider, default_branch,
            )
        except Exception:
            log.exception("tech_stack_detection_failed")
            return "default"

        tech_stack = self._analyse_files(root_files, log)
        log.info("tech_stack_detected", tech_stack=tech_stack)

        self._put_cache(repo_key, tech_stack)
        return tech_stack

    # ------------------------------------------------------------------
    # Git-provider file listing
    # ------------------------------------------------------------------

    async def _list_root_files(
        self,
        owner: str,
        repo: str,
        git_provider: str,
        default_branch: str,
    ) -> list[str]:
        """Return the file/directory names at the repository root."""
        if git_provider == "github":
            return await self._list_github(owner, repo)
        if git_provider == "bitbucket":
            return await self._list_bitbucket(owner, repo, default_branch)
        raise ValueError(f"Unsupported git provider: {git_provider}")

    async def _list_github(self, owner: str, repo: str) -> list[str]:
        token = os.environ.get("GITHUB_TOKEN", "")
        headers: dict[str, str] = {
            "Accept": "application/vnd.github.v3+json",
        }
        if token:
            headers["Authorization"] = f"Bearer {token}"

        url = f"https://api.github.com/repos/{owner}/{repo}/contents/"
        resp = await self._http.get(url, headers=headers, timeout=15.0)
        resp.raise_for_status()
        return [entry["name"] for entry in resp.json()]

    async def _list_bitbucket(
        self, owner: str, repo: str, default_branch: str,
    ) -> list[str]:
        username = os.environ.get("BITBUCKET_USERNAME", "")
        app_password = os.environ.get("BITBUCKET_APP_PASSWORD", "")
        auth = (username, app_password) if username else None

        url = (
            f"https://api.bitbucket.org/2.0/repositories/"
            f"{owner}/{repo}/src/{default_branch}/"
        )
        resp = await self._http.get(url, auth=auth, timeout=15.0)
        resp.raise_for_status()
        data = resp.json()
        return [
            entry.get("path", "").split("/")[-1]
            for entry in data.get("values", [])
        ]

    # ------------------------------------------------------------------
    # Heuristic analysis
    # ------------------------------------------------------------------

    @staticmethod
    def _analyse_files(
        root_files: list[str],
        log: structlog.stdlib.BoundLogger,
    ) -> str:
        """Apply ordered heuristics to a list of root-level file names."""
        names = set(root_files)
        log.debug("root_files_found", files=sorted(names))

        # Java -- Maven
        if "pom.xml" in names:
            # Without reading the POM we cannot be certain of the Java
            # version; default to 21 (the current LTS).
            return "java-21"

        # Java -- Gradle
        if "build.gradle" in names or "build.gradle.kts" in names:
            return "java-21"

        # Python
        if "requirements.txt" in names or "pyproject.toml" in names or "setup.py" in names:
            return "python"

        # Node / TypeScript
        if "package.json" in names:
            return "node"

        # Go
        if "go.mod" in names:
            return "go"

        # Rust
        if "Cargo.toml" in names:
            return "rust"

        log.warning("no_tech_stack_matched")
        return "default"

    # ------------------------------------------------------------------
    # DynamoDB cache helpers
    # ------------------------------------------------------------------

    def _get_cached(self, repo_key: str) -> str | None:
        try:
            resp = self._cache_table.get_item(Key={"repoKey": repo_key})
            item = resp.get("Item")
            if item is None:
                return None
            ttl = int(item.get("ttl", 0))
            if ttl and ttl < int(time.time()):
                return None  # expired
            return item.get("techStack")
        except Exception:
            logger.warning("dynamo_cache_read_error", repo_key=repo_key, exc_info=True)
            return None

    def _put_cache(self, repo_key: str, tech_stack: str) -> None:
        try:
            self._cache_table.put_item(
                Item={
                    "repoKey": repo_key,
                    "techStack": tech_stack,
                    "ttl": int(time.time()) + _CACHE_TTL_SECONDS,
                },
            )
        except Exception:
            logger.warning("dynamo_cache_write_error", repo_key=repo_key, exc_info=True)
