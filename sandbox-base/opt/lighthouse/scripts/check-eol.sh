#!/bin/bash
# check-eol.sh — Check dependencies against the endoflife.date API.
#
# Parses the primary dependency file for the detected tech stack,
# extracts key runtime/framework versions, and queries endoflife.date
# to determine if any are past their End-of-Life date.
#
# Exits 0 if all dependencies are within support lifecycle.
# Exits 2 if any EOL dependency is found.

set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$SCRIPT_DIR/detect-tech.sh"

[ "$TECH_STACK" = "unknown" ] || [ -z "$DEP_FILE" ] && exit 0
[ ! -f "$DEP_FILE" ] && exit 0

# Check if we can reach endoflife.date (skip gracefully offline)
if ! curl -sf --max-time 5 "https://endoflife.date/api/all.json" > /tmp/eol_all.json 2>/dev/null; then
    echo '{"gate":"eol","status":"skipped","reason":"endoflife.date API unreachable"}' >&2
    exit 0
fi

# ── Extract product+version pairs from dependency file ─────────────────────────

eol_findings=$(python3 - "$DEP_FILE" "$TECH_STACK" <<'PYEOF'
import sys, json, re, urllib.request, urllib.error
from datetime import date

dep_file = sys.argv[1]
tech = sys.argv[2]
today = date.today().isoformat()

def check_eol(product, version_str):
    """Query endoflife.date for a specific product+cycle. Returns finding dict or None."""
    # Extract major.minor from version string
    m = re.match(r'(\d+)(?:\.(\d+))?', version_str)
    if not m:
        return None
    cycle = m.group(1) + ("." + m.group(2) if m.group(2) else "")
    url = f"https://endoflife.date/api/{product}/{cycle}.json"
    try:
        with urllib.request.urlopen(url, timeout=5) as r:
            data = json.load(r)
            eol_date = data.get("eol")
            if eol_date and isinstance(eol_date, str) and eol_date < today:
                return {
                    "product": product,
                    "version": version_str,
                    "cycle": cycle,
                    "eol_date": eol_date,
                    "message": f"{product} {cycle} reached EOL on {eol_date}. Upgrade required."
                }
            elif eol_date is True:
                return {
                    "product": product,
                    "version": version_str,
                    "cycle": cycle,
                    "eol_date": "unknown",
                    "message": f"{product} {cycle} is EOL. Upgrade required."
                }
    except Exception:
        pass
    return None

findings = []

try:
    content = open(dep_file).read()
except Exception:
    sys.exit(0)

if tech == "python":
    # pyproject.toml: python_requires = ">=3.8"
    m = re.search(r'python_requires\s*=\s*["\']>=?([\d.]+)', content)
    if m:
        f = check_eol("python", m.group(1))
        if f: findings.append(f)

    # Common frameworks
    for pkg, product in [("django", "django"), ("flask", "flask"), ("fastapi", "fastapi"), ("numpy", "numpy")]:
        m = re.search(rf'{pkg}[><=!~]+\s*([\d.]+)', content, re.IGNORECASE)
        if m:
            f = check_eol(product, m.group(1))
            if f: findings.append(f)

elif tech in ("java-maven", "java-gradle"):
    # Java version
    for pattern in [r'<java\.version>([\d.]+)', r'sourceCompatibility\s*=\s*["\']?([\d.]+)', r'javaVersion\s*=\s*["\']?([\d.]+)']:
        m = re.search(pattern, content)
        if m:
            f = check_eol("java", m.group(1))
            if f: findings.append(f)
            break

    # Spring Boot
    m = re.search(r'spring-boot.*?([\d]+\.[\d]+\.[\d]+)', content)
    if m:
        f = check_eol("spring-boot", m.group(1))
        if f: findings.append(f)

elif tech == "node":
    # Node engine requirement
    m = re.search(r'"node"\s*:\s*"[>=~^]*([\d.]+)', content)
    if m:
        f = check_eol("nodejs", m.group(1))
        if f: findings.append(f)

    # Key frameworks
    try:
        pkg = json.loads(content)
        deps = {**pkg.get("dependencies", {}), **pkg.get("devDependencies", {})}
        for fw, product in [("react", "react"), ("vue", "vue"), ("angular", "angular"), ("express", "expressjs")]:
            if fw in deps:
                ver = re.sub(r'[^0-9.]', '', deps[fw])
                if ver:
                    f = check_eol(product, ver)
                    if f: findings.append(f)
    except Exception:
        pass

elif tech == "go":
    m = re.search(r'^go\s+([\d.]+)', content, re.MULTILINE)
    if m:
        f = check_eol("go", m.group(1))
        if f: findings.append(f)

elif tech == "rust":
    # Rust edition / toolchain
    m = re.search(r'edition\s*=\s*"(\d+)"', content)
    if m:
        # Rust editions don't go EOL the same way — skip
        pass

print(json.dumps(findings))
PYEOF
2>/dev/null || echo "[]")

if [ "$eol_findings" = "[]" ] || [ -z "$eol_findings" ]; then
    exit 0
fi

count=$(echo "$eol_findings" | python3 -c "import sys,json; print(len(json.load(sys.stdin)))" 2>/dev/null || echo "1")

cat >&2 <<EOF
{
  "gate": "eol",
  "status": "failed",
  "tech": "$TECH_STACK",
  "summary": "$count End-of-Life dependency/runtime detected — upgrade to a supported version before pushing.",
  "findings": $eol_findings
}
EOF

exit 2
