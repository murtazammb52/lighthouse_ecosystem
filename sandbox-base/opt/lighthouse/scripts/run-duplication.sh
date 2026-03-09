#!/bin/bash
# run-duplication.sh — Detect duplicate code blocks.
# Sources detect-tech.sh, runs DUPLICATION_CMD.
# Exits 0 if no significant duplication found, 2 if threshold exceeded.

set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$SCRIPT_DIR/detect-tech.sh"

[ "$TECH_STACK" = "unknown" ] || [ -z "$DUPLICATION_CMD" ] && exit 0

output=$(eval "$DUPLICATION_CMD" 2>&1)
exit_code=$?

# Some tools (pylint R0801) always exit 0 even with findings.
# We inspect output to determine whether duplication is significant.

has_duplication=0

case "$TECH_STACK" in
    python)
        # pylint R0801 reports: "Similar lines in N files"
        if echo "$output" | grep -q "Similar lines in"; then
            has_duplication=1
        fi
        ;;
    node)
        # jscpd reports percentage; exit code 1 if threshold exceeded
        [ $exit_code -ne 0 ] && has_duplication=1
        if echo "$output" | grep -qE "Clones found|duplicat"; then
            has_duplication=1
        fi
        ;;
    java-maven|java-gradle)
        # PMD CPD: non-zero exit = duplicates found
        [ $exit_code -ne 0 ] && has_duplication=1
        ;;
    go)
        # dupl: non-zero exit = duplicates
        [ $exit_code -ne 0 ] && has_duplication=1
        ;;
    rust)
        # No standard tool — always pass
        exit 0
        ;;
esac

[ $has_duplication -eq 0 ] && exit 0

findings=$(echo "$output" | python3 - <<'PYEOF'
import sys, json, re

text = sys.stdin.read()
findings = []

# pylint R0801: lines like "== path/file.py:42"
blocks = re.split(r'Similar lines in \d+ files', text)
for block in blocks[1:]:
    files = re.findall(r'==\s+([^\n:]+):(\d+)', block)
    if files:
        first = files[0]
        findings.append({
            "type": "duplicate_block",
            "locations": [{"file": f[0], "line": int(f[1])} for f in files]
        })

# jscpd JSON output
try:
    data = json.loads(text)
    for clone in data.get("duplicates", [])[:10]:
        findings.append({
            "type": "duplicate_block",
            "locations": [
                {"file": clone.get("firstFile", {}).get("name", ""), "line": clone.get("firstFile", {}).get("start", 0)},
                {"file": clone.get("secondFile", {}).get("name", ""), "line": clone.get("secondFile", {}).get("start", 0)}
            ],
            "lines": clone.get("lines", 0)
        })
except Exception:
    pass

# Generic: if no structured findings, return summary
if not findings:
    findings.append({"type": "duplicate_code_detected", "detail": "See raw_output for locations"})

print(json.dumps(findings[:15]))
PYEOF
2>/dev/null || echo '[{"type":"duplicate_code_detected","detail":"See raw_output for details"}]')

cat >&2 <<EOF
{
  "gate": "duplication",
  "status": "failed",
  "tech": "$TECH_STACK",
  "summary": "Duplicate code detected — extract shared logic before committing.",
  "findings": $findings,
  "raw_output": $(echo "$output" | head -60 | python3 -c "import sys,json; print(json.dumps(sys.stdin.read()))" 2>/dev/null || echo '""')
}
EOF

exit 2
