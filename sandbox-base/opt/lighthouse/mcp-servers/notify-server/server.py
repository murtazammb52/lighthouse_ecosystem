import json
import os

import httpx
from mcp.server.fastmcp import FastMCP

mcp = FastMCP("notify-server")

# ---------------------------------------------------------------------------
# Configuration from environment
# ---------------------------------------------------------------------------
SLACK_WEBHOOK_URL = os.environ.get("SLACK_WEBHOOK_URL", "")

HTTP_TIMEOUT = 15.0


# ---------------------------------------------------------------------------
# Tools
# ---------------------------------------------------------------------------


@mcp.tool()
def send_slack(message: str, channel: str = "") -> str:
    """Send a notification message to Slack via an incoming webhook.
    The message is formatted using Slack Block Kit for rich display.
    An optional channel override can be provided."""
    if not SLACK_WEBHOOK_URL:
        return json.dumps({"error": "SLACK_WEBHOOK_URL environment variable is not set"})
    try:
        # Build Slack Block Kit payload
        blocks = [
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": message,
                },
            },
        ]

        payload: dict = {"blocks": blocks}
        if channel:
            payload["channel"] = channel

        # Also include a plain-text fallback for notifications
        payload["text"] = message

        with httpx.Client(timeout=HTTP_TIMEOUT) as client:
            resp = client.post(
                SLACK_WEBHOOK_URL,
                json=payload,
                headers={"Content-Type": "application/json"},
            )
            resp.raise_for_status()

        return json.dumps({"success": True, "message": "Slack notification sent"})
    except httpx.HTTPStatusError as exc:
        body = exc.response.text
        return json.dumps({"error": f"Slack webhook failed ({exc.response.status_code}): {body}"})
    except Exception as exc:
        return json.dumps({"error": f"Unexpected error: {exc}"})


if __name__ == "__main__":
    mcp.run()
