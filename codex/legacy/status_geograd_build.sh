#!/usr/bin/env bash
set -euo pipefail

case_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
builder_name="dafoam-v5.1-geograd-builder"
log_file="$case_dir/logs/geograd-build.log"

if docker container inspect "$builder_name" >/dev/null 2>&1; then
    docker inspect "$builder_name" \
        --format 'STATE={{.State.Status}} EXIT={{.State.ExitCode}} OOM={{.State.OOMKilled}} STARTED={{.State.StartedAt}} FINISHED={{.State.FinishedAt}}'
else
    echo "NO BUILDER CONTAINER"
fi

if [[ -f "$log_file" ]]; then
    echo
    echo "Last 40 build-log lines:"
    tail -n 40 "$log_file"
fi
