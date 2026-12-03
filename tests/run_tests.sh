#!/bin/sh
# Runs the Quad Join tests in background Blender with a temporary, isolated
# user profile. Usage: tests/run_tests.sh [path/to/blender]
set -e
BLENDER="${1:-blender}"
HERE="$(cd "$(dirname "$0")" && pwd)"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
BLENDER_USER_RESOURCES="$TMP" "$BLENDER" -b --python-exit-code 1 --python "$HERE/test_quad_join.py"
