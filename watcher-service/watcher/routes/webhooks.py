"""Webhook route handlers.

Exposes ``POST /webhooks/jira``, ``POST /webhooks/bitbucket``, and
``GET /health``.  Each webhook endpoint follows the same pipeline:

1. Validate HMAC signature.
2. Parse the source-specific payload.
3. Idempotency check (DynamoDB).
4. Filter (connector + global rules).
5. Normalise into ``LighthouseEvent``.
6. Write ``"queued"`` audit record (DynamoDB).
7. Push to SQS FIFO.
8. Return ``200 OK``.
"""

from __future__ import annotations

import json
import os
from typing import Any

import boto3
import structlog
from fastapi import APIRouter, Request, Response

from ..connectors.base import BaseConnector, ParsedSourceEvent
from ..connectors.bitbucket import BitbucketConnector
from ..connectors.jira import JiraConnector
from ..models.events import LighthouseEvent
from ..services.audit import AuditService
from ..services.event_filter import EventFilterService
from ..services.idempotency import IdempotencyService

logger = structlog.get_logger(__name__)

router = APIRouter()

# ---------------------------------------------------------------------------
# Singletons (created lazily on first request via the lifespan helpers)
# ---------------------------------------------------------------------------
_jira_connector: JiraConnector | None = None
_bitbucket_connector: BitbucketConnector | None = None
_idempotency_service: IdempotencyService | None = None
_audit_service: AuditService | None = None
_event_filter: EventFilterService | None = None
_sqs_client: Any = None
_sqs_queue_url: str = ""


def _get_jira_connector() -> JiraConnector:
    global _jira_connector
    if _jira_connector is None:
        _jira_connector = JiraConnector()
    return _jira_connector


def _get_bitbucket_connector() -> BitbucketConnector:
    global _bitbucket_connector
    if _bitbucket_connector is None:
        _bitbucket_connector = BitbucketConnector()
    return _bitbucket_connector


def _get_idempotency_service() -> IdempotencyService:
    global _idempotency_service
    if _idempotency_service is None:
        _idempotency_service = IdempotencyService()
    return _idempotency_service


def _get_audit_service() -> AuditService:
    global _audit_service
    if _audit_service is None:
        _audit_service = AuditService()
    return _audit_service


def _get_event_filter() -> EventFilterService:
    global _event_filter
    if _event_filter is None:
        _event_filter = EventFilterService()
    return _event_filter


def _get_sqs_client() -> Any:
    global _sqs_client
    if _sqs_client is None:
        _sqs_client = boto3.client(
            "sqs",
            region_name=os.environ.get("AWS_REGION", "us-east-1"),
        )
    return _sqs_client


def _get_sqs_queue_url() -> str:
    global _sqs_queue_url
    if not _sqs_queue_url:
        _sqs_queue_url = os.environ.get("SQS_QUEUE_URL", "")
        if not _sqs_queue_url:
            logger.warning("sqs_queue_url_not_configured")
    return _sqs_queue_url


# ---------------------------------------------------------------------------
# SQS FIFO helper
# ---------------------------------------------------------------------------

def _push_to_sqs(event: LighthouseEvent) -> None:
    """Push a normalised event to the SQS FIFO queue.

    ``MessageGroupId``          = ``{owner}/{repo}``
    ``MessageDeduplicationId``  = ``correlationId``
    """
    queue_url = _get_sqs_queue_url()
    if not queue_url:
        logger.error("sqs_push_skipped_no_queue_url")
        return

    client = _get_sqs_client()
    group_id = f"{event.repository.owner}/{event.repository.name}"
    dedup_id = event.metadata.correlation_id
    body = event.model_dump_json()

    try:
        response = client.send_message(
            QueueUrl=queue_url,
            MessageBody=body,
            MessageGroupId=group_id,
            MessageDeduplicationId=dedup_id,
        )
        logger.info(
            "sqs_message_sent",
            message_id=response.get("MessageId"),
            group_id=group_id,
            dedup_id=dedup_id,
        )
    except Exception:
        logger.exception("sqs_push_failed", group_id=group_id, dedup_id=dedup_id)
        raise


# ---------------------------------------------------------------------------
# Generic webhook pipeline
# ---------------------------------------------------------------------------

async def _handle_webhook(connector: BaseConnector, request: Request) -> Response:
    """Shared pipeline for every webhook source."""

    # 1. Validate signature
    is_valid = await connector.validate_webhook(request)
    if not is_valid:
        logger.warning("webhook_signature_invalid", source=connector.source)
        return Response(content=json.dumps({"error": "Invalid signature"}), status_code=401, media_type="application/json")

    # 2. Parse
    parsed: ParsedSourceEvent = await connector.parse_event(request)

    # 3. Idempotency
    idempotency = _get_idempotency_service()
    if idempotency.is_duplicate(connector.source, parsed.source_delivery_id):
        logger.info(
            "webhook_duplicate_skipped",
            source=connector.source,
            delivery_id=parsed.source_delivery_id,
        )
        return Response(
            content=json.dumps({"status": "duplicate", "message": "Event already processed"}),
            status_code=200,
            media_type="application/json",
        )

    # 4. Filter
    event_filter = _get_event_filter()
    if not event_filter.should_process(connector, parsed):
        return Response(
            content=json.dumps({"status": "skipped", "message": "Event filtered out"}),
            status_code=200,
            media_type="application/json",
        )

    # 5. Normalise
    event: LighthouseEvent = connector.normalize_event(parsed)

    # 6. Audit
    audit = _get_audit_service()
    audit.write_queued(event)

    # 7. SQS
    _push_to_sqs(event)

    # 8. Respond
    logger.info(
        "webhook_processed",
        source=connector.source,
        correlation_id=event.metadata.correlation_id,
        task_type=event.task_type,
    )
    return Response(
        content=json.dumps({
            "status": "accepted",
            "correlationId": event.metadata.correlation_id,
            "eventId": event.event_id,
        }),
        status_code=200,
        media_type="application/json",
    )


# ---------------------------------------------------------------------------
# Route definitions
# ---------------------------------------------------------------------------

@router.post("/webhooks/jira")
async def jira_webhook(request: Request) -> Response:
    """Receive a Jira webhook."""
    return await _handle_webhook(_get_jira_connector(), request)


@router.post("/webhooks/bitbucket")
async def bitbucket_webhook(request: Request) -> Response:
    """Receive a Bitbucket webhook."""
    return await _handle_webhook(_get_bitbucket_connector(), request)


@router.get("/health")
async def health_check() -> dict[str, Any]:
    """Aggregate health status from all connectors."""
    jira_status = await _get_jira_connector().get_health_status()
    bb_status = await _get_bitbucket_connector().get_health_status()

    return {
        "status": "healthy",
        "service": "watcher-service",
        "connectors": {
            "jira": jira_status,
            "bitbucket": bb_status,
        },
    }
