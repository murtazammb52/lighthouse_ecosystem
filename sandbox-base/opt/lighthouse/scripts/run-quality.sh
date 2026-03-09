#!/bin/bash
# run-quality.sh — Run linter and emit structured findings on failure.
# Sources detect-tech.sh, runs LINT_CMD, exits 0 on success or prints JSON + exits 2.

set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$SCRIPT_DIR/detect-tech.sh"

[ "$TECH_STACK" = "unknown" ] || [ -z "$LINT_CMD" ] && exit 0

output=$(eval "$LINT_CMD" 2>&1)
exit_code=$?

[ $exit_code -eq 0 ] && exit 0

findings=$(echo "$output" | python3 - <<'PYEOF'
import sys, json, re

text = sys.stdin.read()
findings = []

# ruff: "path/file.py:42:10: E501 message"
for m in re.finditer(r'([^\s:]+\.py):(\d+):\d+:\s+(\w+\d+)\s+(.+)', text):
    findings.append({"file": m.group(1), "line": int(m.group(2)), "rule": m.group(3), "message": m.group(4).strip()})

# ESLint: "  42:10  error  message  rule-name"  (within a file block)
current_file = ""
for line in text.splitlines():
    file_match = re.match(r'^(/[^\s]+|[a-zA-Z]:[^\s]+|\./[^\s]+)\s*$', line.strip())
    if file_match:
        current_file = file_match.group(1)
    lint_match = re.match(r'\s+(\d+):(\d+)\s+(error|warning)\s+(.+?)\s{2,}(\S+)\s*$', line)
    if lint_match and current_file:
        findings.append({"file": current_file, "line": int(lint_match.group(1)), "severity": lint_match.group(3), "message": lint_match.group(4).strip()})

# Checkstyle: "[ERROR] path/File.java:42:10: message"
for m in re.finditer(r'\[(?:ERROR|WARN)\]\s+([^\s:]+\.java):(\d+):\d+:\s*(.+)', text):
    findings.append({"file": m.group(1), "line": int(m.group(2)), "message": m.group(3).strip()})

# golangci-lint: "path/file.go:42:10: message (rule)"
for m in re.finditer(r'([^\s:]+\.go):(\d+):\d+:\s+(.+)', text):
    findings.append({"file": m.group(1), "line": int(m.group(2)), "message": m.group(3).strip()})

# cargo clippy: " --> src/file.rs:42:10"
for m in re.finditer(r'-->\s+([^\s:]+\.rs):(\d+):\d+', text):
    findings.append({"file": m.group(1), "line": int(m.group(2)), "message": "clippy warning (see raw_output)"})

print(json.dumps(findings[:30]))
PYEOF
2>/dev/null || echo "[]")

summary=$(echo "$output" | tail -5 | tr '\n' ' ' | sed 's/"/\\"/g')

cat >&2 <<EOF
{
  "gate": "quality",
  "status": "failed",
  "tech": "$TECH_STACK",
  "summary": "Code quality check failed — fix all violations before committing.",
  "findings": $findings,
  "raw_output": $(echo "$output" | head -80 | python3 -c "import sys,json; print(json.dumps(sys.stdin.read()))" 2>/dev/null || echo '""')
}
EOF

exit 2
