#!/usr/bin/env bash
set -euo pipefail

case_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
target_image="${STRUCTURED_MESH_IMAGE:-dafoam/opt-packages:v5.1.0-geograd-stallguard-gmsh}"
builder_name="dafoam-structured-mesh-image-builder"
log_file="$case_dir/logs/structured-mesh-image-build.log"
exit_file="$case_dir/logs/structured-mesh-image-build.exit"

if docker container inspect "$builder_name" >/dev/null 2>&1; then
    docker inspect "$builder_name" \
        --format 'STATE={{.State.Status}} EXIT={{.State.ExitCode}} OOM={{.State.OOMKilled}} STARTED={{.State.StartedAt}} FINISHED={{.State.FinishedAt}}'
else
    echo "STATE=not-started"
fi

if [[ -s "$exit_file" ]]; then
    echo "RECORDED_EXIT=$(cat "$exit_file")"
fi

if docker image inspect "$target_image" >/dev/null 2>&1; then
    echo "IMAGE=available NAME=$target_image"
else
    echo "IMAGE=unavailable NAME=$target_image"
fi

if [[ -f "$log_file" ]]; then
    echo
    echo "Last 40 build-log lines:"
    tail -n 40 "$log_file"
fi
