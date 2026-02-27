"""FastAPI application entry-point for the Lighthouse watcher service.

This module wires up structured logging, includes the webhook router, and
defines application lifespan events.
"""

from __future__ import annotations

import os
from contextlib import asynccontextmanager
from typing import AsyncIterator

import structlog
from dotenv import load_dotenv
from fastapi import FastAPI

from .routes.webhooks import router as webhook_router


def _configure_structlog() -> None:
    """Set up structlog with a JSON renderer for production and a
    console renderer for local development.
    """
    is_dev = os.environ.get("ENVIRONMENT", "production").lower() in ("dev", "development", "local")

    processors: list[structlog.types.Processor] = [
        structlog.contextvars.merge_contextvars,
        structlog.stdlib.add_log_level,
        structlog.stdlib.add_logger_name,
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.processors.StackInfoRenderer(),
        structlog.processors.UnicodeDecoder(),
    ]

    if is_dev:
        processors.append(structlog.dev.ConsoleRenderer())
    else:
        processors.append(structlog.processors.JSONRenderer())

    structlog.configure(
        processors=processors,
        wrapper_class=structlog.stdlib.BoundLogger,
        context_class=dict,
        logger_factory=structlog.PrintLoggerFactory(),
        cache_logger_on_first_use=True,
    )


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Application lifespan handler -- runs on startup and shutdown."""
    logger = structlog.get_logger("watcher.main")

    # Startup
    logger.info(
        "watcher_service_starting",
        environment=os.environ.get("ENVIRONMENT", "production"),
        aws_region=os.environ.get("AWS_REGION", "us-east-1"),
        sqs_queue=os.environ.get("SQS_QUEUE_URL", "(not set)"),
    )

    yield

    # Shutdown
    logger.info("watcher_service_stopping")


def create_app() -> FastAPI:
    """Application factory."""
    # Load .env file if present (local development).
    load_dotenv()

    _configure_structlog()

    application = FastAPI(
        title="Lighthouse Watcher Service",
        description="Receives webhooks from Jira and Bitbucket, normalises them, and dispatches to SQS.",
        version="1.0.0",
        lifespan=lifespan,
    )

    application.include_router(webhook_router)

    return application


app = create_app()
