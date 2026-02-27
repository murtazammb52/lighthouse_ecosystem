#!/bin/bash
set -euo pipefail

# =============================================================================
# Lighthouse Sandbox Entrypoint
# =============================================================================
# This script is the main entrypoint for the Lighthouse sandbox container.
# It decodes the event payload, clones the target repository, configures the
# workspace for Claude Code, builds the prompt, and invokes the Claude CLI.
# =============================================================================

# Step 1: Decode event payload from base64 env var
echo "[lighthouse] Decoding event payload..."
EVENT_JSON=$(echo "$LIGHTHOUSE_EVENT_PAYLOAD" | base64 -d)
REPO_URL=$(echo "$EVENT_JSON" | jq -r '.repository.url')
BRANCH=$(echo "$EVENT_JSON" | jq -r '.repository.branch')
REPO_OWNER=$(echo "$EVENT_JSON" | jq -r '.repository.owner')
REPO_NAME=$(echo "$EVENT_JSON" | jq -r '.repository.name')

echo "[lighthouse] Repository: ${REPO_OWNER}/${REPO_NAME}"
echo "[lighthouse] Branch: ${BRANCH}"
echo "[lighthouse] Correlation ID: ${LIGHTHOUSE_CORRELATION_ID}"

# Step 2: Clone the target repo
echo "[lighthouse] Cloning repository..."
git clone --branch "$BRANCH" "$REPO_URL" /workspace
cd /workspace

# Step 3: Pull repo-specific learnings from S3
echo "[lighthouse] Fetching repo learnings from S3..."
LEARNINGS_KEY="repo-learnings/${REPO_OWNER}/${REPO_NAME}/learnings.md"
aws s3 cp "s3://${LIGHTHOUSE_ARTIFACTS_BUCKET}/${LEARNINGS_KEY}" /tmp/repo-learnings.md 2>/dev/null || true

# Step 4: Set up workspace for Claude Code
echo "[lighthouse] Setting up workspace..."
mkdir -p .claude/agents

# Copy agent definitions
cp /opt/lighthouse/agents/*.md .claude/agents/

# Build CLAUDE.md: Lighthouse instructions + repo learnings + repo's own CLAUDE.md
# We assemble the final CLAUDE.md from multiple sources in order of priority:
#   1. Lighthouse system instructions (always present)
#   2. Repository-specific learnings from previous sessions (if available)
#   3. The repo's own CLAUDE.md (if present)
FINAL_CLAUDE_MD="/opt/lighthouse/CLAUDE.md"
if [ -f /tmp/repo-learnings.md ]; then
    FINAL_CLAUDE_MD="$FINAL_CLAUDE_MD /tmp/repo-learnings.md"
fi
if [ -f CLAUDE.md ]; then
    FINAL_CLAUDE_MD="$FINAL_CLAUDE_MD CLAUDE.md"
fi
cat $FINAL_CLAUDE_MD > CLAUDE.md.assembled
mv CLAUDE.md.assembled CLAUDE.md

# Copy MCP configuration and hooks
cp /opt/lighthouse/.mcp.json ./.mcp.json
mkdir -p .claude
cp /opt/lighthouse/settings.json .claude/settings.json

# Configure git credentials for push
git config user.name "Lighthouse"
git config user.email "lighthouse@company.com"
# Use GIT_TOKEN for HTTPS auth
git config credential.helper '!f() { echo "password=${GIT_TOKEN}"; }; f'

echo "[lighthouse] Workspace setup complete."

# Step 5: Build the prompt from event context
echo "[lighthouse] Building prompt..."
PROMPT=$(/opt/lighthouse/build-prompt.sh "$EVENT_JSON")

# Step 6: Invoke Claude Code CLI
echo "[lighthouse] Invoking Claude Code CLI..."
claude -p "$PROMPT" \
  --model "$LIGHTHOUSE_MODEL" \
  --max-turns "$LIGHTHOUSE_MAX_TURNS" \
  --max-budget-usd "$LIGHTHOUSE_MAX_BUDGET_USD" \
  --append-system-prompt "You are operating autonomously inside the Lighthouse SDLC system. Complete your task fully and report results via the lighthouse-state MCP tool." \
  --output-format json \
  --dangerously-skip-permissions \
  2>&1 | tee /tmp/claude-output.json

EXIT_CODE=${PIPESTATUS[0]}

# Step 7: Parse output and store usage metrics
if [ $EXIT_CODE -eq 0 ]; then
    echo "[lighthouse] Claude Code completed successfully."
    INPUT_TOKENS=$(jq -r '.usage.input_tokens // 0' /tmp/claude-output.json)
    OUTPUT_TOKENS=$(jq -r '.usage.output_tokens // 0' /tmp/claude-output.json)
    SESSION_ID=$(jq -r '.session_id // "unknown"' /tmp/claude-output.json)

    echo "[lighthouse] Usage: input_tokens=${INPUT_TOKENS}, output_tokens=${OUTPUT_TOKENS}, session=${SESSION_ID}"

    echo "{\"correlationId\":\"$LIGHTHOUSE_CORRELATION_ID\",\"model\":\"$LIGHTHOUSE_MODEL\",\"inputTokens\":$INPUT_TOKENS,\"outputTokens\":$OUTPUT_TOKENS,\"sessionId\":\"$SESSION_ID\"}" \
      | aws s3 cp - "s3://${LIGHTHOUSE_ARTIFACTS_BUCKET}/usage/${LIGHTHOUSE_CORRELATION_ID}.json"
fi

# Step 8: Push repo learnings back to S3 (if learnings file was updated)
if [ -f /tmp/repo-learnings-updated.md ]; then
    echo "[lighthouse] Uploading updated repo learnings to S3..."
    aws s3 cp /tmp/repo-learnings-updated.md "s3://${LIGHTHOUSE_ARTIFACTS_BUCKET}/${LEARNINGS_KEY}"
fi

# Step 9: Fallback failure reporting
if [ $EXIT_CODE -ne 0 ]; then
    echo "[lighthouse] Claude Code exited with code ${EXIT_CODE}. Reporting failure..."
    /opt/lighthouse/report-failure.sh "$EXIT_CODE" "$LIGHTHOUSE_CORRELATION_ID"
fi

echo "[lighthouse] Entrypoint complete. Exit code: ${EXIT_CODE}"
exit $EXIT_CODE
