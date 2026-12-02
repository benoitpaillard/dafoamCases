#!/usr/bin/env bash
set -euo pipefail

case_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$case_dir"

run_dir="${RECOVERY_RUN_DIR:-}"
if [[ -z "$run_dir" ]] && [[ -f logs/staged_run_dir ]]; then
    run_dir="$(<logs/staged_run_dir)"
fi
if [[ -z "$run_dir" ]] || [[ ! -d "$run_dir" ]]; then
    echo "RECOVERY_RUN_DIR or a valid logs/staged_run_dir is required." >&2
    exit 3
fi

cycle_dir="${RECOVERY_CYCLE_DIR:-}"
if [[ -z "$cycle_dir" ]]; then
    cycle_dir="$(find "$run_dir" -mindepth 1 -maxdepth 1 -type d \
        -name '[0-9][0-9]_joint' -printf '%f\n' | sort | tail -n 1)"
    cycle_dir="$run_dir/$cycle_dir"
fi
base_dir="$cycle_dir/base"
history="$cycle_dir/OptView.hst"
baseline="$cycle_dir/baseline.json"
validation_dir="$cycle_dir/remesh_validation"
fairness_dir="$run_dir/00_initial/fairness_reference/cad"

# A planned checkpoint terminates MPI before the normal workflow can copy the
# root history into its cycle directory. Archive that immutable evidence here
# before fresh-mesh validation cleans processor states or starts a new cycle.
if [[ ! -f "$history" && -f OptView.hst && -f "$baseline" && OptView.hst -nt "$baseline" ]]; then
    echo "Archiving completed optimizer history into $cycle_dir."
    cp OptView.hst "$history"
    [[ ! -f opt_Uno.txt ]] || cp opt_Uno.txt "$cycle_dir/opt_Uno.txt"
    mkdir -p "$cycle_dir/ffd_snapshots"
    python post/export_ffd_history.py \
        --history "$history" --output-dir "$cycle_dir/ffd_snapshots" \
        >> "$cycle_dir/ffd_snapshots/watcher.log" 2>&1
    for artifact in \
        logs/lift_convergence.json \
        logs/lift_convergence_stop.json \
        logs/optimizer_watchdog.json \
        logs/optimizer_watchdog_stop.json \
        logs/planned_optimizer_exit.json \
        logs/optimizer_settings.json; do
        [[ ! -f "$artifact" ]] || cp "$artifact" "$cycle_dir/"
    done
fi

for required in \
    "$base_dir/cad/geometry.json" "$base_dir/FFD/twoElementFFD.xyz" \
    "$history" "$baseline" "$fairness_dir/main.dat" "$fairness_dir/flap.dat"; do
    if [[ ! -f "$required" ]]; then
        echo "Interrupted-validation recovery input is missing: $required" >&2
        exit 3
    fi
done

printf 'recovering interrupted robust validation: %s\n' "$cycle_dir" \
    > logs/staged_status.txt
echo "Recovering robust validation for $cycle_dir."

VALIDATION_BASE_DIR="$base_dir" \
VALIDATION_HISTORY="$history" \
VALIDATION_BASELINE_JSON="$baseline" \
VALIDATION_OUTPUT_DIR="$validation_dir" \
PROFILE_FAIRNESS_REFERENCE_DIR="$fairness_dir" \
MESH_BACKEND="${RECOVERY_VALIDATION_MESH_BACKEND:-${VALIDATION_MESH_BACKEND:-${MESH_BACKEND:-snappy}}}" \
    ./robust_validation_workflow.sh "$run_dir"

echo "Recovered a restartable result: $validation_dir/validation.json."
