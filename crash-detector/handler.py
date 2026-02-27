"""
Lighthouse Crash Detector — AWS Lambda Handler

Tiny safety net Lambda triggered by EventBridge when an ECS task stops.
Checks if the sandbox task reported a final state. If not, marks it as
"crashed" in DynamoDB and sends a Slack alert.

This is Layer 4 of the four-layer result reporting system.
"""

import json
import os
import urllib.request
from datetime import datetime, timezone

import boto3

dynamodb = boto3.resource("dynamodb")
TABLE_NAME = os.environ.get("DYNAMODB_TABLE", "lighthouse-tasks")
SLACK_WEBHOOK_URL = os.environ.get("SLACK_WEBHOOK_URL", "")

table = dynamodb.Table(TABLE_NAME)


def handler(event: dict, context) -> None:
    detail = event.get("detail", {})

    # Extract correlationId from ECS task environment overrides
    overrides = detail.get("overrides", {})
    container_overrides = overrides.get("containerOverrides", [])
    env_vars = container_overrides[0].get("environment", []) if container_overrides else []

    correlation_id = None
    for env in env_vars:
        if env.get("name") == "LIGHTHOUSE_CORRELATION_ID":
            correlation_id = env.get("value")
            break

    if not correlation_id:
        print("No correlationId found in task overrides, skipping")
        return

    # Check DynamoDB: is status still "dispatched" or "in_progress"?
    response = table.get_item(
        Key={"correlationId": correlation_id},
        ProjectionExpression="#s",
        ExpressionAttributeNames={"#s": "status"},
    )

    current_status = response.get("Item", {}).get("status")

    if current_status in ("dispatched", "in_progress"):
        # No final state recorded — task crashed
        stopped_reason = detail.get("stoppedReason", "Unknown reason")
        task_arn = detail.get("taskArn", "unknown")
        now = datetime.now(timezone.utc).isoformat()

        table.update_item(
            Key={"correlationId": correlation_id},
            UpdateExpression="SET #s = :status, crashedAt = :now, stoppedReason = :reason, ecsTaskArn = :arn",
            ExpressionAttributeNames={"#s": "status"},
            ExpressionAttributeValues={
                ":status": "crashed",
                ":now": now,
                ":reason": stopped_reason,
                ":arn": task_arn,
            },
        )

        # Send Slack alert
        if SLACK_WEBHOOK_URL:
            _send_slack_alert(correlation_id, stopped_reason, task_arn)

        print(f"Marked task {correlation_id} as crashed: {stopped_reason}")
    else:
        print(f"Task {correlation_id} already has final status: {current_status}")


def _send_slack_alert(correlation_id: str, reason: str, task_arn: str) -> None:
    payload = json.dumps({
        "text": (
            f":rotating_light: *Lighthouse Sandbox Crashed*\n"
            f"*Correlation ID:* `{correlation_id}`\n"
            f"*Reason:* {reason}\n"
            f"*Task ARN:* `{task_arn}`"
        ),
    }).encode("utf-8")

    req = urllib.request.Request(
        SLACK_WEBHOOK_URL,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        urllib.request.urlopen(req, timeout=10)
    except Exception as e:
        print(f"Failed to send Slack alert: {e}")
