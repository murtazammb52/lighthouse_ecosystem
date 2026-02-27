import json
import os
from datetime import datetime, timezone

import boto3
from botocore.exceptions import ClientError
from mcp.server.fastmcp import FastMCP

mcp = FastMCP("state-server")

# ---------------------------------------------------------------------------
# Configuration from environment
# ---------------------------------------------------------------------------
DYNAMODB_TABLE = os.environ.get("DYNAMODB_TABLE", "lighthouse-tasks")
CORRELATION_ID = os.environ.get("CORRELATION_ID", "")
AWS_REGION = os.environ.get("AWS_REGION", "us-east-1")
S3_BUCKET = os.environ.get("S3_BUCKET", "")

# ---------------------------------------------------------------------------
# AWS clients (lazy-initialised so import-time failures are avoided)
# ---------------------------------------------------------------------------
_dynamodb_table = None
_s3_client = None


def _get_dynamodb_table():
    global _dynamodb_table
    if _dynamodb_table is None:
        dynamodb = boto3.resource("dynamodb", region_name=AWS_REGION)
        _dynamodb_table = dynamodb.Table(DYNAMODB_TABLE)
    return _dynamodb_table


def _get_s3_client():
    global _s3_client
    if _s3_client is None:
        _s3_client = boto3.client("s3", region_name=AWS_REGION)
    return _s3_client


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# ---------------------------------------------------------------------------
# Tools
# ---------------------------------------------------------------------------


@mcp.tool()
def report_progress(message: str) -> str:
    """Report progress on the current task. Updates the DynamoDB task record
    with status 'in_progress' and the given progress message."""
    if not CORRELATION_ID:
        return json.dumps({"error": "CORRELATION_ID environment variable is not set"})
    try:
        table = _get_dynamodb_table()
        table.update_item(
            Key={"correlationId": CORRELATION_ID},
            UpdateExpression="SET #s = :status, progressMessage = :msg, updatedAt = :ts",
            ExpressionAttributeNames={"#s": "status"},
            ExpressionAttributeValues={
                ":status": "in_progress",
                ":msg": message,
                ":ts": _now_iso(),
            },
        )
        return json.dumps({"success": True, "correlationId": CORRELATION_ID, "status": "in_progress", "message": message})
    except ClientError as exc:
        return json.dumps({"error": f"DynamoDB update failed: {exc}"})
    except Exception as exc:
        return json.dumps({"error": f"Unexpected error: {exc}"})


@mcp.tool()
def report_success(summary: str, pr_url: str = "") -> str:
    """Report successful task completion. Updates the DynamoDB task record
    with status 'completed', a summary, and an optional PR URL."""
    if not CORRELATION_ID:
        return json.dumps({"error": "CORRELATION_ID environment variable is not set"})
    try:
        table = _get_dynamodb_table()
        update_expr = "SET #s = :status, completedAt = :ts, summary = :summary, updatedAt = :ts"
        attr_values: dict = {
            ":status": "completed",
            ":ts": _now_iso(),
            ":summary": summary,
        }
        if pr_url:
            update_expr += ", prUrl = :prUrl"
            attr_values[":prUrl"] = pr_url

        table.update_item(
            Key={"correlationId": CORRELATION_ID},
            UpdateExpression=update_expr,
            ExpressionAttributeNames={"#s": "status"},
            ExpressionAttributeValues=attr_values,
        )
        return json.dumps({"success": True, "correlationId": CORRELATION_ID, "status": "completed", "summary": summary, "prUrl": pr_url})
    except ClientError as exc:
        return json.dumps({"error": f"DynamoDB update failed: {exc}"})
    except Exception as exc:
        return json.dumps({"error": f"Unexpected error: {exc}"})


@mcp.tool()
def report_failure(reason: str) -> str:
    """Report task failure. Updates the DynamoDB task record with status
    'failed' and records the failure reason."""
    if not CORRELATION_ID:
        return json.dumps({"error": "CORRELATION_ID environment variable is not set"})
    try:
        table = _get_dynamodb_table()
        table.update_item(
            Key={"correlationId": CORRELATION_ID},
            UpdateExpression="SET #s = :status, failedAt = :ts, failureReason = :reason, updatedAt = :ts",
            ExpressionAttributeNames={"#s": "status"},
            ExpressionAttributeValues={
                ":status": "failed",
                ":ts": _now_iso(),
                ":reason": reason,
            },
        )
        return json.dumps({"success": True, "correlationId": CORRELATION_ID, "status": "failed", "reason": reason})
    except ClientError as exc:
        return json.dumps({"error": f"DynamoDB update failed: {exc}"})
    except Exception as exc:
        return json.dumps({"error": f"Unexpected error: {exc}"})


@mcp.tool()
def save_learnings(learnings: str) -> str:
    """Save repository learnings to S3 and a local temp file. Reads the
    repository owner and name from the DynamoDB task record, then writes
    the learnings markdown to s3://<bucket>/repo-learnings/<owner>/<repo>/learnings.md
    and to /tmp/repo-learnings-updated.md for the entrypoint script."""
    if not CORRELATION_ID:
        return json.dumps({"error": "CORRELATION_ID environment variable is not set"})
    if not S3_BUCKET:
        return json.dumps({"error": "S3_BUCKET environment variable is not set"})
    try:
        # Fetch task record to get repository info
        table = _get_dynamodb_table()
        response = table.get_item(Key={"correlationId": CORRELATION_ID})
        item = response.get("Item")
        if not item:
            return json.dumps({"error": f"Task record not found for correlationId: {CORRELATION_ID}"})

        owner = item.get("repoOwner", item.get("owner", "unknown"))
        repo = item.get("repoName", item.get("repo", "unknown"))

        s3_key = f"repo-learnings/{owner}/{repo}/learnings.md"
        s3 = _get_s3_client()
        s3.put_object(
            Bucket=S3_BUCKET,
            Key=s3_key,
            Body=learnings.encode("utf-8"),
            ContentType="text/markdown",
        )

        # Write local copy for the entrypoint script
        local_path = "/tmp/repo-learnings-updated.md"
        with open(local_path, "w", encoding="utf-8") as fh:
            fh.write(learnings)

        return json.dumps({
            "success": True,
            "s3Bucket": S3_BUCKET,
            "s3Key": s3_key,
            "localPath": local_path,
            "owner": owner,
            "repo": repo,
        })
    except ClientError as exc:
        return json.dumps({"error": f"AWS error: {exc}"})
    except Exception as exc:
        return json.dumps({"error": f"Unexpected error: {exc}"})


if __name__ == "__main__":
    mcp.run()
