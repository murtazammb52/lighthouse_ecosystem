"""Launch ECS Fargate tasks for Lighthouse sandbox execution.

Each task receives its full event payload plus configuration via container
environment variables and secrets injected from AWS Secrets Manager.
"""

from __future__ import annotations

import base64
import json
import os
from typing import Any

import boto3
import structlog

logger = structlog.get_logger(__name__)


class EcsTaskLauncher:
    """Thin wrapper around the ECS ``RunTask`` API.

    All infrastructure identifiers (cluster, subnets, security groups, secret
    ARNs) are read from environment variables so the same image can be
    deployed to any account/region without code changes.
    """

    def __init__(self, ecs_client: Any | None = None) -> None:
        self._ecs = ecs_client or boto3.client("ecs")

        # Infrastructure
        self._cluster = os.environ["ECS_CLUSTER"]
        self._subnets = os.environ["ECS_SUBNETS"].split(",")
        self._security_groups = os.environ["ECS_SECURITY_GROUPS"].split(",")
        self._artifacts_bucket = os.environ.get("ARTIFACTS_BUCKET", "")

        # Secrets Manager ARNs
        self._anthropic_key_arn = os.environ.get("ANTHROPIC_API_KEY_ARN", "")
        self._jira_token_arn = os.environ.get("JIRA_API_TOKEN_ARN", "")
        self._git_token_arn = os.environ.get("GIT_TOKEN_ARN", "")
        self._slack_webhook_arn = os.environ.get("SLACK_WEBHOOK_URL_ARN", "")

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def launch(
        self,
        *,
        task_definition: str,
        container_image: str,
        correlation_id: str,
        task_type: str,
        model: str,
        max_turns: int,
        max_budget_usd: float,
        event_payload: dict[str, Any],
        git_provider: str,
        repo: str,
        tech_stack: str,
    ) -> str:
        """Start an ECS Fargate task and return its task ARN.

        Raises on any AWS error so the caller can decide whether to retry or
        let SQS re-deliver the message.
        """
        log = logger.bind(
            correlation_id=correlation_id,
            task_type=task_type,
            task_definition=task_definition,
        )

        encoded_payload = base64.b64encode(
            json.dumps(event_payload).encode()
        ).decode()

        environment = [
            {"name": "LIGHTHOUSE_EVENT_PAYLOAD", "value": encoded_payload},
            {"name": "LIGHTHOUSE_CORRELATION_ID", "value": correlation_id},
            {"name": "LIGHTHOUSE_TASK_TYPE", "value": task_type},
            {"name": "LIGHTHOUSE_MODEL", "value": model},
            {"name": "LIGHTHOUSE_MAX_TURNS", "value": str(max_turns)},
            {"name": "LIGHTHOUSE_MAX_BUDGET_USD", "value": str(max_budget_usd)},
            {"name": "LIGHTHOUSE_ARTIFACTS_BUCKET", "value": self._artifacts_bucket},
            {"name": "GIT_PROVIDER", "value": git_provider},
        ]

        secrets = self._build_secrets()

        container_name = self._derive_container_name(task_definition)

        overrides: dict[str, Any] = {
            "containerOverrides": [
                {
                    "name": container_name,
                    "environment": environment,
                    "secrets": secrets,
                },
            ],
        }

        tags = [
            {"key": "correlationId", "value": correlation_id},
            {"key": "taskType", "value": task_type},
            {"key": "repo", "value": repo},
            {"key": "techStack", "value": tech_stack},
        ]

        log.info("launching_ecs_task")

        response = self._ecs.run_task(
            cluster=self._cluster,
            taskDefinition=task_definition,
            launchType="FARGATE",
            networkConfiguration={
                "awsvpcConfiguration": {
                    "subnets": self._subnets,
                    "securityGroups": self._security_groups,
                    "assignPublicIp": "DISABLED",
                },
            },
            overrides=overrides,
            tags=tags,
            count=1,
        )

        failures = response.get("failures", [])
        if failures:
            reason = failures[0].get("reason", "unknown")
            log.error("ecs_run_task_failure", reason=reason, failures=failures)
            raise RuntimeError(f"ECS RunTask failed: {reason}")

        tasks = response.get("tasks", [])
        if not tasks:
            log.error("ecs_run_task_no_tasks")
            raise RuntimeError("ECS RunTask returned no tasks")

        task_arn: str = tasks[0]["taskArn"]
        log.info("ecs_task_launched", task_arn=task_arn)
        return task_arn

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _build_secrets(self) -> list[dict[str, str]]:
        """Build the secrets list from configured ARNs.

        Only includes entries whose ARN is set, so the launcher tolerates
        partial secret configuration during development.
        """
        mapping = {
            "ANTHROPIC_API_KEY": self._anthropic_key_arn,
            "JIRA_API_TOKEN": self._jira_token_arn,
            "GIT_TOKEN": self._git_token_arn,
            "SLACK_WEBHOOK_URL": self._slack_webhook_arn,
        }
        return [
            {"name": name, "valueFrom": arn}
            for name, arn in mapping.items()
            if arn
        ]

    @staticmethod
    def _derive_container_name(task_definition: str) -> str:
        """Derive the container name from the task definition family.

        By convention the container name matches the task-definition family
        name.  If the task definition includes a revision suffix
        (``family:revision``) it is stripped.
        """
        return task_definition.split(":")[0]
