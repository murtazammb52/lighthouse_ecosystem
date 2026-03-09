#!/bin/bash
# duplication-check.sh — Pre-commit gate: code duplication.
# Delegates to run-duplication.sh. Exit 0 = allow, Exit 2 = block.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec "$SCRIPT_DIR/../scripts/run-duplication.sh"
