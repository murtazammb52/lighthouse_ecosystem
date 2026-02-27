"""Audit trail writer.

Every event that passes filtering is recorded in the ``lighthouse-tasks``
DynamoDB table with an initial status of ``"queued"``.  This gives downstream
services (and operators) a single place to query the full lifecycle of a task.
"""

from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import Any, Optional

import boto3
import structlog

from ..models.events import LighthouseEvent

logger = structlog.get_logger(__name__)

_TABLE_NAME = os.environ.get("TASKS_TABLE", "lighthouse-tasks")


class AuditService:
    """Writes audit records to the ``lighthouse-tasks`` DynamoDB table."""

    def __init__(self, *, table_name: str | None = None, dynamodb_resource: Optional[object] = None) -> None:
        self._table_name = table_name or _TABLE_NAME
        resource = dynamodb_resource or boto3.resource(
            "dynamodb",
            region_name=os.environ.get("AWS_REGION", "us-east-1"),
        )
        self._table = resource.Table(self._table_name)

    def write_queued(self, event: LighthouseEvent) -> None:
        """Persist the initial ``"queued"`` audit record for *event*.

        The partition key is ``correlationId`` (from the event metadata).
        """
        now = datetime.now(timezone.utc).isoformat()

        item: dict[str, Any] = {
            "correlationId": event.metadata.correlation_id,
            "eventId": event.event_id,
            "status": "queued",
            "queuedAt": now,
            "source": event.source,
            "sourceEventType": event.source_event_type,
            "taskType": event.task_type,
            "repository": {
                "url": event.repository.url,
                "branch": event.repository.branch,
                "defaultBranch": event.repository.default_branch,
                "owner": event.repository.owner,
                "name": event.repository.name,
                "provider": event.repository.provider,
            },
            "eventPayload": event.model_dump(mode="json"),
            "sourceDeliveryId": event.metadata.source_delivery_id,
            "createdAt": now,
            "updatedAt": now,
        }

        try:
            self._table.put_item(Item=item)
            logger.info(
                "audit_queued_written",
                correlation_id=event.metadata.correlation_id,
                task_type=event.task_type,
                source=event.source,
            )
        except Exception:
            logger.exception(
                "audit_write_failed",
                correlation_id=event.metadata.correlation_id,
            )
            raise
