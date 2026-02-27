"""Unified event models for the Lighthouse watcher service.

These Pydantic models define the canonical event schema that all source-specific
webhooks (Jira, Bitbucket, GitHub) are normalized into before being dispatched
to downstream services via SQS FIFO.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Literal, Optional

from pydantic import BaseModel, Field


class Repository(BaseModel):
    """Source-code repository coordinates."""

    url: str
    branch: str
    default_branch: str = "main"
    owner: str
    name: str
    provider: Literal["bitbucket", "github"]


class PullRequestContext(BaseModel):
    """Context extracted from a pull-request webhook."""

    id: str
    title: str
    description: str
    diff_url: str
    author: str
    source_branch: str
    target_branch: str


class JiraTicketContext(BaseModel):
    """Context extracted from a Jira issue webhook."""

    key: str
    summary: str
    description: str
    type: str
    priority: str
    acceptance_criteria: str = ""
    labels: list[str] = []


class EventContext(BaseModel):
    """Polymorphic context container -- exactly one of the fields is populated."""

    pull_request: Optional[PullRequestContext] = None
    jira_ticket: Optional[JiraTicketContext] = None


class EventMetadata(BaseModel):
    """Tracing / delivery metadata attached to every event."""

    source_delivery_id: str
    correlation_id: str = Field(default_factory=lambda: str(uuid.uuid4()))


class LighthouseEvent(BaseModel):
    """The canonical event that the watcher service produces.

    Every webhook from every source is normalised into this shape before it is
    written to the audit table and pushed onto SQS FIFO.
    """

    event_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    timestamp: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
    )
    source: Literal["jira", "bitbucket", "github"]
    source_event_type: str
    task_type: Literal["review", "implement", "fix", "test"]
    repository: Repository
    context: EventContext
    metadata: EventMetadata
