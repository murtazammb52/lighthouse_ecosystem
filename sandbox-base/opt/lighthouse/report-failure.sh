#!/bin/bash
set -euo pipefail

# =============================================================================
# Lighthouse Failure Reporter
# =============================================================================
# Reports task failure to DynamoDB and sends a Slack alert.
#
# Arguments:
#   $1 - EXIT_CODE: The exit code from the Claude Code CLI
#   $2 - CORRELATION_ID: The unique correlation ID for this task
#
# Environment Variables Required:
#   AWS_REGION           - AWS region for DynamoDB
#   SLACK_WEBHOOK_URL    - Slack webhook URL for alerts (optional)
#   LIGHTHOUSE_MODEL     - The model that was used (for diagnostics)
# =============================================================================

EXIT_CODE="${1:?EXIT_CODE is required as first argument}"
CORRELATION_ID="${2:?CORRELATION_ID is required as second argument}"

# Current timestamp in ISO 8601 format
FAILED_AT=$(date -u +"%Y-%m-%dT%H:%M:%SZ")

# Determine failure reason based on exit code
case "$EXIT_CODE" in
  1)   FAILURE_REASON="Claude Code exited with general error (exit code 1)" ;;
  2)   FAILURE_REASON="Claude Code exited with misuse of shell command (exit code 2)" ;;
  124) FAILURE_REASON="Claude Code timed out (exit code 124)" ;;
  125) FAILURE_REASON="Claude Code container failed to run (exit code 125)" ;;
  126) FAILURE_REASON="Claude Code command not executable (exit code 126)" ;;
  127) FAILURE_REASON="Claude Code command not found (exit code 127)" ;;
  137) FAILURE_REASON="Claude Code was killed (OOM or SIGKILL, exit code 137)" ;;
  143) FAILURE_REASON="Claude Code was terminated (SIGTERM, exit code 143)" ;;
  *)   FAILURE_REASON="Claude Code exited with unexpected code ${EXIT_CODE}" ;;
esac

# Capture any output from Claude for diagnostics
CLAUDE_OUTPUT=""
if [ -f /tmp/claude-output.json ]; then
  CLAUDE_OUTPUT=$(tail -c 1000 /tmp/claude-output.json 2>/dev/null || echo "Could not read output")
fi

echo "[lighthouse] Reporting failure: ${FAILURE_REASON}"

# Write failure directly to DynamoDB lighthouse-tasks table
aws dynamodb update-item \
  --table-name "lighthouse-tasks" \
  --key "{\"correlationId\": {\"S\": \"${CORRELATION_ID}\"}}" \
  --update-expression "SET #s = :status, #fa = :failedAt, #fr = :failureReason, #ec = :exitCode" \
  --expression-attribute-names '{
    "#s": "status",
    "#fa": "failedAt",
    "#fr": "failureReason",
    "#ec": "exitCode"
  }' \
  --expression-attribute-values "{
    \":status\": {\"S\": \"failed\"},
    \":failedAt\": {\"S\": \"${FAILED_AT}\"},
    \":failureReason\": {\"S\": \"${FAILURE_REASON}\"},
    \":exitCode\": {\"N\": \"${EXIT_CODE}\"}
  }" \
  --region "${AWS_REGION:-us-east-1}" \
  2>&1 || echo "[lighthouse] WARNING: Failed to update DynamoDB. The orchestrator will detect the timeout."

# Send Slack alert if webhook URL is configured
if [ -n "${SLACK_WEBHOOK_URL:-}" ]; then
  # Escape special characters in the failure reason for JSON
  ESCAPED_REASON=$(echo "$FAILURE_REASON" | sed 's/"/\\"/g' | sed 's/\n/\\n/g')
  ESCAPED_OUTPUT=$(echo "$CLAUDE_OUTPUT" | sed 's/"/\\"/g' | sed 's/\n/\\n/g' | head -c 500)

  SLACK_PAYLOAD=$(cat <<EOF
{
  "blocks": [
    {
      "type": "header",
      "text": {
        "type": "plain_text",
        "text": "Lighthouse Task Failed",
        "emoji": true
      }
    },
    {
      "type": "section",
      "fields": [
        {
          "type": "mrkdwn",
          "text": "*Correlation ID:*\n\`${CORRELATION_ID}\`"
        },
        {
          "type": "mrkdwn",
          "text": "*Exit Code:*\n\`${EXIT_CODE}\`"
        }
      ]
    },
    {
      "type": "section",
      "text": {
        "type": "mrkdwn",
        "text": "*Failure Reason:*\n${ESCAPED_REASON}"
      }
    },
    {
      "type": "section",
      "text": {
        "type": "mrkdwn",
        "text": "*Model:*\n${LIGHTHOUSE_MODEL:-unknown}"
      }
    },
    {
      "type": "section",
      "text": {
        "type": "mrkdwn",
        "text": "*Failed At:*\n${FAILED_AT}"
      }
    },
    {
      "type": "context",
      "elements": [
        {
          "type": "mrkdwn",
          "text": "Reported by Lighthouse sandbox fallback handler"
        }
      ]
    }
  ]
}
EOF
  )

  curl -s -X POST \
    -H "Content-Type: application/json" \
    -d "$SLACK_PAYLOAD" \
    "$SLACK_WEBHOOK_URL" \
    2>&1 || echo "[lighthouse] WARNING: Failed to send Slack alert."

  echo "[lighthouse] Slack alert sent."
else
  echo "[lighthouse] SLACK_WEBHOOK_URL not set. Skipping Slack alert."
fi

echo "[lighthouse] Failure report complete."
