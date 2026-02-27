"""Sandbox-manager main polling loop.

Continuously long-polls an SQS FIFO queue for Lighthouse events, detects each
repository's tech stack, resolves the matching container / model / budget
configuration, launches an ECS Fargate task, writes a "dispatched" audit
record, and finally deletes the SQS message.

Concurrency
-----------
Messages whose ``MessageGroupId`` values differ (i.e. different repositories)
are processed concurrently via ``asyncio.gather``.  Messages within the same
group are still serialised by SQS FIFO ordering guarantees.

Error handling
--------------
* If any step after message receipt fails the message is **not** deleted,
  allowing SQS to redeliver it after the visibility timeout.
* Persistent polling errors trigger exponential back-off (up to 60 s).

Graceful shutdown
-----------------
``SIGTERM`` and ``SIGINT`` set a module-level ``_shutdown`` event which causes
the loop to drain after the current batch completes.
"""

from __future__ import annotations

import asyncio
import json
import os
import signal
import sys
import time
from typing import Any

import boto3
import httpx
import structlog
from dotenv import load_dotenv

from manager.analyzer.tech_stack import TechStackDetector
from manager.config.task_type import get_task_config, get_tech_stack_mapping
from manager.launcher.ecs import EcsTaskLauncher
from manager.services.audit import AuditService

# ---------------------------------------------------------------------------
# Structured logging configuration
# ---------------------------------------------------------------------------

structlog.configure(
    processors=[
        structlog.contextvars.merge_contextvars,
        structlog.processors.add_log_level,
        structlog.processors.StackInfoRenderer(),
        structlog.dev.set_exc_info,
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.processors.JSONRenderer(),
    ],
    wrapper_class=structlog.make_filtering_bound_logger(0),
    context_class=dict,
    logger_factory=structlog.PrintLoggerFactory(),
    cache_logger_on_first_use=True,
)

logger = structlog.get_logger("sandbox_manager")

# ---------------------------------------------------------------------------
# Shutdown signalling
# ---------------------------------------------------------------------------

_shutdown = asyncio.Event()


def _signal_handler(sig: int, _frame: Any) -> None:
    logger.info("shutdown_signal_received", signal=sig)
    _shutdown.set()


# ---------------------------------------------------------------------------
# SQS helpers
# ---------------------------------------------------------------------------

def _receive_messages(sqs_client: Any, queue_url: str) -> list[dict[str, Any]]:
    """Long-poll for up to 10 messages from the FIFO queue."""
    resp = sqs_client.receive_message(
        QueueUrl=queue_url,
        MaxNumberOfMessages=10,
        WaitTimeSeconds=20,
        AttributeNames=["MessageGroupId"],
        MessageAttributeNames=["All"],
    )
    return resp.get("Messages", [])


def _delete_message(sqs_client: Any, queue_url: str, receipt_handle: str) -> None:
    sqs_client.delete_message(
        QueueUrl=queue_url,
        ReceiptHandle=receipt_handle,
    )


# ---------------------------------------------------------------------------
# Event parsing
# ---------------------------------------------------------------------------

def _parse_event(body: str) -> dict[str, Any]:
    """Parse and minimally validate the SQS message body."""
    event: dict[str, Any] = json.loads(body)
    required_keys = {"correlationId", "taskType", "repo", "gitProvider"}
    missing = required_keys - event.keys()
    if missing:
        raise ValueError(f"Event missing required keys: {missing}")
    return event


def _split_repo(repo_full: str) -> tuple[str, str]:
    """Split ``owner/repo`` into its components."""
    parts = repo_full.split("/", 1)
    if len(parts) != 2:
        raise ValueError(f"Invalid repo format (expected owner/repo): {repo_full}")
    return parts[0], parts[1]


# ---------------------------------------------------------------------------
# Single-message processing
# ---------------------------------------------------------------------------

async def _process_message(
    message: dict[str, Any],
    *,
    sqs_client: Any,
    queue_url: str,
    detector: TechStackDetector,
    launcher: EcsTaskLauncher,
    audit: AuditService,
) -> None:
    """Handle one SQS message end-to-end.

    On success the message is deleted.  On failure it is left in the queue
    for SQS retry.
    """
    receipt_handle: str = message["ReceiptHandle"]
    message_id: str = message["MessageId"]
    log = logger.bind(sqs_message_id=message_id)

    try:
        event = _parse_event(message["Body"])
    except (json.JSONDecodeError, ValueError):
        log.exception("invalid_event_payload")
        # Malformed messages will never succeed -- delete to avoid poison-pill.
        _delete_message(sqs_client, queue_url, receipt_handle)
        return

    correlation_id: str = event["correlationId"]
    task_type: str = event["taskType"]
    repo_full: str = event["repo"]
    git_provider: str = event["gitProvider"]
    default_branch: str = event.get("defaultBranch", "main")

    log = log.bind(
        correlation_id=correlation_id,
        task_type=task_type,
        repo=repo_full,
        git_provider=git_provider,
    )
    log.info("processing_event")

    owner, repo_name = _split_repo(repo_full)

    # 1. Detect tech stack
    tech_stack = await detector.detect(
        owner, repo_name, git_provider, default_branch,
    )

    # 2. Resolve configuration
    task_cfg = get_task_config(task_type)
    stack_map = get_tech_stack_mapping(tech_stack)

    # 3. Launch ECS task
    ecs_task_arn = launcher.launch(
        task_definition=stack_map.task_definition,
        container_image=stack_map.container_image,
        correlation_id=correlation_id,
        task_type=task_type,
        model=task_cfg.model,
        max_turns=task_cfg.max_turns,
        max_budget_usd=task_cfg.max_budget_usd,
        event_payload=event,
        git_provider=git_provider,
        repo=repo_full,
        tech_stack=tech_stack,
    )

    # 4. Audit "dispatched"
    audit.mark_dispatched(
        correlation_id=correlation_id,
        tech_stack=tech_stack,
        model=task_cfg.model,
        max_budget_usd=task_cfg.max_budget_usd,
        max_turns=task_cfg.max_turns,
        ecs_task_arn=ecs_task_arn,
    )

    # 5. Success -- remove from queue
    _delete_message(sqs_client, queue_url, receipt_handle)
    log.info("event_dispatched", ecs_task_arn=ecs_task_arn, tech_stack=tech_stack)


# ---------------------------------------------------------------------------
# Batch processing (concurrent by message group)
# ---------------------------------------------------------------------------

async def _process_batch(
    messages: list[dict[str, Any]],
    **kwargs: Any,
) -> None:
    """Process a batch of messages, running different repos concurrently."""
    tasks = [
        _process_message(msg, **kwargs)
        for msg in messages
    ]
    results = await asyncio.gather(*tasks, return_exceptions=True)

    for msg, result in zip(messages, results):
        if isinstance(result, Exception):
            logger.error(
                "message_processing_error",
                sqs_message_id=msg["MessageId"],
                error=str(result),
                error_type=type(result).__name__,
            )


# ---------------------------------------------------------------------------
# Main loop
# ---------------------------------------------------------------------------

async def _run() -> None:
    load_dotenv()

    queue_url = os.environ["SQS_QUEUE_URL"]

    sqs_client = boto3.client("sqs")
    launcher = EcsTaskLauncher()
    audit = AuditService()

    backoff = 1.0
    max_backoff = 60.0

    async with httpx.AsyncClient() as http_client:
        detector = TechStackDetector(http_client)

        logger.info("sandbox_manager_started", queue_url=queue_url)

        while not _shutdown.is_set():
            try:
                messages = await asyncio.to_thread(
                    _receive_messages, sqs_client, queue_url,
                )
            except Exception:
                logger.exception("sqs_receive_error", backoff_s=backoff)
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, max_backoff)
                continue

            if not messages:
                backoff = 1.0  # reset on successful (even empty) poll
                continue

            backoff = 1.0

            logger.info("messages_received", count=len(messages))

            await _process_batch(
                messages,
                sqs_client=sqs_client,
                queue_url=queue_url,
                detector=detector,
                launcher=launcher,
                audit=audit,
            )

    logger.info("sandbox_manager_stopped")


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main() -> None:
    """Install signal handlers and run the async event loop."""
    # Windows does not support adding signal handlers to the asyncio loop,
    # so we fall back to the standard signal module.
    if sys.platform != "win32":
        loop = asyncio.new_event_loop()
        for sig in (signal.SIGTERM, signal.SIGINT):
            loop.add_signal_handler(sig, _shutdown.set)
        loop.run_until_complete(_run())
        loop.close()
    else:
        signal.signal(signal.SIGINT, _signal_handler)
        signal.signal(signal.SIGTERM, _signal_handler)
        asyncio.run(_run())


if __name__ == "__main__":
    main()
