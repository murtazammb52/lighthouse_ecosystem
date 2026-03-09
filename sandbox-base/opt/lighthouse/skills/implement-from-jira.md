---
name: implement-from-jira
description: Full end-to-end implementation of a Jira ticket — from understanding requirements to an open pull request with all quality gates passing. Use this for any implementation, bug fix, or test coverage task.
---

# Implement from Jira Ticket

Complete end-to-end implementation workflow. Every step must complete before the next begins.

## Step 1 — Report Progress

```
report_progress("Analysing codebase and requirements for <ticket-key>")
```

## Step 2 — Understand the Codebase

Spawn the code-analyzer subagent first. Always. This is not optional.

Ask it to return:
- Project structure and key directories
- Existing patterns (naming, architecture, error handling)
- How the build system works (`BUILD_CMD`, test runner, etc.)
- Where to place new code for this type of change
- Any existing related code that should inform the implementation

## Step 3 — Fetch the Ticket

```
get_ticket(key=<ticket-key>)
```

Read the full ticket: summary, description, acceptance criteria, linked tickets. If any acceptance criterion is ambiguous, note it — you will make a reasonable interpretation and document it in the PR.

## Step 4 — Create the Branch

```bash
git checkout -b lighthouse/jira/<ticket-key>
```

Never work on main/master directly.

## Step 5 — Implement

Spawn the appropriate subagent based on ticket type:

| Ticket type | Subagent |
|---|---|
| Story / Feature | `requirement-coder` |
| Bug | `code-fixer` |
| Test coverage | `test-writer` |

Give the subagent:
- The full ticket details
- The code-analyzer findings
- The acceptance criteria
- Any patterns or conventions to follow from the analysis

## Step 6 — Write Tests

If the implementation subagent did not already write comprehensive tests, spawn `test-writer` to:
- Write unit tests for all new/changed functions
- Write integration tests for new API endpoints or service interactions
- Ensure all acceptance criteria are covered by at least one test

## Step 7 — Commit (Quality Gates Fire Automatically)

Stage and commit your changes:
```bash
git add -p   # stage only relevant changes
git commit -m "feat(<scope>): <summary>

<body explaining what and why>

Closes <ticket-key>"
```

The pre-commit hooks will fire automatically:
- **compile-check** → if it blocks, invoke `/fix-build`
- **code-quality** → if it blocks, invoke `/fix-quality`
- **duplication-check** → if it blocks, invoke `/fix-quality`
- **coverage-check** → if it blocks, invoke `/fix-coverage`

Each fix skill will attempt up to 3 times. If escalation occurs, report_failure and stop.

## Step 8 — Push (Security Gates Fire Automatically)

```bash
git push -u origin lighthouse/jira/<ticket-key>
```

The pre-push hooks will fire automatically:
- **vulnerability-scan** → if it blocks, invoke `/fix-vulnerabilities`
- **eol-check** → if it blocks, invoke `/fix-vulnerabilities`

## Step 9 — Create Pull Request

```
create_pr(
  owner=<repo owner>,
  repo=<repo name>,
  title="<ticket-key>: <summary>",
  description="## Summary\n<what and why>\n\n## Acceptance Criteria\n<checklist from ticket>\n\n## Test Plan\n<how to verify>",
  source_branch="lighthouse/jira/<ticket-key>",
  target_branch="main"
)
```

## Step 10 — Update Jira

```
update_ticket(
  key=<ticket-key>,
  status="In Review",
  comment="Implementation complete. PR: <pr_url>\n\nAll quality gates passed:\n- ✅ Compilation\n- ✅ Code quality\n- ✅ No duplication\n- ✅ Test coverage\n- ✅ No vulnerabilities\n- ✅ No EOL dependencies"
)
```

## Step 11 — Notify

```
send_slack(
  message="🚀 *<ticket-key>* implementation complete\n*<ticket-title>*\nPR ready for review: <pr_url>"
)
```

## Step 12 — Report Success

```
report_success(
  summary="Implemented <ticket-key>: <ticket-title>. All quality gates passed. PR: <pr_url>",
  pr_url=<pr_url>
)
```

## Step 13 — Save Learnings

Before finishing, capture anything non-obvious about this repo:
```
save_learnings(<updated learnings markdown>)
```

## Escalation Rules

If any step cannot complete after reasonable attempts:
1. Document exactly what was tried and what failed
2. `report_failure(reason=<detailed explanation>)`
3. `send_slack(message="❌ Could not complete <ticket-key>: <reason>")`
4. Stop — do not leave the repo in a broken state
