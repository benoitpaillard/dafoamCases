#!/usr/bin/env bash
set -euo pipefail

case_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
container_name="dafoam-structured-primal"
path_file="$case_dir/logs/structured-primal.path"

if docker container inspect "$container_name" >/dev/null 2>&1; then
    docker inspect "$container_name" \
        --format 'STATE={{.State.Status}} EXIT={{.State.ExitCode}} OOM={{.State.OOMKilled}} STARTED={{.State.StartedAt}} FINISHED={{.State.FinishedAt}}'
else
    echo "STATE=not-started"
fi

if [[ -s "$path_file" ]]; then
    validation_rel="$(cat "$path_file")"
    validation_dir="$case_dir/$validation_rel"
    echo "VALIDATION=$validation_rel"
    if [[ -f "$validation_dir/comparison.json" ]]; then
        echo
        echo "Comparison:"
        cat "$validation_dir/comparison.json"
    else
        resume_log="$(find "$validation_dir" -maxdepth 1 -type f -name 'primal_resume_from_*.log' -printf '%T@ %p\n' 2>/dev/null | sort -n | tail -1 | cut -d' ' -f2-)"
        if [[ -n "$resume_log" && -f "$resume_log" ]]; then
            echo
            echo "Latest continued-primal progress:"
            tail -n 60 "$resume_log"
        elif [[ -f "$validation_dir/primal.log" ]]; then
            echo
            echo "Latest primal progress:"
            tail -n 60 "$validation_dir/primal.log"
        elif [[ -f "$validation_dir/mapFields.log" ]]; then
            echo
            echo "Latest field-mapping progress:"
            tail -n 60 "$validation_dir/mapFields.log"
        fi
    fi
fi
