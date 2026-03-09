#!/bin/bash
# code-quality.sh — Pre-commit gate: lint and code quality.
# Delegates to run-quality.sh. Exit 0 = allow, Exit 2 = block.
# Replaces pre-commit-lint.sh with structured JSON output.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec "$SCRIPT_DIR/../scripts/run-quality.sh"
