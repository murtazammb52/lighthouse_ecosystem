#!/bin/bash
# Stop hook: Checks if Claude Code reported a final status via lighthouse-state MCP.
# If not, reports failure as a fallback safety net.
# This is Layer 2 of the four-layer result reporting system.
set -uo pipefail

AUDIT_LOG="/tmp/audit.log"
CORRELATION_ID="${LIGHTHOUSE_CORRELATION_ID:-}"

if [ -z "$CORRELATION_ID" ]; then
    echo "WARNING: LIGHTHOUSE_CORRELATION_ID not set, cannot verify result." >&2
    exit 0
fi

# Check the audit log for calls to lighthouse-state with final status tools
RESULT_REPORTED=false

if [ -f "$AUDIT_LOG" ]; then
    # Look for report_success or report_failure tool calls
    if grep -q '"tool":"mcp__lighthouse-state__report_success"' "$AUDIT_LOG" 2>/dev/null; then
        RESULT_REPORTED=true
    elif grep -q '"tool":"mcp__lighthouse-state__report_failure"' "$AUDIT_LOG" 2>/dev/null; then
        RESULT_REPORTED=true
    fi
    # Also check for alternative naming patterns
    if [ "$RESULT_REPORTED" = false ]; then
        if grep -q 'report_success' "$AUDIT_LOG" 2>/dev/null && grep -q 'lighthouse-state' "$AUDIT_LOG" 2>/dev/null; then
            RESULT_REPORTED=true
        elif grep -q 'report_failure' "$AUDIT_LOG" 2>/dev/null && grep -q 'lighthouse-state' "$AUDIT_LOG" 2>/dev/null; then
            RESULT_REPORTED=true
        fi
    fi
fi

if [ "$RESULT_REPORTED" = true ]; then
    echo "Result was reported via lighthouse-state MCP. All good."
    exit 0
fi

echo "WARNING: Claude Code stopped without reporting a final result." >&2
echo "Invoking fallback failure reporter..." >&2

# Invoke the fallback failure reporter
/opt/lighthouse/report-failure.sh "stop_hook_no_result" "$CORRELATION_ID"

exit 0
