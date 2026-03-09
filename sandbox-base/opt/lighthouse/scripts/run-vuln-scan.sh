#!/bin/bash
# run-vuln-scan.sh — Scan dependencies for known CVEs.
# Sources detect-tech.sh, runs VULN_CMD.
# Exits 0 if no critical/high vulnerabilities, 2 if found.

set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$SCRIPT_DIR/detect-tech.sh"

[ "$TECH_STACK" = "unknown" ] || [ -z "$VULN_CMD" ] && exit 0

output=$(eval "$VULN_CMD" 2>&1)
exit_code=$?

# Exit code 0 = no vulnerabilities found
[ $exit_code -eq 0 ] && exit 0

# Some tools always exit 0 even with low-severity findings.
# Parse output to confirm we have critical/high issues.
has_critical=$(echo "$output" | python3 - <<'PYEOF'
import sys, json, re

text = sys.stdin.read()

# pip-audit JSON: list of {name, version, vulns: [{id, fix_versions, aliases, description}]}
try:
    data = json.loads(text)
    if isinstance(data, list):
        for pkg in data:
            if pkg.get("vulns"):
                print("1")
                sys.exit(0)
except Exception:
    pass

# npm audit JSON: {vulnerabilities: {pkg: {severity: "high"}}}
try:
    data = json.loads(text)
    vulns = data.get("vulnerabilities", {})
    for pkg, info in vulns.items():
        if info.get("severity") in ("high", "critical"):
            print("1")
            sys.exit(0)
except Exception:
    pass

# cargo audit JSON: {vulnerabilities: {list: [...]}}
try:
    data = json.loads(text)
    if data.get("vulnerabilities", {}).get("list"):
        print("1")
        sys.exit(0)
except Exception:
    pass

# Text-based: look for severity keywords
if re.search(r'\b(critical|high)\b', text, re.IGNORECASE):
    print("1")
    sys.exit(0)

# govulncheck text output
if "Vulnerability" in text or "vulnerability" in text:
    print("1")
    sys.exit(0)

print("0")
PYEOF
2>/dev/null || echo "1")

[ "$has_critical" = "0" ] && exit 0

findings=$(echo "$output" | python3 - <<'PYEOF'
import sys, json, re

text = sys.stdin.read()
findings = []

# pip-audit JSON
try:
    data = json.loads(text)
    if isinstance(data, list):
        for pkg in data:
            for v in pkg.get("vulns", []):
                fix = v.get("fix_versions", [])
                findings.append({
                    "package": pkg.get("name", ""),
                    "installed_version": pkg.get("version", ""),
                    "vulnerability_id": v.get("id", ""),
                    "fix_versions": fix,
                    "description": v.get("description", "")[:200]
                })
    if findings:
        print(json.dumps(findings[:10]))
        sys.exit(0)
except Exception:
    pass

# npm audit JSON
try:
    data = json.loads(text)
    for pkg, info in data.get("vulnerabilities", {}).items():
        if info.get("severity") in ("high", "critical"):
            findings.append({
                "package": pkg,
                "severity": info.get("severity"),
                "via": [str(v) for v in info.get("via", [])[:3]],
                "fix_available": info.get("fixAvailable", False)
            })
    if findings:
        print(json.dumps(findings[:10]))
        sys.exit(0)
except Exception:
    pass

# cargo audit JSON
try:
    data = json.loads(text)
    for vuln in data.get("vulnerabilities", {}).get("list", []):
        findings.append({
            "package": vuln.get("package", {}).get("name", ""),
            "installed_version": vuln.get("package", {}).get("version", ""),
            "vulnerability_id": vuln.get("advisory", {}).get("id", ""),
            "description": vuln.get("advisory", {}).get("description", "")[:200]
        })
    if findings:
        print(json.dumps(findings[:10]))
        sys.exit(0)
except Exception:
    pass

# govulncheck / text fallback
for m in re.finditer(r'(GO-\d+-\d+|CVE-\d+-\d+|GHSA-[a-z0-9-]+)', text):
    findings.append({"vulnerability_id": m.group(1), "detail": "See raw_output"})

findings = list({f["vulnerability_id"]: f for f in findings if "vulnerability_id" in f}.values())
print(json.dumps(findings[:10] if findings else [{"detail": "Vulnerabilities found — see raw_output"}]))
PYEOF
2>/dev/null || echo '[{"detail":"Vulnerabilities found — see raw_output"}]')

cat >&2 <<EOF
{
  "gate": "vulnerability",
  "status": "failed",
  "tech": "$TECH_STACK",
  "summary": "Critical or High severity vulnerabilities found in dependencies — upgrade or replace before pushing.",
  "findings": $findings,
  "raw_output": $(echo "$output" | head -80 | python3 -c "import sys,json; print(json.dumps(sys.stdin.read()))" 2>/dev/null || echo '""')
}
EOF

exit 2
