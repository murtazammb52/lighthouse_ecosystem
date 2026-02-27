#!/bin/bash
# Pre-commit lint hook for Claude Code.
# Runs the appropriate linter based on the project type.
# Exit 0 = allow commit, Exit 2 = block commit (Claude gets the stderr message).
set -uo pipefail

WORKSPACE="/workspace"

run_lint() {
    local linter_name="$1"
    shift
    local output
    output=$("$@" 2>&1)
    local exit_code=$?

    if [ $exit_code -ne 0 ]; then
        echo "Lint check ($linter_name) failed. Fix the issues before committing:" >&2
        echo "$output" >&2
        exit 2
    fi
}

# Node.js / TypeScript
if [ -f "$WORKSPACE/package.json" ]; then
    if grep -q '"lint"' "$WORKSPACE/package.json" 2>/dev/null; then
        run_lint "npm run lint" npm run lint --prefix "$WORKSPACE"
    elif [ -f "$WORKSPACE/node_modules/.bin/eslint" ]; then
        run_lint "eslint" "$WORKSPACE/node_modules/.bin/eslint" "$WORKSPACE/src" --quiet
    fi
fi

# Java (Maven with Checkstyle)
if [ -f "$WORKSPACE/pom.xml" ]; then
    if grep -q "checkstyle" "$WORKSPACE/pom.xml" 2>/dev/null; then
        run_lint "checkstyle" mvn -f "$WORKSPACE/pom.xml" checkstyle:check -q
    fi
fi

# Java (Gradle with Checkstyle)
if [ -f "$WORKSPACE/build.gradle" ] || [ -f "$WORKSPACE/build.gradle.kts" ]; then
    if grep -q "checkstyle" "$WORKSPACE/build.gradle" "$WORKSPACE/build.gradle.kts" 2>/dev/null; then
        run_lint "checkstyle" "$WORKSPACE/gradlew" -p "$WORKSPACE" checkstyleMain -q
    fi
fi

# Python
if [ -f "$WORKSPACE/pyproject.toml" ] || [ -f "$WORKSPACE/requirements.txt" ] || [ -f "$WORKSPACE/setup.py" ]; then
    if command -v ruff &>/dev/null; then
        run_lint "ruff" ruff check "$WORKSPACE" --quiet
    elif command -v flake8 &>/dev/null; then
        run_lint "flake8" flake8 "$WORKSPACE" --count --select=E9,F63,F7,F82 --show-source --statistics
    fi
fi

# Go
if [ -f "$WORKSPACE/go.mod" ]; then
    if command -v golangci-lint &>/dev/null; then
        run_lint "golangci-lint" golangci-lint run "$WORKSPACE/..."
    elif command -v go &>/dev/null; then
        run_lint "go vet" go vet "$WORKSPACE/..."
    fi
fi

# Rust
if [ -f "$WORKSPACE/Cargo.toml" ]; then
    if command -v cargo &>/dev/null; then
        run_lint "cargo clippy" cargo clippy --manifest-path "$WORKSPACE/Cargo.toml" -- -D warnings
    fi
fi

exit 0
