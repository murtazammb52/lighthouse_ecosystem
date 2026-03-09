#!/bin/bash
# detect-tech.sh — Single source of truth for tech stack detection.
#
# In sandbox: TECH_STACK is already set by the Manager (passed as ECS env var).
#             This script reads it directly — no file scanning needed.
# Locally:    TECH_STACK is not set. This script detects it from marker files.
#
# Usage: source this script, then use the exported variables.
#
# Exports:
#   TECH_STACK      — "java-maven" | "java-gradle" | "python" | "node" | "go" | "rust" | "unknown"
#   BUILD_CMD       — command to compile the project
#   LINT_CMD        — command to run the linter
#   TEST_CMD        — command to run the test suite
#   COVERAGE_CMD    — command to run tests with coverage output
#   DUPLICATION_CMD — command to detect code duplication
#   VULN_CMD        — command to scan for dependency vulnerabilities
#   DEP_FILE        — primary dependency manifest file path

set -uo pipefail

WORKSPACE="${WORKSPACE:-$(pwd)}"

# ── Tech detection ─────────────────────────────────────────────────────────────
# Sandbox sets TECH_STACK before boot. Locally we detect from marker files.

if [ -z "${TECH_STACK:-}" ]; then
    if [ -f "$WORKSPACE/pom.xml" ]; then
        TECH_STACK="java-maven"
    elif [ -f "$WORKSPACE/build.gradle" ] || [ -f "$WORKSPACE/build.gradle.kts" ]; then
        TECH_STACK="java-gradle"
    elif [ -f "$WORKSPACE/pyproject.toml" ] || [ -f "$WORKSPACE/requirements.txt" ] || [ -f "$WORKSPACE/setup.py" ]; then
        TECH_STACK="python"
    elif [ -f "$WORKSPACE/package.json" ]; then
        TECH_STACK="node"
    elif [ -f "$WORKSPACE/go.mod" ]; then
        TECH_STACK="go"
    elif [ -f "$WORKSPACE/Cargo.toml" ]; then
        TECH_STACK="rust"
    else
        TECH_STACK="unknown"
    fi
fi

# ── Command mapping ────────────────────────────────────────────────────────────

case "$TECH_STACK" in

    java-maven)
        BUILD_CMD="mvn -f \"$WORKSPACE/pom.xml\" compile -q"
        LINT_CMD="mvn -f \"$WORKSPACE/pom.xml\" checkstyle:check -q"
        TEST_CMD="mvn -f \"$WORKSPACE/pom.xml\" test -q"
        COVERAGE_CMD="mvn -f \"$WORKSPACE/pom.xml\" verify -q"
        DUPLICATION_CMD="mvn -f \"$WORKSPACE/pom.xml\" pmd:cpd -q"
        VULN_CMD="mvn -f \"$WORKSPACE/pom.xml\" org.owasp:dependency-check-maven:check -q"
        DEP_FILE="$WORKSPACE/pom.xml"
        ;;

    java-gradle)
        GRADLEW="$WORKSPACE/gradlew"
        [ ! -f "$GRADLEW" ] && GRADLEW="gradle"
        BUILD_CMD="$GRADLEW -p \"$WORKSPACE\" compileJava -q"
        LINT_CMD="$GRADLEW -p \"$WORKSPACE\" checkstyleMain -q"
        TEST_CMD="$GRADLEW -p \"$WORKSPACE\" test -q"
        COVERAGE_CMD="$GRADLEW -p \"$WORKSPACE\" test jacocoTestReport -q"
        DUPLICATION_CMD="$GRADLEW -p \"$WORKSPACE\" cpdCheck -q"
        VULN_CMD="$GRADLEW -p \"$WORKSPACE\" dependencyCheckAnalyze -q"
        DEP_FILE="$WORKSPACE/build.gradle"
        [ -f "$WORKSPACE/build.gradle.kts" ] && DEP_FILE="$WORKSPACE/build.gradle.kts"
        ;;

    python)
        BUILD_CMD="python3 -m py_compile \$(find \"$WORKSPACE\" -name '*.py' -not -path '*/.git/*' -not -path '*/node_modules/*' | head -200 | tr '\n' ' ')"
        LINT_CMD="ruff check \"$WORKSPACE\""
        TEST_CMD="pytest \"$WORKSPACE\" -q --tb=short"
        COVERAGE_CMD="pytest \"$WORKSPACE\" --cov=\"$WORKSPACE\" --cov-report=json:/tmp/coverage.json -q --tb=short"
        DUPLICATION_CMD="pylint --disable=all --enable=R0801 \"$WORKSPACE\" --exit-zero -f text"
        VULN_CMD="pip-audit --format json 2>/dev/null || pip-audit"
        DEP_FILE="$WORKSPACE/requirements.txt"
        [ -f "$WORKSPACE/pyproject.toml" ] && DEP_FILE="$WORKSPACE/pyproject.toml"
        ;;

    node)
        BUILD_CMD="npm --prefix \"$WORKSPACE\" run build --if-present"
        LINT_CMD="npm --prefix \"$WORKSPACE\" run lint --if-present"
        TEST_CMD="npm --prefix \"$WORKSPACE\" test -- --passWithNoTests --forceExit 2>/dev/null || npx --prefix \"$WORKSPACE\" jest --passWithNoTests --forceExit"
        COVERAGE_CMD="npm --prefix \"$WORKSPACE\" test -- --coverage --coverageReporters=json --passWithNoTests --forceExit 2>/dev/null || npx --prefix \"$WORKSPACE\" jest --coverage --coverageReporters=json --passWithNoTests --forceExit"
        DUPLICATION_CMD="npx jscpd \"$WORKSPACE/src\" --threshold 5 --silent --reporters consoleFull 2>/dev/null || echo 'jscpd not available'"
        VULN_CMD="npm --prefix \"$WORKSPACE\" audit --audit-level=high --json 2>/dev/null || npm --prefix \"$WORKSPACE\" audit --audit-level=high"
        DEP_FILE="$WORKSPACE/package.json"
        ;;

    go)
        BUILD_CMD="go build \"$WORKSPACE/...\""
        LINT_CMD="golangci-lint run \"$WORKSPACE/...\" 2>/dev/null || go vet \"$WORKSPACE/...\""
        TEST_CMD="go test \"$WORKSPACE/...\" -v -count=1"
        COVERAGE_CMD="go test -coverprofile=/tmp/coverage.out \"$WORKSPACE/...\" && go tool cover -func=/tmp/coverage.out"
        DUPLICATION_CMD="dupl -t 50 \"$WORKSPACE\" 2>/dev/null || echo 'dupl not available'"
        VULN_CMD="govulncheck \"$WORKSPACE/...\" 2>/dev/null || echo 'govulncheck not available'"
        DEP_FILE="$WORKSPACE/go.mod"
        ;;

    rust)
        BUILD_CMD="cargo build --manifest-path \"$WORKSPACE/Cargo.toml\""
        LINT_CMD="cargo clippy --manifest-path \"$WORKSPACE/Cargo.toml\" -- -D warnings"
        TEST_CMD="cargo test --manifest-path \"$WORKSPACE/Cargo.toml\""
        COVERAGE_CMD="cargo tarpaulin --manifest-path \"$WORKSPACE/Cargo.toml\" --out Json --output-dir /tmp 2>/dev/null || cargo test --manifest-path \"$WORKSPACE/Cargo.toml\""
        DUPLICATION_CMD="echo 'INFO: No standard Rust duplication tool configured — skipping'"
        VULN_CMD="cargo audit --json 2>/dev/null || cargo audit"
        DEP_FILE="$WORKSPACE/Cargo.toml"
        ;;

    *)
        BUILD_CMD=""
        LINT_CMD=""
        TEST_CMD=""
        COVERAGE_CMD=""
        DUPLICATION_CMD=""
        VULN_CMD=""
        DEP_FILE=""
        ;;

esac

export TECH_STACK BUILD_CMD LINT_CMD TEST_CMD COVERAGE_CMD DUPLICATION_CMD VULN_CMD DEP_FILE WORKSPACE
