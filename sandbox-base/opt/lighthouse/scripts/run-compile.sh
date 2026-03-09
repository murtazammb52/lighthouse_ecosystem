#!/bin/bash
# run-compile.sh — Compile the project and emit structured findings on failure.
# Sources detect-tech.sh, runs BUILD_CMD, exits 0 on success or prints JSON + exits 2.

set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$SCRIPT_DIR/detect-tech.sh"

[ "$TECH_STACK" = "unknown" ] || [ -z "$BUILD_CMD" ] && exit 0

output=$(eval "$BUILD_CMD" 2>&1)
exit_code=$?

[ $exit_code -eq 0 ] && exit 0

# Build structured findings from compiler output
findings=$(echo "$output" | python3 - <<'PYEOF'
import sys, json, re

text = sys.stdin.read()
findings = []

# Java: "path/File.java:[42,10] error: message"  or  "File.java:42: error: message"
for m in re.finditer(r'([^\s]+\.java):\[?(\d+)[,\d]*\]?\s*(?:error|warning):\s*(.+)', text):
    findings.append({"file": m.group(1), "line": int(m.group(2)), "message": m.group(3).strip()})

# Python: "  File 'foo.py', line 42"  then next line is the error
for m in re.finditer(r"File ['\"]([^'\"]+\.py)['\"], line (\d+)", text):
    findings.append({"file": m.group(1), "line": int(m.group(2)), "message": "SyntaxError (see raw_output)"})

# TypeScript/Node: "src/foo.ts(42,10): error TS2304: message"
for m in re.finditer(r'([^\s(]+\.tsx?)\((\d+),\d+\):\s*error\s+\w+:\s*(.+)', text):
    findings.append({"file": m.group(1), "line": int(m.group(2)), "message": m.group(3).strip()})

# Go: "./foo.go:42:10: message"
for m in re.finditer(r'\./([^\s:]+\.go):(\d+):\d+:\s*(.+)', text):
    findings.append({"file": m.group(1), "line": int(m.group(2)), "message": m.group(3).strip()})

# Rust: " --> src/foo.rs:42:10"
for m in re.finditer(r'-->\s+([^\s:]+\.rs):(\d+):\d+', text):
    findings.append({"file": m.group(1), "line": int(m.group(2)), "message": "see raw_output for details"})

print(json.dumps(findings[:20]))
PYEOF
2>/dev/null || echo "[]")

cat >&2 <<EOF
{
  "gate": "compile",
  "status": "failed",
  "tech": "$TECH_STACK",
  "summary": "Compilation failed — fix all errors before committing.",
  "findings": $findings,
  "raw_output": $(echo "$output" | head -60 | python3 -c "import sys,json; print(json.dumps(sys.stdin.read()))" 2>/dev/null || echo '""')
}
EOF

exit 2
