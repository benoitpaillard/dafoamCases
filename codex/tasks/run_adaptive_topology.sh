#!/usr/bin/env bash
# Independent successor to tasks/run_task.sh; never changes its plan or state.
set -euo pipefail
case_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
exec python3 "$case_dir/tasks/adaptive_topology/runner.py" "$@"
