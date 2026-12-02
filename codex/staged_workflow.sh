#!/usr/bin/env bash
set -euo pipefail

case_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$case_dir"

n_procs="${N_PROCS:-$(getconf _NPROCESSORS_ONLN)}"
available_procs="$(getconf _NPROCESSORS_ONLN)"
resume_stage="${STAGED_RESUME_STAGE:-}"
fresh_start="${STAGED_FRESH:-0}"
if [[ ! "$n_procs" =~ ^[1-9][0-9]*$ ]] || (( n_procs > available_procs )); then
    echo "N_PROCS=$n_procs must be an integer between 1 and $available_procs." >&2
    exit 2
fi
if [[ -z "$resume_stage" ]] && [[ "$fresh_start" != "1" ]] && [[ ! -f OptView.hst ]]; then
    echo "The previous OptView.hst is required as the initial remeshing seed." >&2
    exit 3
fi

if [[ -n "$resume_stage" ]]; then
    if [[ "$resume_stage" != "shape" ]] || [[ ! -f logs/staged_run_dir ]]; then
        echo "Only a recorded shape-stage run can currently be resumed." >&2
        exit 3
    fi
    run_dir="$(<logs/staged_run_dir)"
    if [[ ! -d "$run_dir/00_seed/export" ]]; then
        echo "Incomplete staged seed archive: $run_dir/00_seed/export" >&2
        exit 3
    fi
else
    run_id="run_$(date -u +%Y%m%dT%H%M%SZ)"
    run_dir="stages/$run_id"
fi
seed_dir="$run_dir/00_seed"
shape_dir="$run_dir/01_shape"
position_dir="$run_dir/02_position"
final_dir="$run_dir/04_robust_validation"
mkdir -p "$seed_dir" "$shape_dir" "$position_dir" logs
printf '%s\n' "$run_dir" > logs/staged_run_dir

current_phase="initializing staged workflow"

record_exit_status() {
    exit_code="$?"
    if (( exit_code != 0 )); then
        printf 'failed during %s (exit code %d)\n' "$current_phase" "$exit_code" > logs/staged_status.txt
    fi
}
trap record_exit_status EXIT

set_status() {
    current_phase="$1"
    printf '%s\n' "$1" > logs/staged_status.txt
    echo
    echo "STAGED WORKFLOW: $1"
}

run_mpi() {
    for processor_dir in "$case_dir"/processor[0-9]*; do
        [[ -d "$processor_dir" ]] || continue
        processor_name="$(basename "$processor_dir")"
        [[ "$processor_name" =~ ^processor[0-9]+$ ]] || continue
        rm -rf -- "$processor_dir"
    done
    for cache_file in "$case_dir"/dRdWColoring_*.bin "$case_dir"/dRdWColoring_*.bin.info; do
        [[ -f "$cache_file" ]] || continue
        rm -f -- "$cache_file"
    done
    foamDictionary system/decomposeParDict -entry numberOfSubdomains -set "$n_procs" >/dev/null
    mpirun --use-hwthread-cpus --bind-to none -np "$n_procs" python runScript.py "$@"
}

current_aoa() {
    python -c 'import json; print(json.load(open("cad/geometry.json"))["operating_aoa_deg"])'
}

# A run_model process and the following run_driver process are separate MPI
# jobs. Promote the latest decomposed primal solution into the root 0 fields so
# the second process starts from developed flow instead of a uniform field.
# This also recovers the useful final field left by a failed baseline solve.
promote_latest_parallel_solution() {
    [[ -d processor0 ]] || return 0

    mapfile -t solution_times < <(
        find processor0 -mindepth 1 -maxdepth 1 -type d -printf '%f\n' |
            awk '/^[0-9]+([.][0-9]+)?$/ && $1 > 0' |
            sort -g
    )
    (( ${#solution_times[@]} > 0 )) || return 0
    latest_time="${solution_times[-1]}"
    [[ "$latest_time" =~ ^[0-9]+([.][0-9]+)?$ ]] || return 0

    echo "Promoting decomposed solution time $latest_time into the root 0 fields."
    reconstructPar -time "$latest_time" >/dev/null
    for field in U p T nuTilda nut alphat; do
        if [[ -f "$latest_time/$field.gz" ]]; then
            cp "$latest_time/$field.gz" "0/$field.gz"
            rm -f "0/$field"
        elif [[ -f "$latest_time/$field" ]]; then
            cp "$latest_time/$field" "0/$field"
            rm -f "0/$field.gz"
        fi
    done
    rm -rf -- "$case_dir/$latest_time"
}

archive_case_definition() {
    destination="$1"
    mkdir -p "$destination/cad" "$destination/FFD"
    cp cad/main.dat cad/flap.dat cad/geometry.json "$destination/cad/"
    cp FFD/twoElementFFD.xyz "$destination/FFD/"
}

if [[ -n "$resume_stage" ]]; then
    set_status "resuming shape-only optimization with $n_procs MPI ranks"
    failure_id="$(date -u +%Y%m%dT%H%M%SZ)"
    [[ ! -f OptView.hst ]] || cp OptView.hst "$shape_dir/failed_OptView_${failure_id}.hst"
    [[ ! -f opt_Uno.txt ]] || cp opt_Uno.txt "$shape_dir/failed_opt_Uno_${failure_id}.txt"
    seed_aoa="$(current_aoa)"
    promote_latest_parallel_solution
elif [[ "$fresh_start" == "1" ]]; then
    set_status "archiving the current result before a fresh analytic restart"
    archive_case_definition "$seed_dir/pre_fresh_state"
    [[ ! -f OptView.hst ]] || cp OptView.hst "$seed_dir/pre_fresh_state/OptView.hst"
    [[ ! -f opt_Uno.txt ]] || cp opt_Uno.txt "$seed_dir/pre_fresh_state/opt_Uno.txt"
    [[ ! -f logs/validated_result.json ]] || \
        cp logs/validated_result.json "$seed_dir/pre_fresh_state/validated_result.json"
    rm -f logs/validated_result.json

    fresh_shape_aoa="${FRESH_SHAPE_AOA:-10.0}"
    set_status "generating the original analytic NACA geometry and mesh"
    ./mesh/generate_mesh.sh
    python cad/generate_geometry.py --preserve-profiles \
        --operating-aoa "$fresh_shape_aoa" > logs/cad.log 2>&1
    cp logs/mesh.log "$seed_dir/mesh.log"
    archive_case_definition "$seed_dir/input"
    archive_case_definition "$seed_dir/rebased"
    seed_aoa="$fresh_shape_aoa"
else
    set_status "archiving previous run and exporting its best feasible geometry"
    cp OptView.hst "$seed_dir/OptView.hst"
    [[ ! -f opt_Uno.txt ]] || cp opt_Uno.txt "$seed_dir/opt_Uno.txt"
    archive_case_definition "$seed_dir/input"
    python post/export_best_design.py \
        --history "$seed_dir/OptView.hst" \
        --output-dir "$seed_dir/export" \
        --apply-to-case

    seed_aoa="$(current_aoa)"
    set_status "remeshing the previous best design for the shape stage"
    MESH_GEOMETRY_MODE=preserve ./mesh/generate_mesh.sh
    cp logs/mesh.log "$seed_dir/mesh.log"
    archive_case_definition "$seed_dir/rebased"
fi

# The old root history is safely archived above. The dashboard follows the
# active stage through this conventional root filename.
rm -f OptView.hst opt_Uno.txt logs/optimization_shapes.json

set_status "running shape-only optimization at AOA ${seed_aoa} deg"
OPT_STAGE=shape BASELINE_AOA="$seed_aoa" run_mpi -task run_model
cp logs/baseline.json "$shape_dir/baseline.json"
promote_latest_parallel_solution
OPT_STAGE=shape BASELINE_AOA="$seed_aoa" run_mpi -task run_driver -optimizer Uno
cp OptView.hst "$shape_dir/OptView.hst"
cp opt_Uno.txt "$shape_dir/opt_Uno.txt"

set_status "exporting the optimized shape and remeshing for angle/position optimization"
python post/export_best_design.py \
    --history "$shape_dir/OptView.hst" \
    --output-dir "$shape_dir/export" \
    --fixed-aoa "$seed_aoa" \
    --apply-to-case
MESH_GEOMETRY_MODE=preserve ./mesh/generate_mesh.sh
cp logs/mesh.log "$shape_dir/mesh.log"
archive_case_definition "$shape_dir/rebased"

position_aoa="$(current_aoa)"
rm -f OptView.hst opt_Uno.txt logs/optimization_shapes.json
set_status "running AOA, flap-angle, and flap-translation optimization"
OPT_STAGE=position BASELINE_AOA="$position_aoa" run_mpi -task run_model
cp logs/baseline.json "$position_dir/baseline.json"
promote_latest_parallel_solution
OPT_STAGE=position BASELINE_AOA="$position_aoa" run_mpi -task run_driver -optimizer Uno
cp OptView.hst "$position_dir/OptView.hst"
cp opt_Uno.txt "$position_dir/opt_Uno.txt"

set_status "remesh-validating accepted designs and selecting the highest reproducible lift"
./robust_validation_workflow.sh "$run_dir"

set_status "completed successfully: $run_dir"
trap - EXIT
echo "Final validation: $final_dir/validation.json"
