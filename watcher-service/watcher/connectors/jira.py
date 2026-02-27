"""Jira webhook connector.

Handles incoming Jira webhooks, validates HMAC signatures, filters for
Lighthouse-relevant issues, and normalises them into ``LighthouseEvent``
instances.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import re
import uuid
from typing import Any

import structlog
from fastapi import Request

from ..models.events import (
    EventContext,
    EventMetadata,
    JiraTicketContext,
    LighthouseEvent,
    Repository,
)
from .base import BaseConnector, ConnectorFilterConfig, ParsedSourceEvent

logger = structlog.get_logger(__name__)

# ---------------------------------------------------------------------------
# Defaults
# ---------------------------------------------------------------------------
_DEFAULT_ALLOWED_LABELS = ["lighthouse", "auto-implement"]
_DEFAULT_ALLOWED_TYPES = ["Story", "Bug"]
_DEFAULT_ALLOWED_STATUSES = ["To Do", "Open", "Backlog", "Selected for Development"]

# Regex for extracting repo coordinates from a Jira label like ``repo:owner/name``
_REPO_LABEL_PATTERN = re.compile(r"^repo:(?P<owner>[^/]+)/(?P<name>.+)$")

# Pattern to extract acceptance criteria from issue description.
# Matches a heading like "## Acceptance Criteria" or "h2. Acceptance Criteria"
# and captures everything until the next heading or end of string.
_AC_PATTERN = re.compile(
    r"(?:^|\n)(?:#{1,3}\s*|h[1-6]\.\s*)Acceptance\s+Criteria\s*\n(.*?)(?=\n(?:#{1,3}\s|h[1-6]\.)|$)",
    re.IGNORECASE | re.DOTALL,
)


class JiraConnector(BaseConnector):
    """Connector for Atlassian Jira webhooks."""

    def __init__(
        self,
        *,
        webhook_secret: str | None = None,
        filter_config: ConnectorFilterConfig | None = None,
    ) -> None:
        self._webhook_secret = webhook_secret or os.environ.get("JIRA_WEBHOOK_SECRET", "")
        cfg = filter_config or ConnectorFilterConfig()
        # Apply sensible defaults when the caller hasn't explicitly configured.
        self._config = ConnectorFilterConfig(
            allowed_labels=cfg.allowed_labels or _DEFAULT_ALLOWED_LABELS,
            allowed_types=cfg.allowed_types or _DEFAULT_ALLOWED_TYPES,
            allowed_statuses=cfg.allowed_statuses or _DEFAULT_ALLOWED_STATUSES,
            skip_assigned=cfg.skip_assigned,
            allowed_target_branches=cfg.allowed_target_branches,
            skip_drafts=cfg.skip_drafts,
            skip_self_created=cfg.skip_self_created,
            self_bot_name=cfg.self_bot_name,
        )

    # ------------------------------------------------------------------
    # BaseConnector interface
    # ------------------------------------------------------------------

    @property
    def source(self) -> str:
        return "jira"

    async def validate_webhook(self, request: Request) -> bool:
        """Validate the HMAC-SHA256 signature sent by Jira.

        Jira sends the signature in the ``x-hub-signature`` header in the form
        ``sha256=<hex-digest>``.
        """
        if not self._webhook_secret:
            logger.warning("jira_webhook_secret_not_configured")
            return False

        signature_header = request.headers.get("x-hub-signature", "")
        if not signature_header:
            logger.warning("jira_webhook_missing_signature_header")
            return False

        body = await request.body()

        # The header value is "sha256=<hex>"
        if "=" in signature_header:
            algorithm, received_signature = signature_header.split("=", 1)
        else:
            logger.warning("jira_webhook_malformed_signature", header=signature_header)
            return False

        if algorithm != "sha256":
            logger.warning("jira_webhook_unsupported_algorithm", algorithm=algorithm)
            return False

        expected_signature = hmac.new(
            self._webhook_secret.encode("utf-8"),
            body,
            hashlib.sha256,
        ).hexdigest()

        is_valid = hmac.compare_digest(expected_signature, received_signature)
        if not is_valid:
            logger.warning("jira_webhook_invalid_signature")
        return is_valid

    async def parse_event(self, request: Request) -> ParsedSourceEvent:
        """Parse the raw Jira webhook into a ``ParsedSourceEvent``."""
        body: dict[str, Any] = await request.json()
        source_event_type = body.get("webhookEvent", "unknown")
        # Jira doesn't provide a dedicated delivery-ID header by default; fall
        # back to the ``x-atlassian-webhook-identifier`` or generate one.
        delivery_id = (
            request.headers.get("x-atlassian-webhook-identifier")
            or request.headers.get("x-request-id")
            or str(uuid.uuid4())
        )

        logger.info(
            "jira_event_parsed",
            event_type=source_event_type,
            delivery_id=delivery_id,
        )
        return ParsedSourceEvent(
            source_event_type=source_event_type,
            source_delivery_id=delivery_id,
            raw=body,
        )

    def should_process(self, event: ParsedSourceEvent) -> bool:
        """Determine whether this Jira event is relevant for Lighthouse.

        Criteria:
        1. Must be an issue-related event (``jira:issue_created`` or
           ``jira:issue_updated``).
        2. The issue must carry at least one of the allowed labels.
        3. The issue type must be in the allowed list.
        4. The issue status must be in the allowed list.
        5. If ``skip_assigned`` is set, skip issues that already have an
           assignee (that is not the bot itself).
        """
        raw = event.raw
        issue: dict[str, Any] = raw.get("issue", {})
        fields: dict[str, Any] = issue.get("fields", {})

        # 1. Event type gate
        if event.source_event_type not in ("jira:issue_created", "jira:issue_updated"):
            logger.debug("jira_event_skipped_type", event_type=event.source_event_type)
            return False

        # 2. Label gate
        labels: list[str] = [lbl if isinstance(lbl, str) else lbl.get("name", "") for lbl in fields.get("labels", [])]
        labels_lower = {lbl.lower() for lbl in labels}
        allowed_lower = {lbl.lower() for lbl in self._config.allowed_labels}
        if not labels_lower & allowed_lower:
            logger.debug("jira_event_skipped_labels", labels=labels)
            return False

        # 3. Issue type gate
        issue_type: str = (fields.get("issuetype") or {}).get("name", "")
        if issue_type not in self._config.allowed_types:
            logger.debug("jira_event_skipped_type_name", issue_type=issue_type)
            return False

        # 4. Status gate
        status: str = (fields.get("status") or {}).get("name", "")
        if self._config.allowed_statuses and status not in self._config.allowed_statuses:
            logger.debug("jira_event_skipped_status", status=status)
            return False

        # 5. Assignee gate
        if self._config.skip_assigned:
            assignee = fields.get("assignee")
            if assignee is not None:
                assignee_name = assignee.get("displayName", "")
                if assignee_name != self._config.self_bot_name:
                    logger.debug("jira_event_skipped_assigned", assignee=assignee_name)
                    return False

        logger.info(
            "jira_event_accepted",
            issue_key=issue.get("key"),
            issue_type=issue_type,
            status=status,
        )
        return True

    def normalize_event(self, event: ParsedSourceEvent) -> LighthouseEvent:
        """Map a Jira issue into the Lighthouse canonical event model.

        Task type mapping:
        - Story  -> ``implement``
        - Bug    -> ``fix``
        - (other -> ``implement`` as fallback)

        Repository extraction priority:
        1. Custom field ``customfield_10100`` (string URL).
        2. Label matching ``repo:owner/name``.
        """
        raw = event.raw
        issue: dict[str, Any] = raw.get("issue", {})
        fields: dict[str, Any] = issue.get("fields", {})

        # -- Task type --------------------------------------------------------
        issue_type_name: str = (fields.get("issuetype") or {}).get("name", "")
        task_type = _map_jira_type_to_task(issue_type_name)

        # -- Labels -----------------------------------------------------------
        labels: list[str] = [
            lbl if isinstance(lbl, str) else lbl.get("name", "")
            for lbl in fields.get("labels", [])
        ]

        # -- Repository -------------------------------------------------------
        repository = _extract_repository(fields, labels)

        # -- Acceptance criteria ----------------------------------------------
        description_raw: str = fields.get("description") or ""
        # Prefer a dedicated custom field; fall back to regex in description.
        acceptance_criteria: str = (
            fields.get("customfield_10101")  # common AC custom field
            or _extract_ac_from_description(description_raw)
        )

        # -- Jira ticket context ----------------------------------------------
        jira_context = JiraTicketContext(
            key=issue.get("key", ""),
            summary=fields.get("summary", ""),
            description=description_raw,
            type=issue_type_name,
            priority=(fields.get("priority") or {}).get("name", "Medium"),
            acceptance_criteria=acceptance_criteria,
            labels=labels,
        )

        correlation_id = str(uuid.uuid4())

        return LighthouseEvent(
            source="jira",
            source_event_type=event.source_event_type,
            task_type=task_type,  # type: ignore[arg-type]
            repository=repository,
            context=EventContext(jira_ticket=jira_context),
            metadata=EventMetadata(
                source_delivery_id=event.source_delivery_id,
                correlation_id=correlation_id,
            ),
        )


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

_TYPE_MAP: dict[str, str] = {
    "Story": "implement",
    "Bug": "fix",
    "Task": "implement",
    "Sub-task": "implement",
    "Epic": "implement",
}


def _map_jira_type_to_task(issue_type: str) -> str:
    return _TYPE_MAP.get(issue_type, "implement")


def _extract_repository(fields: dict[str, Any], labels: list[str]) -> Repository:
    """Best-effort extraction of repository coordinates from Jira fields.

    Strategy:
    1. ``customfield_10100`` -- free-text repo URL
       (e.g. ``https://bitbucket.org/owner/repo``)
    2. A label matching ``repo:<owner>/<name>``
    3. Fallback to placeholder values so the event is still valid.
    """
    owner = ""
    name = ""
    url = ""
    provider: str = "bitbucket"

    # 1. Custom field (URL string)
    repo_field: str = fields.get("customfield_10100") or ""
    if repo_field:
        url = repo_field.strip()
        parts = url.rstrip("/").split("/")
        if len(parts) >= 2:
            owner = parts[-2]
            name = parts[-1]
        if "github" in url:
            provider = "github"

    # 2. Label pattern
    if not owner:
        for lbl in labels:
            match = _REPO_LABEL_PATTERN.match(lbl)
            if match:
                owner = match.group("owner")
                name = match.group("name")
                url = f"https://bitbucket.org/{owner}/{name}"
                break

    # 3. Fallback
    if not owner:
        owner = "unknown"
        name = "unknown"
        url = ""

    return Repository(
        url=url,
        branch=fields.get("customfield_10102", "main"),  # optional branch field
        default_branch="main",
        owner=owner,
        name=name,
        provider=provider,  # type: ignore[arg-type]
    )


def _extract_ac_from_description(description: str) -> str:
    """Try to pull acceptance criteria from a Jira description body."""
    if not description:
        return ""
    match = _AC_PATTERN.search(description)
    if match:
        return match.group(1).strip()
    return ""
