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


if __name__ == "__main__":
    mcp.run()
