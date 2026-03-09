---
name: fix-quality
description: Fix code quality violations (lint errors, complexity) and code duplication. Automatically invoked when the code-quality or duplication-check hook blocks a git commit.
---

# Fix Quality and Duplication Issues

You have been invoked because `code-quality.sh` or `duplication-check.sh` blocked a `git commit`.

## Step 1 — Parse the Failure Report

Read the JSON from the hook output. Note the `gate` field:
- `gate: "quality"` → lint violations or complexity issues
- `gate: "duplication"` → duplicate code blocks found

Extract:
- `tech` — the tech stack
- `findings` — array of violations with file, line, rule, message
- `raw_output` — full linter output

## Step 2 — Assess the Scope

Count the findings and group by type:
- Style violations (whitespace, naming) → usually many, easy to fix
- Unused imports/variables → remove
- Complexity violations → require refactoring (careful)
- Duplication blocks → require extraction (careful)

If there are more than 20 findings, prioritise: fix errors first, then warnings.

## Step 3 — Dispatch quality-fixer

Spawn the `quality-fixer` subagent with:
- The full failure report JSON (including `gate` to distinguish quality vs duplication)
- The list of files affected
- The tech stack

## Step 4 — Verify

Run the check script directly:
```bash
source /opt/lighthouse/scripts/detect-tech.sh

# For quality gate:
eval "$LINT_CMD"

# For duplication gate:
eval "$DUPLICATION_CMD"
```

If check passes → proceed to retry.
If check still fails → go back to Step 3 (max 3 total attempts).

## Step 5 — Retry

Retry the git commit. The hook will fire again automatically.

## Escalation (after 3 failed attempts)

**Local mode:**
> "I was unable to resolve the following quality issues after 3 attempts:\n\n[list remaining issues]\n\nSome may require design decisions. Please review."

**Sandbox mode:**
```
report_failure("Quality gate failed after 3 fix attempts: <summary of remaining issues>")
```
