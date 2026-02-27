import json
import os

import boto3
from botocore.exceptions import ClientError
from mcp.server.fastmcp import FastMCP

mcp = FastMCP("artifact-server")

# ---------------------------------------------------------------------------
# Configuration from environment
# ---------------------------------------------------------------------------
S3_BUCKET = os.environ.get("S3_BUCKET", "")
AWS_REGION = os.environ.get("AWS_REGION", "us-east-1")
CORRELATION_ID = os.environ.get("CORRELATION_ID", "")

# ---------------------------------------------------------------------------
# AWS client (lazy-initialised)
# ---------------------------------------------------------------------------
_s3_client = None


def _get_s3_client():
    global _s3_client
    if _s3_client is None:
        _s3_client = boto3.client("s3", region_name=AWS_REGION)
    return _s3_client


def _upload_to_s3(content: str, s3_key: str) -> str:
    """Upload text content to S3 and return a JSON result string."""
    if not S3_BUCKET:
        return json.dumps({"error": "S3_BUCKET environment variable is not set"})
    if not CORRELATION_ID:
        return json.dumps({"error": "CORRELATION_ID environment variable is not set"})
    try:
        s3 = _get_s3_client()
        s3.put_object(
            Bucket=S3_BUCKET,
            Key=s3_key,
            Body=content.encode("utf-8"),
            ContentType="text/plain",
        )
        return json.dumps({
            "success": True,
            "bucket": S3_BUCKET,
            "key": s3_key,
            "size": len(content),
        })
    except ClientError as exc:
        return json.dumps({"error": f"S3 upload failed: {exc}"})
    except Exception as exc:
        return json.dumps({"error": f"Unexpected error: {exc}"})


# ---------------------------------------------------------------------------
# Tools
# ---------------------------------------------------------------------------


@mcp.tool()
def upload_log(content: str, name: str) -> str:
    """Upload a log file to S3 under {CORRELATION_ID}/logs/{name}."""
    s3_key = f"{CORRELATION_ID}/logs/{name}"
    return _upload_to_s3(content, s3_key)


@mcp.tool()
def upload_report(content: str, name: str) -> str:
    """Upload a report file to S3 under {CORRELATION_ID}/reports/{name}."""
    s3_key = f"{CORRELATION_ID}/reports/{name}"
    return _upload_to_s3(content, s3_key)


if __name__ == "__main__":
    mcp.run()
