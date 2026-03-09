import json
import os
from base64 import b64encode
from typing import Any

import httpx
from mcp.server.fastmcp import FastMCP

mcp = FastMCP("jira-server")

# ---------------------------------------------------------------------------
# Configuration from environment
# ---------------------------------------------------------------------------
JIRA_BASE_URL = os.environ.get("JIRA_BASE_URL", "").rstrip("/")
JIRA_API_TOKEN = os.environ.get("JIRA_API_TOKEN", "")
JIRA_USER_EMAIL = os.environ.get("JIRA_USER_EMAIL", "")

HTTP_TIMEOUT = 30.0


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _auth_headers() -> dict:
    credentials = b64encode(f"{JIRA_USER_EMAIL}:{JIRA_API_TOKEN}".encode()).decode()
    return {
        "Authorization": f"Basic {credentials}",
        "Accept": "application/json",
        "Content-Type": "application/json",
    }


def _api_url(path: str) -> str:
    return f"{JIRA_BASE_URL}{path}"


# ---- ADF (Atlassian Document Format) helpers ----


def _adf_to_plain_text(node: Any) -> str:
    """Recursively convert an ADF document node to plain text."""
    if node is None:
        return ""
    if isinstance(node, str):
        return node

    text_parts: list[str] = []

    if isinstance(node, dict):
        node_type = node.get("type", "")

        # Text node
        if node_type == "text":
            return node.get("text", "")

        # Hard break
        if node_type == "hardBreak":
            return "\n"

        # Emoji
        if node_type == "emoji":
            return node.get("attrs", {}).get("shortName", "")

        # Mention
        if node_type == "mention":
            return node.get("attrs", {}).get("text", "")

        # Media / mediaGroup / mediaSingle — skip
        if node_type in ("media", "mediaGroup", "mediaSingle"):
            return "[media]"

        # Inline card
        if node_type == "inlineCard":
            return node.get("attrs", {}).get("url", "[link]")

        # Process children
        for child in node.get("content", []):
            text_parts.append(_adf_to_plain_text(child))

        joined = "".join(text_parts)

        # Block-level elements get trailing newlines
        if node_type in (
            "paragraph",
            "heading",
            "blockquote",
            "codeBlock",
            "rule",
            "mediaSingle",
        ):
            joined = joined.strip() + "\n\n"
        elif node_type == "listItem":
            joined = "- " + joined.strip() + "\n"
        elif node_type in ("orderedList", "bulletList"):
            joined = joined + "\n"
        elif node_type == "table":
            joined = joined + "\n"
        elif node_type == "tableRow":
            joined = joined.rstrip() + "\n"
        elif node_type == "tableCell" or node_type == "tableHeader":
            joined = joined.strip() + "\t"

        return joined

    return ""


def _text_to_adf(text: str) -> dict:
    """Convert plain text to a minimal ADF document."""
    paragraphs = text.split("\n\n") if "\n\n" in text else [text]
    content = []
    for para in paragraphs:
        para = para.strip()
        if para:
            content.append({
                "type": "paragraph",
                "content": [{"type": "text", "text": para}],
            })
    return {"version": 1, "type": "doc", "content": content}


# ---------------------------------------------------------------------------
# Tools
# ---------------------------------------------------------------------------


@mcp.tool()
def get_ticket(key: str) -> str:
    """Retrieve a Jira ticket by key. Returns summary, description (plain
    text), type, priority, acceptance criteria, labels, and status."""
    if not JIRA_BASE_URL:
        return json.dumps({"error": "JIRA_BASE_URL environment variable is not set"})
    try:
        with httpx.Client(timeout=HTTP_TIMEOUT) as client:
            url = _api_url(f"/rest/api/3/issue/{key}")
            resp = client.get(url, headers=_auth_headers())
            resp.raise_for_status()
            data = resp.json()

        fields = data.get("fields", {})

        # Description — ADF to plain text
        description_adf = fields.get("description")
        description_text = _adf_to_plain_text(description_adf).strip() if description_adf else ""

        # Acceptance criteria — common custom field names
        acceptance_criteria = ""
        for field_name in ("customfield_10035", "customfield_10036", "customfield_10037"):
            ac_field = fields.get(field_name)
            if ac_field:
                if isinstance(ac_field, dict):
                    acceptance_criteria = _adf_to_plain_text(ac_field).strip()
                elif isinstance(ac_field, str):
                    acceptance_criteria = ac_field
                break

        result = {
            "key": data.get("key", key),
            "summary": fields.get("summary", ""),
            "description": description_text,
            "type": fields.get("issuetype", {}).get("name", ""),
            "priority": fields.get("priority", {}).get("name", ""),
            "acceptanceCriteria": acceptance_criteria,
            "labels": fields.get("labels", []),
            "status": fields.get("status", {}).get("name", ""),
        }
        return json.dumps(result)
    except httpx.HTTPStatusError as exc:
        body = exc.response.text
        return json.dumps({"error": f"HTTP {exc.response.status_code}: {body}"})
    except Exception as exc:
        return json.dumps({"error": f"Unexpected error: {exc}"})


@mcp.tool()
def update_ticket(key: str, status: str = "", comment: str = "") -> str:
    """Update a Jira ticket. Optionally transitions the ticket to a new status
    and/or adds a comment."""
    if not JIRA_BASE_URL:
        return json.dumps({"error": "JIRA_BASE_URL environment variable is not set"})
    if not status and not comment:
        return json.dumps({"error": "At least one of 'status' or 'comment' must be provided"})
    results: dict[str, Any] = {"key": key}
    try:
        with httpx.Client(timeout=HTTP_TIMEOUT) as client:
            # --- Transition status ---
            if status:
                # First, get available transitions
                trans_url = _api_url(f"/rest/api/3/issue/{key}/transitions")
                trans_resp = client.get(trans_url, headers=_auth_headers())
                trans_resp.raise_for_status()
                transitions = trans_resp.json().get("transitions", [])

                target_transition = None
                for t in transitions:
                    if t.get("name", "").lower() == status.lower() or t.get("to", {}).get("name", "").lower() == status.lower():
                        target_transition = t
                        break

                if target_transition is None:
                    available = [f"{t['name']} (-> {t.get('to', {}).get('name', '?')})" for t in transitions]
                    return json.dumps({
                        "error": f"No transition found for status '{status}'. Available: {available}",
                    })

                payload = {"transition": {"id": target_transition["id"]}}
                resp = client.post(trans_url, headers=_auth_headers(), json=payload)
                resp.raise_for_status()
                results["statusTransition"] = {
                    "success": True,
                    "transitionId": target_transition["id"],
                    "newStatus": target_transition.get("to", {}).get("name", status),
                }

            # --- Add comment ---
            if comment:
                comment_url = _api_url(f"/rest/api/3/issue/{key}/comment")
                payload = {"body": _text_to_adf(comment)}
                resp = client.post(comment_url, headers=_auth_headers(), json=payload)
                resp.raise_for_status()
                comment_data = resp.json()
                results["comment"] = {
                    "success": True,
                    "commentId": comment_data.get("id", ""),
                }

        results["success"] = True
        return json.dumps(results)
    except httpx.HTTPStatusError as exc:
        body = exc.response.text
        return json.dumps({"error": f"HTTP {exc.response.status_code}: {body}"})
    except Exception as exc:
        return json.dumps({"error": f"Unexpected error: {exc}"})


@mcp.tool()
def add_comment(key: str, comment: str) -> str:
    """Add a comment to a Jira ticket. The comment is sent in ADF format."""
    if not JIRA_BASE_URL:
        return json.dumps({"error": "JIRA_BASE_URL environment variable is not set"})
    try:
        with httpx.Client(timeout=HTTP_TIMEOUT) as client:
            url = _api_url(f"/rest/api/3/issue/{key}/comment")
            payload = {"body": _text_to_adf(comment)}
            resp = client.post(url, headers=_auth_headers(), json=payload)
            resp.raise_for_status()
            data = resp.json()
            return json.dumps({
                "success": True,
                "key": key,
                "commentId": data.get("id", ""),
            })
    except httpx.HTTPStatusError as exc:
        body = exc.response.text
        return json.dumps({"error": f"HTTP {exc.response.status_code}: {body}"})
    except Exception as exc:
        return json.dumps({"error": f"Unexpected error: {exc}"})


@mcp.tool()
def get_linked_tickets(key: str) -> str:
    """Get all linked issues for a Jira ticket."""
    if not JIRA_BASE_URL:
        return json.dumps({"error": "JIRA_BASE_URL environment variable is not set"})
    try:
        with httpx.Client(timeout=HTTP_TIMEOUT) as client:
            url = _api_url(f"/rest/api/3/issue/{key}")
            resp = client.get(url, headers=_auth_headers(), params={"fields": "issuelinks"})
            resp.raise_for_status()
            data = resp.json()

        issue_links = data.get("fields", {}).get("issuelinks", [])
        linked: list[dict] = []
        for link in issue_links:
            link_type = link.get("type", {}).get("name", "")
            if "outwardIssue" in link:
                issue = link["outwardIssue"]
                direction = link.get("type", {}).get("outward", "relates to")
                linked.append({
                    "key": issue.get("key", ""),
                    "summary": issue.get("fields", {}).get("summary", ""),
                    "status": issue.get("fields", {}).get("status", {}).get("name", ""),
                    "type": issue.get("fields", {}).get("issuetype", {}).get("name", ""),
                    "linkType": link_type,
                    "direction": direction,
                })
            if "inwardIssue" in link:
                issue = link["inwardIssue"]
                direction = link.get("type", {}).get("inward", "is related to")
                linked.append({
                    "key": issue.get("key", ""),
                    "summary": issue.get("fields", {}).get("summary", ""),
                    "status": issue.get("fields", {}).get("status", {}).get("name", ""),
                    "type": issue.get("fields", {}).get("issuetype", {}).get("name", ""),
                    "linkType": link_type,
                    "direction": direction,
                })

        return json.dumps({"key": key, "linkedIssues": linked, "count": len(linked)})
    except httpx.HTTPStatusError as exc:
        body = exc.response.text
        return json.dumps({"error": f"HTTP {exc.response.status_code}: {body}"})
    except Exception as exc:
        return json.dumps({"error": f"Unexpected error: {exc}"})


@mcp.tool()
def create_epic(title: str, description: str, acceptance_criteria: str = "") -> str:
    """Create a Jira Epic. Returns the new epic key and URL."""
    if not JIRA_BASE_URL:
        return json.dumps({"error": "JIRA_BASE_URL environment variable is not set"})

    # Resolve the project key from JIRA_PROJECT_KEY env var or derive from JIRA_BASE_URL
    project_key = os.environ.get("JIRA_PROJECT_KEY", "")
    if not project_key:
        return json.dumps({"error": "JIRA_PROJECT_KEY environment variable is not set"})

    body_text = description
    if acceptance_criteria:
        body_text += f"\n\nAcceptance Criteria:\n{acceptance_criteria}"

    try:
        with httpx.Client(timeout=HTTP_TIMEOUT) as client:
            payload: dict[str, Any] = {
                "fields": {
                    "project": {"key": project_key},
                    "summary": title,
                    "description": _text_to_adf(body_text),
                    "issuetype": {"name": "Epic"},
                    "labels": ["lighthouse"],
                }
            }
            # Epic name field (required in some Jira configs)
            try:
                payload["fields"]["customfield_10011"] = title
            except Exception:
                pass

            resp = client.post(_api_url("/rest/api/3/issue"), headers=_auth_headers(), json=payload)
            resp.raise_for_status()
            data = resp.json()
            epic_key = data.get("key", "")
            return json.dumps({
                "success": True,
                "key": epic_key,
                "url": f"{JIRA_BASE_URL}/browse/{epic_key}",
                "title": title,
            })
    except httpx.HTTPStatusError as exc:
        body = exc.response.text
        return json.dumps({"error": f"HTTP {exc.response.status_code}: {body}"})
    except Exception as exc:
        return json.dumps({"error": f"Unexpected error: {exc}"})


@mcp.tool()
def create_story(
    epic_key: str,
    title: str,
    description: str,
    story_points: int = 3,
    labels: list[str] | None = None,
) -> str:
    """Create a Jira Story linked to an Epic. Returns the new story key and URL."""
    if not JIRA_BASE_URL:
        return json.dumps({"error": "JIRA_BASE_URL environment variable is not set"})

    project_key = os.environ.get("JIRA_PROJECT_KEY", "")
    if not project_key:
        return json.dumps({"error": "JIRA_PROJECT_KEY environment variable is not set"})

    story_labels = ["lighthouse"] + (labels or [])

    try:
        with httpx.Client(timeout=HTTP_TIMEOUT) as client:
            payload: dict[str, Any] = {
                "fields": {
                    "project": {"key": project_key},
                    "summary": title,
                    "description": _text_to_adf(description),
                    "issuetype": {"name": "Story"},
                    "labels": story_labels,
                    "customfield_10016": story_points,   # story points (next-gen)
                    "customfield_10014": epic_key,        # epic link
                }
            }
            resp = client.post(_api_url("/rest/api/3/issue"), headers=_auth_headers(), json=payload)
            resp.raise_for_status()
            data = resp.json()
            story_key = data.get("key", "")
            return json.dumps({
                "success": True,
                "key": story_key,
                "epic_key": epic_key,
                "url": f"{JIRA_BASE_URL}/browse/{story_key}",
                "title": title,
                "story_points": story_points,
            })
    except httpx.HTTPStatusError as exc:
        body = exc.response.text
        return json.dumps({"error": f"HTTP {exc.response.status_code}: {body}"})
    except Exception as exc:
        return json.dumps({"error": f"Unexpected error: {exc}"})


@mcp.tool()
def get_next_ticket(repo: str = "", assignee: str = "") -> str:
    """Get open, unassigned Jira tickets ordered by priority for the current project.
    Optionally filter by repo label or assignee. Returns tickets suitable for pickup."""
    if not JIRA_BASE_URL:
        return json.dumps({"error": "JIRA_BASE_URL environment variable is not set"})

    project_key = os.environ.get("JIRA_PROJECT_KEY", "")
    if not project_key:
        return json.dumps({"error": "JIRA_PROJECT_KEY environment variable is not set"})

    # Build JQL query: open stories/bugs with lighthouse label, unassigned, ordered by priority
    jql_parts = [
        f"project = {project_key}",
        'issuetype in ("Story", "Bug", "Task")',
        'status in ("To Do", "Open", "Backlog", "Ready for Development")',
        "assignee is EMPTY",
        'labels = "lighthouse"',
    ]
    if repo:
        safe_repo = repo.replace('"', "").replace("/", "-")
        jql_parts.append(f'labels = "{safe_repo}"')

    jql = " AND ".join(jql_parts) + " ORDER BY priority ASC, created ASC"

    try:
        with httpx.Client(timeout=HTTP_TIMEOUT) as client:
            params = {
                "jql": jql,
                "maxResults": 10,
                "fields": "summary,status,priority,issuetype,labels,customfield_10016,customfield_10014,issuelinks",
            }
            resp = client.get(_api_url("/rest/api/3/search"), headers=_auth_headers(), params=params)
            resp.raise_for_status()
            data = resp.json()

        tickets = []
        for issue in data.get("issues", []):
            fields = issue.get("fields", {})
            # Check for blocking links
            issue_links = fields.get("issuelinks", [])
            blockers = [
                lnk["inwardIssue"]["key"]
                for lnk in issue_links
                if lnk.get("type", {}).get("inward", "") in ("is blocked by", "blocks")
                and "inwardIssue" in lnk
                and lnk["inwardIssue"].get("fields", {}).get("status", {}).get("name", "") not in ("Done", "Closed", "Resolved")
            ]
            tickets.append({
                "key": issue.get("key", ""),
                "summary": fields.get("summary", ""),
                "type": fields.get("issuetype", {}).get("name", ""),
                "priority": fields.get("priority", {}).get("name", "Medium"),
                "status": fields.get("status", {}).get("name", ""),
                "story_points": fields.get("customfield_10016"),
                "epic_key": fields.get("customfield_10014"),
                "labels": fields.get("labels", []),
                "open_blockers": blockers,
                "url": f"{JIRA_BASE_URL}/browse/{issue.get('key', '')}",
            })

        return json.dumps({
            "success": True,
            "tickets": tickets,
            "total": data.get("total", 0),
            "recommendation": tickets[0]["key"] if tickets and not tickets[0]["open_blockers"] else None,
        })
    except httpx.HTTPStatusError as exc:
        body = exc.response.text
        return json.dumps({"error": f"HTTP {exc.response.status_code}: {body}"})
    except Exception as exc:
        return json.dumps({"error": f"Unexpected error: {exc}"})


if __name__ == "__main__":
    mcp.run()
