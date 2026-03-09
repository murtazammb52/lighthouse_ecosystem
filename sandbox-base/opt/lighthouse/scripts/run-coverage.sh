#!/bin/bash
# run-coverage.sh — Run tests with coverage and compare against baseline.
#
# Baseline stored at:
#   Local:   $WORKSPACE/.lighthouse/baseline.json
#   Sandbox: read from S3 via entrypoint.sh (written to same local path on boot)
#
# On first run (no baseline): records current coverage as baseline and passes.
# On subsequent runs: fails if overall coverage drops more than COVERAGE_DROP_THRESHOLD.

set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$SCRIPT_DIR/detect-tech.sh"

[ "$TECH_STACK" = "unknown" ] || [ -z "$COVERAGE_CMD" ] && exit 0

BASELINE_FILE="${WORKSPACE}/.lighthouse/baseline.json"
COVERAGE_DROP_THRESHOLD="${COVERAGE_DROP_THRESHOLD:-2}"   # percent drop allowed

# ── Run coverage ───────────────────────────────────────────────────────────────

output=$(eval "$COVERAGE_CMD" 2>&1)
exit_code=$?

if [ $exit_code -ne 0 ]; then
    cat >&2 <<EOF
{
  "gate": "coverage",
  "status": "failed",
  "tech": "$TECH_STACK",
  "summary": "Test suite failed — all tests must pass before coverage is checked.",
  "findings": [{"type": "test_failure", "message": "Fix failing tests first"}],
  "raw_output": $(echo "$output" | head -80 | python3 -c "import sys,json; print(json.dumps(sys.stdin.read()))" 2>/dev/null || echo '""')
}
EOF
    exit 2
fi

# ── Extract coverage percentage ────────────────────────────────────────────────

current_coverage=$(echo "$output" | python3 - <<'PYEOF'
import sys, json, re

text = sys.stdin.read()

# pytest-cov: "TOTAL  ... 87%"
m = re.search(r'TOTAL\s+\d+\s+\d+\s+(\d+)%', text)
if m:
    print(m.group(1))
    sys.exit(0)

# coverage.json from pytest --cov-report=json
try:
    with open('/tmp/coverage.json') as f:
        data = json.load(f)
    pct = data.get('totals', {}).get('percent_covered', 0)
    print(int(pct))
    sys.exit(0)
except Exception:
    pass

# jacoco: "Total ... 87%"
m = re.search(r'Total\s+\d+\s+(\d+)%', text)
if m:
    print(m.group(1))
    sys.exit(0)

# go tool cover: "total: (statements) 87.3%"
m = re.search(r'total:.*?(\d+\.?\d*)%', text)
if m:
    print(int(float(m.group(1))))
    sys.exit(0)

# jest/nyc: "All files | ... | 87.5 |"
m = re.search(r'All files\s*\|\s*[\d.]+\s*\|\s*[\d.]+\s*\|\s*[\d.]+\s*\|\s*([\d.]+)', text)
if m:
    print(int(float(m.group(1))))
    sys.exit(0)

# cargo tarpaulin: "87.34% coverage"
m = re.search(r'([\d.]+)%\s+coverage', text)
if m:
    print(int(float(m.group(1))))
    sys.exit(0)

print(-1)
PYEOF
2>/dev/null || echo "-1")

if [ "$current_coverage" = "-1" ]; then
    # Could not parse coverage — skip check rather than false-block
    exit 0
fi

# ── Compare against baseline ───────────────────────────────────────────────────

if [ ! -f "$BASELINE_FILE" ]; then
    # First run — write baseline and pass
    mkdir -p "$(dirname "$BASELINE_FILE")"
    python3 -c "import json; f=open('$BASELINE_FILE','w'); json.dump({'coverage': $current_coverage, 'tech': '$TECH_STACK'}, f)"
    echo "Coverage baseline set at ${current_coverage}% for $TECH_STACK" >&2
    exit 0
fi

baseline_coverage=$(python3 -c "import json; d=json.load(open('$BASELINE_FILE')); print(d.get('coverage', 0))" 2>/dev/null || echo "0")
min_allowed=$(python3 -c "print($baseline_coverage - $COVERAGE_DROP_THRESHOLD)")

if python3 -c "import sys; sys.exit(0 if $current_coverage >= $min_allowed else 1)"; then
    # Coverage is acceptable — update baseline if improved
    if python3 -c "import sys; sys.exit(0 if $current_coverage > $baseline_coverage else 1)" 2>/dev/null; then
        python3 -c "import json; f=open('$BASELINE_FILE','w'); json.dump({'coverage': $current_coverage, 'tech': '$TECH_STACK'}, f)"
    fi
    exit 0
fi

# Coverage dropped below threshold
cat >&2 <<EOF
{
  "gate": "coverage",
  "status": "failed",
  "tech": "$TECH_STACK",
  "summary": "Test coverage dropped from ${baseline_coverage}% to ${current_coverage}% (max allowed drop: ${COVERAGE_DROP_THRESHOLD}%). Add tests for the new code.",
  "findings": [
    {
      "type": "coverage_drop",
      "baseline": $baseline_coverage,
      "current": $current_coverage,
      "drop": $(python3 -c "print($baseline_coverage - $current_coverage)"),
      "threshold": $COVERAGE_DROP_THRESHOLD
    }
  ],
  "raw_output": $(echo "$output" | tail -20 | python3 -c "import sys,json; print(json.dumps(sys.stdin.read()))" 2>/dev/null || echo '""')
}
EOF

exit 2
