#!/usr/bin/env bash
# Scratch-only: no live database drop or overwrite.
set -euo pipefail
exec python3 "$(dirname "$0")/recovery_ops.py" restore "$@"
