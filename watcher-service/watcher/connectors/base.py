"""Abstract base class and shared types for webhook connectors.

Every external source (Jira, Bitbucket, GitHub, ...) is represented by a
concrete ``BaseConnector`` subclass that knows how to validate, parse, filter,
and normalise the incoming webhook into a ``LighthouseEvent``.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

from fastapi import Request

from ..models.events import LighthouseEvent


@dataclass
class ParsedSourceEvent:
    """Intermediate representation of a webhook payload after initial parsing."""

    source_event_type: str
    source_delivery_id: str
    raw: dict[str, Any]


@dataclass
class ConnectorFilterConfig:
    """Declarative filter knobs shared across connectors.

    Subclasses may extend or ignore individual fields as appropriate for the
    source system.
    """

    allowed_labels: list[str] = field(default_factory=list)
    allowed_types: list[str] = field(default_factory=list)
    allowed_statuses: list[str] = field(default_factory=list)
    skip_assigned: bool = False
    allowed_target_branches: list[str] = field(default_factory=list)
    skip_drafts: bool = True
    skip_self_created: bool = True
    self_bot_name: str = "Lighthouse"


class BaseConnector(ABC):
    """Contract that every webhook connector must fulfil."""

    @property
    @abstractmethod
    def source(self) -> str:
        """Canonical source identifier (e.g. ``"jira"``, ``"bitbucket"``)."""
        ...

    @abstractmethod
    async def validate_webhook(self, request: Request) -> bool:
        """Verify the webhook signature / authenticity.

        Returns ``True`` when the request is genuine, ``False`` otherwise.
        """
        ...

    @abstractmethod
    async def parse_event(self, request: Request) -> ParsedSourceEvent:
        """Extract the interesting bits from the raw HTTP request."""
        ...

    @abstractmethod
    def should_process(self, event: ParsedSourceEvent) -> bool:
        """Decide whether this event is relevant to Lighthouse."""
        ...

    @abstractmethod
    def normalize_event(self, event: ParsedSourceEvent) -> LighthouseEvent:
        """Transform the parsed source event into the unified model."""
        ...

    async def get_health_status(self) -> dict[str, Any]:
        """Simple liveness probe for the connector."""
        return {"healthy": True, "message": f"{self.source} connector is operational"}
