import json
import os
from base64 import b64encode

import httpx
from mcp.server.fastmcp import FastMCP

mcp = FastMCP("pr-server")

# ---------------------------------------------------------------------------
# Configuration from environment
# ---------------------------------------------------------------------------
GIT_PROVIDER = os.environ.get("GIT_PROVIDER", "github")  # "github" | "bitbucket"
GIT_TOKEN = os.environ.get("GIT_TOKEN", "")
BITBUCKET_USERNAME = os.environ.get("BITBUCKET_USERNAME", "lighthouse")

GITHUB_API = "https://api.github.com"
BITBUCKET_API = "https://api.bitbucket.org/2.0"

HTTP_TIMEOUT = 30.0


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _github_headers() -> dict:
    return {
        "Authorization": f"Bearer {GIT_TOKEN}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }


def _bitbucket_headers() -> dict:
    credentials = b64encode(f"{BITBUCKET_USERNAME}:{GIT_TOKEN}".encode()).decode()
    return {
        "Authorization": f"Basic {credentials}",
        "Accept": "application/json",
        "Content-Type": "application/json",
    }


def _is_github() -> bool:
    return GIT_PROVIDER.lower() == "github"


# ---------------------------------------------------------------------------
# Tools
# ---------------------------------------------------------------------------


@mcp.tool()
def create_pr(
    owner: str,
    repo: str,
    title: str,
    description: str,
    source_branch: str,
    target_branch: str,
) -> str:
    """Create a pull request on GitHub or Bitbucket (based on GIT_PROVIDER).
    Returns JSON containing the PR id and URL."""
    if not GIT_TOKEN:
        return json.dumps({"error": "GIT_TOKEN environment variable is not set"})
    try:
        with httpx.Client(timeout=HTTP_TIMEOUT) as client:
            if _is_github():
                url = f"{GITHUB_API}/repos/{owner}/{repo}/pulls"
                payload = {
                    "title": title,
                    "body": description,
                    "head": source_branch,
                    "base": target_branch,
                }
                resp = client.post(url, headers=_github_headers(), json=payload)
                resp.raise_for_status()
                data = resp.json()
                return json.dumps({
                    "success": True,
                    "prId": str(data["number"]),
                    "prUrl": data["html_url"],
                })
            else:
                url = f"{BITBUCKET_API}/repositories/{owner}/{repo}/pullrequests"
                payload = {
                    "title": title,
                    "description": description,
                    "source": {"branch": {"name": source_branch}},
                    "destination": {"branch": {"name": target_branch}},
                    "close_source_branch": False,
                }
                resp = client.post(url, headers=_bitbucket_headers(), json=payload)
                resp.raise_for_status()
                data = resp.json()
                pr_url = data.get("links", {}).get("html", {}).get("href", "")
                return json.dumps({
                    "success": True,
                    "prId": str(data["id"]),
                    "prUrl": pr_url,
                })
    except httpx.HTTPStatusError as exc:
        body = exc.response.text
        return json.dumps({"error": f"HTTP {exc.response.status_code}: {body}"})
    except Exception as exc:
        return json.dumps({"error": f"Unexpected error: {exc}"})


@mcp.tool()
def get_pr_diff(owner: str, repo: str, pr_id: str) -> str:
    """Retrieve the diff for a pull request."""
    if not GIT_TOKEN:
        return json.dumps({"error": "GIT_TOKEN environment variable is not set"})
    try:
        with httpx.Client(timeout=HTTP_TIMEOUT) as client:
            if _is_github():
                url = f"{GITHUB_API}/repos/{owner}/{repo}/pulls/{pr_id}"
                headers = _github_headers()
                headers["Accept"] = "application/vnd.github.v3.diff"
                resp = client.get(url, headers=headers)
                resp.raise_for_status()
                return json.dumps({"success": True, "diff": resp.text})
            else:
                url = f"{BITBUCKET_API}/repositories/{owner}/{repo}/pullrequests/{pr_id}/diff"
                resp = client.get(url, headers=_bitbucket_headers())
                resp.raise_for_status()
                return json.dumps({"success": True, "diff": resp.text})
    except httpx.HTTPStatusError as exc:
        body = exc.response.text
        return json.dumps({"error": f"HTTP {exc.response.status_code}: {body}"})
    except Exception as exc:
        return json.dumps({"error": f"Unexpected error: {exc}"})


@mcp.tool()
def add_pr_comment(
    owner: str,
    repo: str,
    pr_id: str,
    comment: str,
    file_path: str = "",
    line: int = 0,
) -> str:
    """Add a comment to a pull request. If file_path and line are provided,
    posts an inline/review comment; otherwise posts a general comment."""
    if not GIT_TOKEN:
        return json.dumps({"error": "GIT_TOKEN environment variable is not set"})
    try:
        with httpx.Client(timeout=HTTP_TIMEOUT) as client:
            if _is_github():
                if file_path and line > 0:
                    # Inline review comment
                    url = f"{GITHUB_API}/repos/{owner}/{repo}/pulls/{pr_id}/comments"
                    payload = {
                        "body": comment,
                        "path": file_path,
                        "line": line,
                        "side": "RIGHT",
                    }
                    # Need the latest commit SHA for the review comment
                    pr_resp = client.get(
                        f"{GITHUB_API}/repos/{owner}/{repo}/pulls/{pr_id}",
                        headers=_github_headers(),
                    )
                    pr_resp.raise_for_status()
                    commit_id = pr_resp.json()["head"]["sha"]
                    payload["commit_id"] = commit_id
                else:
                    # General comment via issues endpoint
                    url = f"{GITHUB_API}/repos/{owner}/{repo}/issues/{pr_id}/comments"
                    payload = {"body": comment}
                resp = client.post(url, headers=_github_headers(), json=payload)
                resp.raise_for_status()
                data = resp.json()
                return json.dumps({
                    "success": True,
                    "commentId": str(data["id"]),
                    "commentUrl": data.get("html_url", ""),
                })
            else:
                url = f"{BITBUCKET_API}/repositories/{owner}/{repo}/pullrequests/{pr_id}/comments"
                payload: dict = {"content": {"raw": comment}}
                if file_path and line > 0:
                    payload["inline"] = {"path": file_path, "to": line}
                resp = client.post(url, headers=_bitbucket_headers(), json=payload)
                resp.raise_for_status()
                data = resp.json()
                comment_url = data.get("links", {}).get("html", {}).get("href", "")
                return json.dumps({
                    "success": True,
                    "commentId": str(data["id"]),
                    "commentUrl": comment_url,
                })
    except httpx.HTTPStatusError as exc:
        body = exc.response.text
        return json.dumps({"error": f"HTTP {exc.response.status_code}: {body}"})
    except Exception as exc:
        return json.dumps({"error": f"Unexpected error: {exc}"})


@mcp.tool()
def approve_pr(owner: str, repo: str, pr_id: str) -> str:
    """Approve a pull request."""
    if not GIT_TOKEN:
        return json.dumps({"error": "GIT_TOKEN environment variable is not set"})
    try:
        with httpx.Client(timeout=HTTP_TIMEOUT) as client:
            if _is_github():
                url = f"{GITHUB_API}/repos/{owner}/{repo}/pulls/{pr_id}/reviews"
                payload = {"event": "APPROVE"}
                resp = client.post(url, headers=_github_headers(), json=payload)
                resp.raise_for_status()
                data = resp.json()
                return json.dumps({
                    "success": True,
                    "reviewId": str(data["id"]),
                    "state": data.get("state", "APPROVED"),
                })
            else:
                url = f"{BITBUCKET_API}/repositories/{owner}/{repo}/pullrequests/{pr_id}/approve"
                resp = client.post(url, headers=_bitbucket_headers())
                resp.raise_for_status()
                return json.dumps({"success": True, "state": "approved"})
    except httpx.HTTPStatusError as exc:
        body = exc.response.text
        return json.dumps({"error": f"HTTP {exc.response.status_code}: {body}"})
    except Exception as exc:
        return json.dumps({"error": f"Unexpected error: {exc}"})


if __name__ == "__main__":
    mcp.run()
