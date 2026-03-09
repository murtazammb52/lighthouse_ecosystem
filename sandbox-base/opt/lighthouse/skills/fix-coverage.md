---
name: fix-coverage
description: Add missing tests to recover test coverage that dropped below baseline. Automatically invoked when the coverage-check hook blocks a git commit.
---

# Fix Test Coverage Drop

You have been invoked because `coverage-check.sh` blocked a `git commit` — coverage has dropped below the baseline threshold.

## Step 1 — Parse the Failure Report

Read the JSON from the hook output. Extract:
- `tech` — the tech stack
- `findings[0]` — contains `baseline`, `current`, `drop`, `threshold`
- `raw_output` — coverage report showing which files/lines are uncovered

From the raw_output, identify:
- Which files have the lowest coverage
- Which functions or branches are not covered
- Which of these are part of the current commit (focus there first)

## Step 2 — Identify What Needs Tests

Run coverage with verbose output to see uncovered lines:
```bash
source /opt/lighthouse/scripts/detect-tech.sh
eval "$COVERAGE_CMD"
```

Look for:
- New functions added in this commit that have no tests
- New branches (if/else, try/catch) not exercised by tests
- Error handling paths not tested

## Step 3 — Dispatch test-writer

Spawn the `test-writer` subagent with:
- The coverage report (which files, which lines are uncovered)
- The list of files changed in the current commit (`git diff --cached --name-only`)
- The failing threshold and current coverage
- Instruction to write targeted tests for the uncovered code paths

## Step 4 — Verify

Run coverage again:
```bash
source /opt/lighthouse/scripts/detect-tech.sh
eval "$COVERAGE_CMD"
```

Check if coverage has recovered above baseline minus threshold.

If recovered → proceed to retry.
If still below → go back to Step 3 (max 3 total attempts).

## Step 5 — Retry

Retry the git commit. The hook will fire again automatically (coverage check will re-run).

## Escalation (after 3 failed attempts)

**Local mode:**
> "Coverage is still at X% (baseline: Y%). The following code paths remain untested:\n\n[list]\n\nSome paths may be difficult to test (e.g., infrastructure error paths). Consider whether the baseline should be updated."

**Sandbox mode:**
```
report_failure("Coverage gate failed after 3 attempts. Current: X%, baseline: Y%. Untested paths: <list>")
```
