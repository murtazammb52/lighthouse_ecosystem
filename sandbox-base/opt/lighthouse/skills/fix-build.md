---
name: fix-build
description: Fix compilation or build failures. Automatically invoked when the compile-check hook blocks a git commit with a structured JSON failure report.
---

# Fix Build Failures

You have been invoked because `compile-check.sh` blocked a `git commit` with a JSON failure report.

## Step 1 — Parse the Failure Report

Read the JSON from the hook output. Extract:
- `tech` — the tech stack
- `findings` — array of `{file, line, message}` errors
- `raw_output` — full compiler output for context

## Step 2 — Understand the Errors

Before fixing, categorise the errors:
- **Missing symbol / cannot find symbol** → missing import, wrong type name, or deleted class
- **Incompatible types** → type mismatch that needs a cast or refactor
- **Syntax error** → malformed code
- **Method not found** → wrong method name or signature mismatch
- **Package does not exist** → missing dependency in manifest

Errors often cascade — fixing one may eliminate several others. Start with root causes.

## Step 3 — Dispatch code-fixer

Spawn the `code-fixer` subagent with:
- The full failure report JSON
- Instruction to fix all compilation errors in the `findings` list
- The current tech stack and build command

## Step 4 — Verify

Run the compile script directly (not git commit):
```bash
source /opt/lighthouse/scripts/detect-tech.sh
eval "$BUILD_CMD"
```

If compilation succeeds → proceed to retry.
If compilation still fails → go back to Step 3 (max 3 total attempts).

## Step 5 — Retry

Retry the git commit. The compile-check hook will run again automatically.

## Escalation (after 3 failed attempts)

If compilation still fails after 3 attempts:

**Local mode:**
> "I was unable to fix the following compilation errors after 3 attempts. Here is what remains:\n\n[list remaining errors]\n\nThese likely require manual intervention."

**Sandbox mode:**
```
report_failure("Compilation failed after 3 fix attempts. Remaining errors: <error list>")
send_slack("❌ Build fix failed for <ticket>: <error summary>")
```
