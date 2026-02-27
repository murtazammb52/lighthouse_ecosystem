#!/bin/bash
# Protect-files hook for Claude Code PreToolUse (Edit|Write).
# Reads tool input JSON from stdin, extracts file_path, checks against
# protected patterns. Exit 0 = allow, Exit 2 = block with reason.
set -uo pipefail

# Read the tool input from stdin
INPUT=$(cat)

# Extract file_path from the JSON input
FILE_PATH=$(echo "$INPUT" | jq -r '.tool_input.file_path // .tool_input.path // empty' 2>/dev/null)

if [ -z "$FILE_PATH" ]; then
    # Cannot determine file path; allow the operation
    exit 0
fi

# Normalize to a relative path from /workspace
REL_PATH="${FILE_PATH#/workspace/}"

# Protected file patterns
PROTECTED_PATTERNS=(
    ".env"
    ".env.*"
    "package-lock.json"
    "yarn.lock"
    "pnpm-lock.yaml"
    "Gemfile.lock"
    "poetry.lock"
    "composer.lock"
    "Pipfile.lock"
    ".github/workflows/*"
    ".gitlab-ci.yml"
    "Jenkinsfile"
    "bitbucket-pipelines.yml"
    ".circleci/*"
    ".travis.yml"
    "Dockerfile"
    "docker-compose.yml"
    "docker-compose.yaml"
)

# Check the file against each protected pattern
for pattern in "${PROTECTED_PATTERNS[@]}"; do
    case "$REL_PATH" in
        $pattern)
            echo "BLOCKED: Editing '$REL_PATH' is not allowed. This file matches protected pattern '$pattern'. Protected files include environment configs, lock files, and CI/CD configurations." >&2
            exit 2
            ;;
    esac
done

# Check for hidden config files at the root level
case "$REL_PATH" in
    .*)
        # Allow .claude directory and .mcp.json (Lighthouse own configs)
        case "$REL_PATH" in
            .claude/*|.mcp.json)
                exit 0
                ;;
        esac
        # Block other hidden root files
        if [[ "$REL_PATH" != */* ]] || [[ "$REL_PATH" == .github/* ]] || [[ "$REL_PATH" == .circleci/* ]]; then
            echo "BLOCKED: Editing hidden/config file '$REL_PATH' is not allowed." >&2
            exit 2
        fi
        ;;
esac

exit 0
