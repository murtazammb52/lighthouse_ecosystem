#!/bin/bash
# coverage-check.sh — Pre-commit gate: test coverage.
# Delegates to run-coverage.sh. Exit 0 = allow, Exit 2 = block.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec "$SCRIPT_DIR/../scripts/run-coverage.sh"
