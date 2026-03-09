#!/bin/bash
# compile-check.sh — Pre-commit gate: compilation.
# Delegates to run-compile.sh. Exit 0 = allow, Exit 2 = block.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec "$SCRIPT_DIR/../scripts/run-compile.sh"
