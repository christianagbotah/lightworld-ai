#!/usr/bin/env bash
set -euo pipefail
exec python3 "$(dirname "$0")/recovery_ops.py" backup "$@"
