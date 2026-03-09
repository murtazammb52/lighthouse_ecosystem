#!/bin/bash
# eol-check.sh — Pre-push gate: End-of-Life dependency check.
# Delegates to check-eol.sh. Exit 0 = allow, Exit 2 = block.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec "$SCRIPT_DIR/../scripts/check-eol.sh"
