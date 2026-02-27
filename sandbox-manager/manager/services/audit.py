"""Audit trail for Lighthouse task lifecycle events.

Writes structured state transitions to the ``lighthouse-tasks`` DynamoDB
table so downstream dashboards and alerting can track every dispatched task.
"""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

import boto3
import structlog

logger = structlog.get_logger(__name__)

_TASKS_TABLE = "lighthouse-tasks"


class AuditService:
    """Record audit state for Lighthouse tasks in DynamoDB."""

    def __init__(self, dynamodb_resource: Any | None = None) -> None:
        self._dynamo = dynamodb_resource or boto3.resource("dynamodb")
        self._table = self._dynamo.Table(_TASKS_TABLE)

    def mark_dispatched(
        self,
        *,
        correlation_id: str,
        tech_stack: str,
        model: str,
        max_budget_usd: float,
        max_turns: int,
        ecs_task_arn: str,
    ) -> None:
        """Persist (or update) the task record with *dispatched* status.

        Uses an ``UpdateItem`` so that any fields written by earlier stages
        (e.g. ``received``) are preserved.
        """
        log = logger.bind(correlation_id=correlation_id)
        now = datetime.now(timezone.utc).isoformat()

        try:
            self._table.update_item(
                Key={"correlationId": correlation_id},
                UpdateExpression=(
                    "SET #status = :status, "
                    "dispatchedAt = :dispatchedAt, "
                    "techStack = :techStack, "
                    "model = :model, "
                    "maxBudgetUsd = :maxBudgetUsd, "
                    "maxTurns = :maxTurns, "
                    "ecsTaskArn = :ecsTaskArn"
                ),
                ExpressionAttributeNames={
                    "#status": "status",  # 'status' is a DynamoDB reserved word
                },
                ExpressionAttributeValues={
                    ":status": "dispatched",
                    ":dispatchedAt": now,
                    ":techStack": tech_stack,
                    ":model": model,
                    ":maxBudgetUsd": Decimal(str(max_budget_usd)),
                    ":maxTurns": max_turns,
                    ":ecsTaskArn": ecs_task_arn,
                },
            )
            log.info(
                "audit_mark_dispatched",
                ecs_task_arn=ecs_task_arn,
                tech_stack=tech_stack,
            )
        except Exception:
            log.exception("audit_mark_dispatched_failed")
            raise
