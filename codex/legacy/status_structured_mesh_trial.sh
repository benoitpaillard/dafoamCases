#!/usr/bin/env bash
set -euo pipefail

case_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
container_name="dafoam-structured-mesh-trial"
path_file="$case_dir/logs/structured-mesh-trial.path"

if docker container inspect "$container_name" >/dev/null 2>&1; then
    docker inspect "$container_name" \
        --format 'STATE={{.State.Status}} EXIT={{.State.ExitCode}} OOM={{.State.OOMKilled}} STARTED={{.State.StartedAt}} FINISHED={{.State.FinishedAt}}'
else
    echo "STATE=not-started"
fi

if [[ -s "$path_file" ]]; then
    run_rel="$(cat "$path_file")"
    run_dir="$case_dir/$run_rel"
    echo "RUN=$run_rel"
    if [[ -f "$run_dir/case/mesh_summary.json" ]]; then
        echo
        echo "Mesh summary:"
        cat "$run_dir/case/mesh_summary.json"
    elif [[ -f "$run_dir/pipeline.log" ]]; then
        echo
        echo "Last 60 pipeline-log lines:"
        tail -n 60 "$run_dir/pipeline.log"
    fi
fi
