#!/bin/bash
# Audit log hook for Claude Code PostToolUse.
# Reads tool info from stdin and appends a structured log entry to /tmp/audit.log.
# This hook is async (non-blocking) — it runs in the background.
set -uo pipefail

AUDIT_LOG="/tmp/audit.log"

# Read JSON from stdin
INPUT=$(cat)

# Extract fields
TOOL_NAME=$(echo "$INPUT" | jq -r '.tool_name // "unknown"' 2>/dev/null)
TOOL_INPUT=$(echo "$INPUT" | jq -c '.tool_input // {}' 2>/dev/null)
TOOL_OUTPUT_PREVIEW=$(echo "$INPUT" | jq -r '.tool_output // ""' 2>/dev/null | head -c 500)
TIMESTAMP=$(date -u +"%Y-%m-%dT%H:%M:%S.%3NZ")

# Build structured log entry
LOG_ENTRY=$(jq -n \
    --arg ts "$TIMESTAMP" \
    --arg tool "$TOOL_NAME" \
    --argjson input "$TOOL_INPUT" \
    --arg output "$TOOL_OUTPUT_PREVIEW" \
    '{timestamp: $ts, tool: $tool, input: $input, output_preview: $output}' 2>/dev/null)

# Fallback if jq fails
if [ -z "$LOG_ENTRY" ]; then
    LOG_ENTRY="{\"timestamp\":\"$TIMESTAMP\",\"tool\":\"$TOOL_NAME\",\"raw\":true}"
fi

# Append to audit log
echo "$LOG_ENTRY" >> "$AUDIT_LOG"
