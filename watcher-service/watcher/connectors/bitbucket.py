"""Bitbucket webhook connector.

Handles incoming Bitbucket webhooks for pull-request events, validates HMAC
signatures, filters for relevant PRs, and normalises them into
``LighthouseEvent`` instances.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import uuid
from typing import Any

import structlog
from fastapi import Request

from ..models.events import (
    EventContext,
    EventMetadata,
    LighthouseEvent,
    PullRequestContext,
    Repository,
)
from .base import BaseConnector, ConnectorFilterConfig, ParsedSourceEvent

logger = structlog.get_logger(__name__)

# ---------------------------------------------------------------------------
# Defaults
# ---------------------------------------------------------------------------
_DEFAULT_TARGET_BRANCHES = ["main", "master", "develop"]
_SUPPORTED_PR_EVENTS = {
    "pullrequest:created",
    "pullrequest:updated",
    "pullrequest:comment_created",
}


class BitbucketConnector(BaseConnector):
    """Connector for Bitbucket Cloud webhooks."""

    def __init__(
        self,
        *,
        webhook_secret: str | None = None,
        filter_config: ConnectorFilterConfig | None = None,
    ) -> None:
        self._webhook_secret = webhook_secret or os.environ.get("BITBUCKET_WEBHOOK_SECRET", "")
        cfg = filter_config or ConnectorFilterConfig()
        self._config = ConnectorFilterConfig(
            allowed_labels=cfg.allowed_labels,
            allowed_types=cfg.allowed_types,
            allowed_statuses=cfg.allowed_statuses,
            skip_assigned=cfg.skip_assigned,
            allowed_target_branches=cfg.allowed_target_branches or _DEFAULT_TARGET_BRANCHES,
            skip_drafts=cfg.skip_drafts,
            skip_self_created=cfg.skip_self_created,
            self_bot_name=cfg.self_bot_name,
        )

    # ------------------------------------------------------------------
    # BaseConnector interface
    # ------------------------------------------------------------------

    @property
    def source(self) -> str:
        return "bitbucket"

    async def validate_webhook(self, request: Request) -> bool:
        """Validate the HMAC-SHA256 signature sent by Bitbucket.

        Bitbucket sends the signature in the ``x-hub-signature`` header as
        ``sha256=<hex-digest>``.
        """
        if not self._webhook_secret:
            logger.warning("bitbucket_webhook_secret_not_configured")
            return False

        signature_header = request.headers.get("x-hub-signature", "")
        if not signature_header:
            logger.warning("bitbucket_webhook_missing_signature_header")
            return False

        body = await request.body()

        if "=" in signature_header:
            algorithm, received_signature = signature_header.split("=", 1)
        else:
            logger.warning("bitbucket_webhook_malformed_signature", header=signature_header)
            return False

        if algorithm != "sha256":
            logger.warning("bitbucket_webhook_unsupported_algorithm", algorithm=algorithm)
            return False

        expected_signature = hmac.new(
            self._webhook_secret.encode("utf-8"),
            body,
            hashlib.sha256,
        ).hexdigest()

        is_valid = hmac.compare_digest(expected_signature, received_signature)
        if not is_valid:
            logger.warning("bitbucket_webhook_invalid_signature")
        return is_valid

    async def parse_event(self, request: Request) -> ParsedSourceEvent:
        """Parse the raw Bitbucket webhook into a ``ParsedSourceEvent``."""
        body: dict[str, Any] = await request.json()

        # Bitbucket sends the event key in ``x-event-key`` header.
        source_event_type = request.headers.get("x-event-key", "unknown")

        # Bitbucket provides a hook UUID in ``x-hook-uuid`` and a request UUID
        # in ``x-request-uuid``.
        delivery_id = (
            request.headers.get("x-request-uuid")
            or request.headers.get("x-hook-uuid")
            or str(uuid.uuid4())
        )

        logger.info(
            "bitbucket_event_parsed",
            event_type=source_event_type,
            delivery_id=delivery_id,
        )
        return ParsedSourceEvent(
            source_event_type=source_event_type,
            source_delivery_id=delivery_id,
            raw=body,
        )

    def should_process(self, event: ParsedSourceEvent) -> bool:
        """Determine whether this Bitbucket event is relevant for Lighthouse.

        Criteria:
        1. Must be a supported pull-request event type.
        2. Target branch must be in the allowed list.
        3. Skip drafts if configured.
        4. Skip PRs authored by the Lighthouse bot itself.
        """
        raw = event.raw
        pullrequest: dict[str, Any] = raw.get("pullrequest", {})

        # 1. Event type gate
        if event.source_event_type not in _SUPPORTED_PR_EVENTS:
            logger.debug("bitbucket_event_skipped_type", event_type=event.source_event_type)
            return False

        # 2. Target branch gate
        destination: dict[str, Any] = pullrequest.get("destination", {})
        target_branch: str = destination.get("branch", {}).get("name", "")
        if target_branch not in self._config.allowed_target_branches:
            logger.debug(
                "bitbucket_event_skipped_target_branch",
                target_branch=target_branch,
                allowed=self._config.allowed_target_branches,
            )
            return False

        # 3. Draft gate
        if self._config.skip_drafts:
            # Bitbucket marks draft PRs via the ``draft`` field (bool) or by a
            # title prefix of ``[WIP]`` / ``WIP:``.
            is_draft = pullrequest.get("draft", False)
            title: str = pullrequest.get("title", "")
            if is_draft or title.upper().startswith(("[WIP]", "WIP:", "WIP ")):
                logger.debug("bitbucket_event_skipped_draft", title=title)
                return False

        # 4. Self-authored gate
        if self._config.skip_self_created:
            author: dict[str, Any] = pullrequest.get("author", {})
            author_display = author.get("display_name", "")
            author_nickname = author.get("nickname", "")
            bot_name_lower = self._config.self_bot_name.lower()
            if (
                author_display.lower() == bot_name_lower
                or author_nickname.lower() == bot_name_lower
            ):
                logger.debug(
                    "bitbucket_event_skipped_self_created",
                    author=author_display,
                )
                return False

        logger.info(
            "bitbucket_event_accepted",
            pr_id=pullrequest.get("id"),
            target_branch=target_branch,
            event_type=event.source_event_type,
        )
        return True

    def normalize_event(self, event: ParsedSourceEvent) -> LighthouseEvent:
        """Map a Bitbucket pull-request webhook into the Lighthouse canonical
        event model.

        All supported Bitbucket PR events are mapped to ``task_type="review"``.
        """
        raw = event.raw
        pullrequest: dict[str, Any] = raw.get("pullrequest", {})
        repo_data: dict[str, Any] = raw.get("repository", {})

        # -- Repository -------------------------------------------------------
        repo_full_name: str = repo_data.get("full_name", "")
        parts = repo_full_name.split("/", 1) if repo_full_name else []
        owner = parts[0] if len(parts) == 2 else repo_data.get("owner", {}).get("nickname", "unknown")
        name = parts[1] if len(parts) == 2 else repo_data.get("name", "unknown")

        # Build the clone URL -- prefer HTTPS link from Bitbucket payload.
        links: dict[str, Any] = repo_data.get("links", {})
        html_link: str = ""
        html_links = links.get("html", {})
        if isinstance(html_links, dict):
            html_link = html_links.get("href", "")
        elif isinstance(html_links, list) and html_links:
            html_link = html_links[0].get("href", "")
        repo_url = html_link or f"https://bitbucket.org/{owner}/{name}"

        # Source / destination branches
        source_branch: str = pullrequest.get("source", {}).get("branch", {}).get("name", "")
        target_branch: str = pullrequest.get("destination", {}).get("branch", {}).get("name", "main")

        # Default branch -- use the target as a best guess.
        default_branch = target_branch

        repository = Repository(
            url=repo_url,
            branch=source_branch,
            default_branch=default_branch,
            owner=owner,
            name=name,
            provider="bitbucket",
        )

        # -- Pull request context ---------------------------------------------
        pr_id: str = str(pullrequest.get("id", ""))
        pr_title: str = pullrequest.get("title", "")
        pr_description: str = pullrequest.get("description", "") or ""
        pr_author: str = pullrequest.get("author", {}).get("display_name", "")

        # Diff URL -- Bitbucket exposes it via links.diff.href.
        diff_url: str = ""
        pr_links: dict[str, Any] = pullrequest.get("links", {})
        diff_link = pr_links.get("diff", {})
        if isinstance(diff_link, dict):
            diff_url = diff_link.get("href", "")
        if not diff_url:
            diff_url = f"{repo_url}/pull-requests/{pr_id}/diff"

        pr_context = PullRequestContext(
            id=pr_id,
            title=pr_title,
            description=pr_description,
            diff_url=diff_url,
            author=pr_author,
            source_branch=source_branch,
            target_branch=target_branch,
        )

        correlation_id = str(uuid.uuid4())

        return LighthouseEvent(
            source="bitbucket",
            source_event_type=event.source_event_type,
            task_type="review",
            repository=repository,
            context=EventContext(pull_request=pr_context),
            metadata=EventMetadata(
                source_delivery_id=event.source_delivery_id,
                correlation_id=correlation_id,
            ),
        )
