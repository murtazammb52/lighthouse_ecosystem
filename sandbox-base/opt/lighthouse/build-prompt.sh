#!/bin/bash
set -euo pipefail

# =============================================================================
# Lighthouse Prompt Builder
# =============================================================================
# Takes EVENT_JSON as $1 argument. Reads the event JSON to build a
# task-appropriate prompt based on the taskType field.
#
# Supported task types:
#   - review:    Code review prompt with PR details
#   - implement: Feature implementation prompt with Jira ticket details
#   - fix:       Bug fix prompt with bug details
#   - test:      Test writing prompt
#
# Outputs the prompt string to stdout.
# =============================================================================

EVENT_JSON="$1"

# Extract common fields from the event payload
TASK_TYPE=$(echo "$EVENT_JSON" | jq -r '.taskType')
REPO_OWNER=$(echo "$EVENT_JSON" | jq -r '.repository.owner')
REPO_NAME=$(echo "$EVENT_JSON" | jq -r '.repository.name')
BRANCH=$(echo "$EVENT_JSON" | jq -r '.repository.branch')
CORRELATION_ID=$(echo "$EVENT_JSON" | jq -r '.correlationId // "unknown"')

# Build a prompt based on the task type
case "$TASK_TYPE" in

  review)
    # Extract PR-specific fields
    PR_ID=$(echo "$EVENT_JSON" | jq -r '.pullRequest.id // "unknown"')
    PR_TITLE=$(echo "$EVENT_JSON" | jq -r '.pullRequest.title // "No title"')
    PR_DESCRIPTION=$(echo "$EVENT_JSON" | jq -r '.pullRequest.description // "No description"')
    PR_SOURCE_BRANCH=$(echo "$EVENT_JSON" | jq -r '.pullRequest.sourceBranch // .repository.branch')
    PR_TARGET_BRANCH=$(echo "$EVENT_JSON" | jq -r '.pullRequest.targetBranch // "main"')
    PR_AUTHOR=$(echo "$EVENT_JSON" | jq -r '.pullRequest.author // "unknown"')
    PR_DIFF_URL=$(echo "$EVENT_JSON" | jq -r '.pullRequest.diffUrl // ""')
    REVIEW_SCOPE=$(echo "$EVENT_JSON" | jq -r '.reviewScope // "full"')

    cat <<PROMPT
## Task: Code Review

You are reviewing Pull Request #${PR_ID} in ${REPO_OWNER}/${REPO_NAME}.

**PR Title:** ${PR_TITLE}
**Author:** ${PR_AUTHOR}
**Source Branch:** ${PR_SOURCE_BRANCH}
**Target Branch:** ${PR_TARGET_BRANCH}
**Review Scope:** ${REVIEW_SCOPE}

**PR Description:**
${PR_DESCRIPTION}

### Instructions

1. First, call lighthouse-state to report you are starting the review.
2. Use the code-analyzer sub-agent to understand the codebase structure and conventions.
3. Run \`git diff ${PR_TARGET_BRANCH}...${PR_SOURCE_BRANCH}\` to see all changes in this PR.
4. Review the changes for:
   - **Correctness**: Logic errors, edge cases, off-by-one errors
   - **Security**: SQL injection, XSS, hardcoded secrets, insecure dependencies
   - **Performance**: N+1 queries, unnecessary allocations, missing indexes
   - **Maintainability**: Code clarity, naming, duplication, adherence to existing patterns
   - **Testing**: Are new code paths covered by tests? Are tests meaningful?
5. Post review comments on specific lines using the lighthouse-pr MCP tool.
6. If the PR looks good, approve it. If changes are needed, request changes.
7. Post a summary comment on the PR with your overall assessment.
8. Update the Jira ticket (if linked) with the review status.
9. Send a Slack notification with the review summary.
10. Call lighthouse-state to report completion.

**Correlation ID:** ${CORRELATION_ID}
PROMPT
    ;;

  implement)
    # Extract Jira/implementation-specific fields
    JIRA_KEY=$(echo "$EVENT_JSON" | jq -r '.jira.key // "unknown"')
    JIRA_SUMMARY=$(echo "$EVENT_JSON" | jq -r '.jira.summary // "No summary"')
    JIRA_DESCRIPTION=$(echo "$EVENT_JSON" | jq -r '.jira.description // "No description"')
    JIRA_ACCEPTANCE_CRITERIA=$(echo "$EVENT_JSON" | jq -r '.jira.acceptanceCriteria // "No acceptance criteria provided"')
    JIRA_STORY_POINTS=$(echo "$EVENT_JSON" | jq -r '.jira.storyPoints // "unestimated"')
    JIRA_PRIORITY=$(echo "$EVENT_JSON" | jq -r '.jira.priority // "Medium"')
    JIRA_LABELS=$(echo "$EVENT_JSON" | jq -r '(.jira.labels // []) | join(", ")')
    JIRA_PARENT=$(echo "$EVENT_JSON" | jq -r '.jira.parent // ""')
    JIRA_ATTACHMENTS=$(echo "$EVENT_JSON" | jq -r '(.jira.attachments // []) | join(", ")')

    cat <<PROMPT
## Task: Implement Feature

You are implementing Jira ticket **${JIRA_KEY}** in ${REPO_OWNER}/${REPO_NAME}.

**Summary:** ${JIRA_SUMMARY}
**Priority:** ${JIRA_PRIORITY}
**Story Points:** ${JIRA_STORY_POINTS}
**Labels:** ${JIRA_LABELS}

**Description:**
${JIRA_DESCRIPTION}

**Acceptance Criteria:**
${JIRA_ACCEPTANCE_CRITERIA}

### Instructions

1. First, call lighthouse-state to report you are starting implementation.
2. Update the Jira ticket status to "In Progress" using lighthouse-jira.
3. Use the code-analyzer sub-agent to understand the codebase structure, patterns, and conventions.
4. Create a feature branch: \`git checkout -b lighthouse/jira/${JIRA_KEY}\`
5. Plan the implementation based on the acceptance criteria.
6. Use the requirement-coder sub-agent to implement the feature.
7. Use the test-writer sub-agent to write tests for the new code.
8. Run the build and tests to verify everything passes.
9. If tests fail, use the code-fixer sub-agent to resolve issues.
10. Commit changes with a clear message referencing ${JIRA_KEY}.
11. Push the branch and create a PR using lighthouse-pr.
12. Update the Jira ticket with the PR link using lighthouse-jira.
13. Send a Slack notification using lighthouse-notify.
14. Call lighthouse-state to report completion.

**Correlation ID:** ${CORRELATION_ID}
PROMPT
    ;;

  fix)
    # Extract bug-specific fields
    BUG_ID=$(echo "$EVENT_JSON" | jq -r '.bug.id // .jira.key // "unknown"')
    BUG_TITLE=$(echo "$EVENT_JSON" | jq -r '.bug.title // .jira.summary // "No title"')
    BUG_DESCRIPTION=$(echo "$EVENT_JSON" | jq -r '.bug.description // .jira.description // "No description"')
    BUG_STEPS_TO_REPRODUCE=$(echo "$EVENT_JSON" | jq -r '.bug.stepsToReproduce // "Not provided"')
    BUG_EXPECTED_BEHAVIOR=$(echo "$EVENT_JSON" | jq -r '.bug.expectedBehavior // "Not provided"')
    BUG_ACTUAL_BEHAVIOR=$(echo "$EVENT_JSON" | jq -r '.bug.actualBehavior // "Not provided"')
    BUG_SEVERITY=$(echo "$EVENT_JSON" | jq -r '.bug.severity // .jira.priority // "Medium"')
    BUG_STACK_TRACE=$(echo "$EVENT_JSON" | jq -r '.bug.stackTrace // ""')
    BUG_AFFECTED_FILES=$(echo "$EVENT_JSON" | jq -r '(.bug.affectedFiles // []) | join(", ")')
    BUILD_LOG_URL=$(echo "$EVENT_JSON" | jq -r '.bug.buildLogUrl // ""')

    cat <<PROMPT
## Task: Fix Bug

You are fixing bug **${BUG_ID}** in ${REPO_OWNER}/${REPO_NAME}.

**Title:** ${BUG_TITLE}
**Severity:** ${BUG_SEVERITY}

**Description:**
${BUG_DESCRIPTION}

**Steps to Reproduce:**
${BUG_STEPS_TO_REPRODUCE}

**Expected Behavior:**
${BUG_EXPECTED_BEHAVIOR}

**Actual Behavior:**
${BUG_ACTUAL_BEHAVIOR}

**Stack Trace:**
\`\`\`
${BUG_STACK_TRACE}
\`\`\`

**Affected Files:** ${BUG_AFFECTED_FILES}
**Build Log URL:** ${BUILD_LOG_URL}

### Instructions

1. First, call lighthouse-state to report you are starting the fix.
2. Update the Jira ticket status to "In Progress" using lighthouse-jira (if applicable).
3. Use the code-analyzer sub-agent to understand the codebase around the affected area.
4. Create a fix branch: \`git checkout -b lighthouse/fix/${BUG_ID}\`
5. Use the code-fixer sub-agent to:
   a. Reproduce the issue (write a failing test if possible)
   b. Identify the root cause
   c. Implement the fix
   d. Verify the fix resolves the issue
6. Use the test-writer sub-agent to add regression tests.
7. Run the full test suite to ensure no regressions.
8. Commit changes with a clear message referencing ${BUG_ID}.
9. Push the branch and create a PR using lighthouse-pr.
10. Update the Jira ticket with the fix details and PR link.
11. Send a Slack notification using lighthouse-notify.
12. Call lighthouse-state to report completion.

**Correlation ID:** ${CORRELATION_ID}
PROMPT
    ;;

  test)
    # Extract test-specific fields
    TEST_TARGET=$(echo "$EVENT_JSON" | jq -r '.test.target // "overall"')
    TEST_COVERAGE_THRESHOLD=$(echo "$EVENT_JSON" | jq -r '.test.coverageThreshold // "80"')
    TEST_FOCUS_AREAS=$(echo "$EVENT_JSON" | jq -r '(.test.focusAreas // []) | join(", ")')
    TEST_EXCLUDE_PATTERNS=$(echo "$EVENT_JSON" | jq -r '(.test.excludePatterns // []) | join(", ")')
    JIRA_KEY=$(echo "$EVENT_JSON" | jq -r '.jira.key // ""')

    cat <<PROMPT
## Task: Write Tests

You are improving test coverage for ${REPO_OWNER}/${REPO_NAME}.

**Target:** ${TEST_TARGET}
**Coverage Threshold:** ${TEST_COVERAGE_THRESHOLD}%
**Focus Areas:** ${TEST_FOCUS_AREAS}
**Exclude Patterns:** ${TEST_EXCLUDE_PATTERNS}

### Instructions

1. First, call lighthouse-state to report you are starting test writing.
2. Use the code-analyzer sub-agent to understand:
   a. The existing test framework and patterns
   b. Current test coverage (run coverage report if possible)
   c. Which files/modules lack adequate coverage
3. Create a branch: \`git checkout -b lighthouse/tests/${JIRA_KEY:-coverage-improvement}\`
4. Use the test-writer sub-agent to write tests for uncovered code paths.
5. Focus on:
   - **Unit tests**: Test individual functions and methods
   - **Edge cases**: Null inputs, empty collections, boundary values
   - **Error paths**: Exception handling, error responses
   - **Integration points**: API endpoints, database queries
6. Run all tests to verify they pass.
7. Run coverage report to verify improvement.
8. Commit changes with a clear message.
9. Push the branch and create a PR using lighthouse-pr.
10. Update the Jira ticket (if applicable) with coverage results.
11. Send a Slack notification with coverage summary.
12. Call lighthouse-state to report completion with coverage metrics.

**Correlation ID:** ${CORRELATION_ID}
PROMPT
    ;;

  *)
    # Unknown task type — provide a generic prompt with available context
    EXTRA_CONTEXT=$(echo "$EVENT_JSON" | jq -r '.context // ""')

    cat <<PROMPT
## Task: ${TASK_TYPE}

You have been triggered with task type "${TASK_TYPE}" in ${REPO_OWNER}/${REPO_NAME} on branch ${BRANCH}.

**Event Payload:**
\`\`\`json
$(echo "$EVENT_JSON" | jq '.')
\`\`\`

### Instructions

1. First, call lighthouse-state to report you are starting work.
2. Use the code-analyzer sub-agent to understand the codebase.
3. Analyze the event payload and determine what actions are needed.
4. Execute the appropriate actions.
5. Commit and push any changes.
6. Create a PR if code was modified.
7. Send notifications as appropriate.
8. Call lighthouse-state to report completion.

**Correlation ID:** ${CORRELATION_ID}
PROMPT
    ;;

esac
