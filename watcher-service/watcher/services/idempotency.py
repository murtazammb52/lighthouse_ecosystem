"""DynamoDB-backed idempotency check.

Before processing a webhook we store its unique delivery key in the
``lighthouse-idempotency`` table.  If a record already exists the event is a
duplicate and should be silently dropped.

Records are written with a TTL of 24 hours so the table self-cleans.
"""

from __future__ import annotations

import os
import time
from typing import Optional

import boto3
import structlog
from botocore.exceptions import ClientError

logger = structlog.get_logger(__name__)

_TABLE_NAME = os.environ.get("IDEMPOTENCY_TABLE", "lighthouse-idempotency")
_TTL_SECONDS = 24 * 60 * 60  # 24 hours


class IdempotencyService:
    """Thin wrapper around a DynamoDB table used for webhook deduplication."""

    def __init__(self, *, table_name: str | None = None, dynamodb_resource: Optional[object] = None) -> None:
        self._table_name = table_name or _TABLE_NAME
        resource = dynamodb_resource or boto3.resource(
            "dynamodb",
            region_name=os.environ.get("AWS_REGION", "us-east-1"),
        )
        self._table = resource.Table(self._table_name)

    def _build_key(self, source: str, source_delivery_id: str) -> str:
        """Build the composite primary key ``{source}#{source_delivery_id}``."""
        return f"{source}#{source_delivery_id}"

    def is_duplicate(self, source: str, source_delivery_id: str) -> bool:
        """Check whether this event has already been seen.

        Returns ``True`` when the event is a **duplicate** (already processed),
        ``False`` when it is **new** (and records it for future checks).
        """
        key = self._build_key(source, source_delivery_id)

        try:
            # Conditional put -- only succeeds if the key does NOT already exist.
            self._table.put_item(
                Item={
                    "idempotencyKey": key,
                    "source": source,
                    "sourceDeliveryId": source_delivery_id,
                    "createdAt": int(time.time()),
                    "ttl": int(time.time()) + _TTL_SECONDS,
                },
                ConditionExpression="attribute_not_exists(idempotencyKey)",
            )
            logger.info("idempotency_new_event", key=key)
            return False  # new event
        except ClientError as exc:
            error_code = exc.response.get("Error", {}).get("Code", "")
            if error_code == "ConditionalCheckFailedException":
                logger.info("idempotency_duplicate_event", key=key)
                return True  # duplicate
            # Any other DynamoDB error -- let it propagate.
            logger.error("idempotency_dynamodb_error", error=str(exc), key=key)
            raise
