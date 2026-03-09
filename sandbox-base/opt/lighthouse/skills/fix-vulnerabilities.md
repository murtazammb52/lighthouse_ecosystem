---
name: fix-vulnerabilities
description: Fix dependency vulnerabilities (CVEs) and End-of-Life library usage. Automatically invoked when the vulnerability-scan or eol-check hook blocks a git push.
---

# Fix Vulnerabilities and EOL Dependencies

You have been invoked because `vulnerability-scan.sh` or `eol-check.sh` blocked a `git push`.

## Step 1 — Parse the Failure Report

Read the JSON from the hook output. Note the `gate` field:
- `gate: "vulnerability"` → CVEs found in dependencies
- `gate: "eol"` → End-of-Life libraries in use

Extract:
- `tech` — the tech stack
- `findings` — each finding has `package`, `vulnerability_id` or `product`, `fix_versions` or `eol_date`
- `raw_output` — full scanner output

## Step 2 — Triage the Findings

For each finding, determine the fix strategy:

| Condition | Strategy |
|---|---|
| Fix version available in same major | Upgrade patch/minor |
| Fix requires major version bump | Upgrade + handle breaking changes |
| No fix available, severity < high | Document + add suppression comment |
| No fix available, severity = critical/high | Find alternative library |
| EOL with clear upgrade path | Upgrade to current LTS |
| EOL library (no successor) | Find maintained alternative |

## Step 3 — Dispatch security-fixer

Spawn the `security-fixer` subagent with:
- The full failure report JSON (including `gate`)
- The triage analysis from Step 2
- The tech stack and dependency file location
- Instruction to: upgrade each vulnerable dependency, verify compile passes, verify tests pass

## Step 4 — Verify

Run the scan again directly:
```bash
source /opt/lighthouse/scripts/detect-tech.sh

# For vulnerability gate:
eval "$VULN_CMD"

# For EOL gate:
/opt/lighthouse/scripts/check-eol.sh
```

If scan is clean → proceed to retry.
If findings remain → go back to Step 3 (max 3 total attempts).

## Step 5 — Retry

Retry the git push. The hook will fire again automatically.

## Escalation (after 3 failed attempts)

**Local mode:**
> "I was unable to resolve the following security findings after 3 attempts:\n\n[list remaining CVEs/EOL]\n\nPossible reasons:\n- No available fix version yet\n- Upgrade introduces too many breaking changes\n- Transitive dependency that cannot be directly pinned\n\nManual review required before this code can be pushed."

**Sandbox mode:**
```
report_failure("Security gate failed after 3 attempts. Unresolved: <CVE/EOL list>")
send_slack("⚠️ Security gate blocked push for <ticket>. Unresolved vulnerabilities require manual review.")
```
