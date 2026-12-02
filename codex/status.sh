#!/usr/bin/env bash
set -euo pipefail

case_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
log_file="$case_dir/logs/pipeline.log"
container_name="dafoam-two-element-maxlift"

if docker container inspect "$container_name" >/dev/null 2>&1; then
    docker inspect "$container_name" \
        --format 'STATE={{.State.Status}} EXIT={{.State.ExitCode}} OOM={{.State.OOMKilled}} STARTED={{.State.StartedAt}} FINISHED={{.State.FinishedAt}}'
    docker inspect "$container_name" \
        --format 'SHM_BYTES={{.HostConfig.ShmSize}} N_PROCS={{range .Config.Env}}{{if eq (index (split . "=") 0) "N_PROCS"}}{{index (split . "=") 1}}{{end}}{{end}}'
    state="$(docker inspect "$container_name" --format '{{.State.Status}}')"
    if [[ "$state" == "exited" ]]; then
        exit_code="$(docker inspect "$container_name" --format '{{.State.ExitCode}}')"
        if [[ "$exit_code" == "0" ]]; then
            echo "RESULT: completed successfully"
        else
            echo "RESULT: failed with exit code $exit_code"
        fi
    fi
else
    echo "NO CONTAINER: not launched or explicitly removed"
fi

if [[ -f "$log_file" ]]; then
    echo
    echo "Last 30 log lines:"
    tail -n 30 "$log_file"
fi

if [[ -f "$case_dir/logs/staged_status.txt" ]]; then
    echo
    echo "Staged workflow: $(<"$case_dir/logs/staged_status.txt")"
    if [[ -f "$case_dir/logs/staged_run_dir" ]]; then
        echo "Artifacts: $(<"$case_dir/logs/staged_run_dir")"
    fi
    if [[ -f "$case_dir/logs/optimal_mpi_ranks" ]]; then
        echo "Autotuned MPI ranks: $(<"$case_dir/logs/optimal_mpi_ranks")"
    fi
fi

if [[ -f "$case_dir/logs/validated_result.json" ]]; then
    python3 - "$case_dir/logs/validated_result.json" <<'PY'
import json
import sys

result = json.load(open(sys.argv[1]))
print(
    "Validated result: "
    f"iteration={result['candidate_iteration']} CL={result['validated_cl']:.8f}"
)
PY
fi

if [[ -f "$case_dir/logs/lift_convergence.json" ]]; then
    python3 - "$case_dir/logs/lift_convergence.json" <<'PY'
import json
import sys

state = json.load(open(sys.argv[1]))
thresholds = state.get("thresholds", {})
latest_feasible = state.get("latest_feasible") or {}
objective_range = state.get("objective_range")
range_text = "pending" if objective_range is None else f"{objective_range:.3e}"
print(
    "Inner lift convergence: "
    f"{state.get('status', 'unknown')} "
    f"major={latest_feasible.get('major_iteration', '—')} "
    f"windows={state.get('stable_window_streak', 0)}/{thresholds.get('required_windows', '—')} "
    f"delta_CL={range_text}"
)
PY
fi

if [[ -f "$case_dir/logs/optimizer_watchdog.json" ]]; then
    python3 - "$case_dir/logs/optimizer_watchdog.json" <<'PY'
import json
import sys

state = json.load(open(sys.argv[1]))
elapsed = state.get("evaluation_elapsed_seconds")
elapsed_text = "—" if elapsed is None else f"{elapsed / 60.0:.1f} min"
print(
    "Optimizer watchdog: "
    f"{state.get('status', 'unknown')} "
    f"phase={state.get('phase', 'unknown')} "
    f"evaluation={state.get('evaluation', '—')} "
    f"elapsed={elapsed_text}"
)
PY
fi
