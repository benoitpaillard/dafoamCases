#!/usr/bin/env bash
set -euo pipefail

case_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$case_dir"

# Python steps formerly embedded here as heredocs: post/workflow_steps.py.
workflow_step() {
    PYTHONPATH="$case_dir/post" python -m workflow_steps "$@"
}

n_procs="${N_PROCS:-$(getconf _NPROCESSORS_ONLN)}"
available_procs="$(getconf _NPROCESSORS_ONLN)"
mpi_bind_to_cores="${MPI_BIND_TO_CORES:-0}"
exploration_mesh_backend="${EXPLORATION_MESH_BACKEND:-${MESH_BACKEND:-snappy}}"
validation_mesh_backend="${VALIDATION_MESH_BACKEND:-$exploration_mesh_backend}"
audit_mesh_backend="${AUDIT_MESH_BACKEND:-}"
audit_mesh_interval="${AUDIT_MESH_INTERVAL:-4}"
max_cycles="${JOINT_MAX_REMESH_CYCLES:-12}"
lift_tolerance="${JOINT_LIFT_TOLERANCE:-0.002}"
required_stagnant_cycles="${JOINT_STAGNANT_CYCLES:-2}"
required_fairness_stagnant_cycles="${FAIRNESS_STAGNANT_CYCLES:-3}"
initial_main_bound="${JOINT_MAIN_SHAPE_BOUND:-0.045}"
initial_flap_bound="${JOINT_FLAP_SHAPE_BOUND:-0.025}"
trust_main="${TRUST_MAIN_INITIAL:-0.003}"
trust_flap="${TRUST_FLAP_INITIAL:-0.002}"
trust_aoa="${TRUST_AOA_INITIAL:-0.75}"
trust_rotation="${TRUST_ROTATION_INITIAL:-1.5}"
trust_translation="${TRUST_TRANSLATION_INITIAL:-0.001}"
trust_main_min="${TRUST_MAIN_MIN:-0.000375}"
trust_flap_min="${TRUST_FLAP_MIN:-0.00025}"
trust_main_max="${TRUST_MAIN_MAX:-$initial_main_bound}"
trust_flap_max="${TRUST_FLAP_MAX:-$initial_flap_bound}"
trust_aoa_min="${TRUST_AOA_MIN:-0.125}"
trust_rotation_min="${TRUST_ROTATION_MIN:-0.25}"
trust_translation_min="${TRUST_TRANSLATION_MIN:-0.000125}"
trust_aoa_max="${TRUST_AOA_MAX:-4.0}"
trust_rotation_max="${TRUST_ROTATION_MAX:-8.0}"
trust_translation_max="${TRUST_TRANSLATION_MAX:-0.005}"
trust_shrink_factor="${TRUST_SHRINK_FACTOR:-0.5}"
trust_expand_factor="${TRUST_EXPAND_FACTOR:-1.5}"
trust_accept_ratio="${TRUST_ACCEPT_RATIO:-0.10}"
trust_expand_ratio="${TRUST_EXPAND_RATIO:-0.75}"
start_aoa="${FRESH_SHAPE_AOA:-10.0}"
start_mode="${JOINT_START_MODE:-analytic}"
aoa_lower="${JOINT_AOA_MIN:-0.0}"
aoa_upper="${JOINT_AOA_MAX:-22.0}"
aoa_hard_upper="${JOINT_AOA_HARD_MAX:-28.0}"
aoa_expansion_step="${JOINT_AOA_EXPANSION_STEP:-2.0}"
flap_lower="${JOINT_FLAP_DEFLECTION_MIN:-0.0}"
flap_upper="${JOINT_FLAP_DEFLECTION_MAX:-50.0}"
flap_hard_upper="${JOINT_FLAP_DEFLECTION_HARD_MAX:-70.0}"
flap_expansion_step="${JOINT_FLAP_EXPANSION_STEP:-10.0}"
lift_stop_window="${LIFT_STOP_WINDOW:-5}"
lift_stop_range_tol="${LIFT_STOP_RANGE_TOL:-1e-4}"
lift_stop_improvement_tol="${LIFT_STOP_IMPROVEMENT_TOL:-1e-4}"
lift_stop_feasibility_tol="${LIFT_STOP_FEASIBILITY_TOL:-1e-4}"
lift_stop_required_windows="${LIFT_STOP_REQUIRED_WINDOWS:-2}"
lift_stop_min_major="${LIFT_STOP_MIN_MAJOR:-20}"
physical_main_separation_limit="${MAIN_SEPARATION_LIMIT:-0.30}"
physical_flap_separation_limit="${FLAP_SEPARATION_LIMIT:-0.30}"
main_optimizer_separation_limit="${OPT_MAIN_SEPARATION_LIMIT:-$physical_main_separation_limit}"
flap_optimizer_separation_limit="${OPT_FLAP_SEPARATION_LIMIT:-$physical_flap_separation_limit}"
remesh_max_major="${REMESH_MAX_MAJOR:-2}"
mesh_violation_patience="${MESH_VIOLATION_PATIENCE:-0}"
mesh_violation_relative_limit="${MESH_VIOLATION_RELATIVE_LIMIT:-0.02}"
# Total lift gain is strongly biased toward AOA/flap motion and previously
# interrupted every cycle after one step. Zero disables that trigger; the
# major-iteration checkpoint and feasible-lift plateau remain active.
remesh_lift_gain="${REMESH_LIFT_GAIN:-0.0}"
profile_max_curvature_variation_ratio="${PROFILE_MAX_CURVATURE_VARIATION_RATIO:-3.5}"
fairness_boundary_fraction="${FAIRNESS_BOUNDARY_FRACTION:-0.95}"
primary_capture_cl_tolerance="${PRIMARY_CAPTURE_CL_TOLERANCE:-0.002}"
primary_capture_angle_tolerance="${PRIMARY_CAPTURE_ANGLE_TOLERANCE_DEG:-0.001}"
decompose_timeout_seconds="${DECOMPOSE_TIMEOUT_SECONDS:-180}"
model_timeout_seconds="${VALIDATION_MODEL_TIMEOUT_SECONDS:-1200}"
primary_timeout_seconds="${VALIDATION_PRIMARY_TIMEOUT_SECONDS:-900}"
adjoint_timeout_seconds="${VALIDATION_ADJOINT_TIMEOUT_SECONDS:-3600}"
timeout_kill_after_seconds="${VALIDATION_TIMEOUT_KILL_AFTER_SECONDS:-30}"
optimizer_pre_solver_timeout_seconds="${OPTIMIZER_PRE_SOLVER_TIMEOUT_SECONDS:-300}"
optimizer_idle_timeout_seconds="${OPTIMIZER_IDLE_TIMEOUT_SECONDS:-1200}"
optimizer_watchdog_kill_after_seconds="${OPTIMIZER_WATCHDOG_KILL_AFTER_SECONDS:-30}"
default_fairness_reference_dir="$case_dir/reference/analytic_cad"
fairness_reference_root="${PROFILE_FAIRNESS_ROOT_DIR:-$default_fairness_reference_dir}"
if [[ "${ENABLE_STALL_SLOPE_CONSTRAINT:-1}" == "1" ]]; then
    optimizer_field_scenario="stall_probe"
else
    optimizer_field_scenario="high_lift"
fi

if [[ "$start_mode" != "analytic" && "$start_mode" != "current" ]]; then
    echo "JOINT_START_MODE must be analytic or current; got $start_mode" >&2
    exit 2
fi
for backend_name in exploration_mesh_backend validation_mesh_backend; do
    backend_value="${!backend_name}"
    if [[ "$backend_value" != "snappy" && "$backend_value" != "body_fitted_full_quad" \
          && "$backend_value" != "mantle" ]]; then
        echo "$backend_name must be snappy, body_fitted_full_quad or mantle; got $backend_value" >&2
        exit 2
    fi
done
if [[ -n "$audit_mesh_backend" ]] && \
   [[ "$audit_mesh_backend" != "snappy" && "$audit_mesh_backend" != "body_fitted_full_quad" \
      && "$audit_mesh_backend" != "mantle" ]]; then
    echo "AUDIT_MESH_BACKEND must be empty, snappy, body_fitted_full_quad or mantle; got $audit_mesh_backend" >&2
    exit 2
fi
if [[ ! "$audit_mesh_interval" =~ ^[1-9][0-9]*$ ]]; then
    echo "AUDIT_MESH_INTERVAL must be a positive integer; got $audit_mesh_interval" >&2
    exit 2
fi

for value_name in n_procs max_cycles required_stagnant_cycles required_fairness_stagnant_cycles lift_stop_window lift_stop_required_windows lift_stop_min_major remesh_max_major; do
    value="${!value_name}"
    if [[ ! "$value" =~ ^[1-9][0-9]*$ ]]; then
        echo "$value_name must be a positive integer; got $value" >&2
        exit 2
    fi
done
if [[ ! "$mesh_violation_patience" =~ ^[0-9]+$ ]]; then
    echo "mesh_violation_patience must be a non-negative integer; got $mesh_violation_patience" >&2
    exit 2
fi
for timeout_name in \
    decompose_timeout_seconds model_timeout_seconds primary_timeout_seconds \
    adjoint_timeout_seconds timeout_kill_after_seconds \
    optimizer_pre_solver_timeout_seconds optimizer_idle_timeout_seconds \
    optimizer_watchdog_kill_after_seconds; do
    timeout_value="${!timeout_name}"
    if [[ ! "$timeout_value" =~ ^[1-9][0-9]*$ ]]; then
        echo "$timeout_name must be a positive integer; got $timeout_value" >&2
        exit 2
    fi
done
if (( n_procs > available_procs )); then
    echo "N_PROCS=$n_procs exceeds the $available_procs visible CPUs." >&2
    exit 2
fi
if [[ ! "$mpi_bind_to_cores" =~ ^[01]$ ]]; then
    echo "MPI_BIND_TO_CORES must be 0 or 1; got $mpi_bind_to_cores." >&2
    exit 2
fi
workflow_step check-fairness-controls "$profile_max_curvature_variation_ratio" "$fairness_boundary_fraction" >/dev/null
workflow_step check-trust-controls \
    "$trust_main" "$trust_main_min" "$trust_main_max" \
    "$trust_flap" "$trust_flap_min" "$trust_flap_max" \
    "$trust_aoa" "$trust_aoa_min" "$trust_aoa_max" \
    "$trust_rotation" "$trust_rotation_min" "$trust_rotation_max" \
    "$trust_translation" "$trust_translation_min" "$trust_translation_max" \
    "$trust_shrink_factor" "$trust_expand_factor" \
    "$trust_accept_ratio" "$trust_expand_ratio" >/dev/null
workflow_step check-mesh-violation-limit "$mesh_violation_relative_limit" >/dev/null

run_id="${start_mode}_joint_run_$(date -u +%Y%m%dT%H%M%SZ)"
run_dir="stages/$run_id"
initial_dir="$run_dir/00_initial"
mkdir -p "$initial_dir" logs
printf '%s\n' "$run_dir" > logs/staged_run_dir
# Monitor files describe only the active lineage. Leaving them in place during
# continuation setup makes status.sh report the interrupted run until cycle 1
# reaches its optimizer cleanup.
rm -f logs/lift_convergence.json logs/lift_convergence_stop.json
rm -f logs/optimizer_watchdog.json logs/optimizer_watchdog_stop.json
rm -f logs/planned_optimizer_exit.json

# Cumulative fairness is always measured against the original analytic CAD,
# never against the already-deformed geometry at the start of a continuation.
if [[ ! -f "$fairness_reference_root/main.dat" ]] || \
   [[ ! -f "$fairness_reference_root/flap.dat" ]]; then
    if [[ "$(readlink -m "$fairness_reference_root")" != \
          "$(readlink -m "$default_fairness_reference_dir")" ]]; then
        echo "The configured root fairness reference is incomplete: $fairness_reference_root" >&2
        exit 3
    fi
    python post/create_analytic_fairness_reference.py \
        --output-dir "$fairness_reference_root" >/dev/null
fi
run_fairness_reference_dir="$initial_dir/fairness_reference/cad"
mkdir -p "$run_fairness_reference_dir"
cp "$fairness_reference_root/main.dat" "$fairness_reference_root/flap.dat" \
    "$run_fairness_reference_dir/"
[[ ! -f "$fairness_reference_root/reference.json" ]] || \
    cp "$fairness_reference_root/reference.json" "$run_fairness_reference_dir/"

current_phase="initializing iterative joint optimization"
ffd_watcher_pid=""
lift_watcher_pid=""
optimizer_watchdog_pid=""
stop_ffd_watcher() {
    if [[ -n "${ffd_watcher_pid:-}" ]] && kill -0 "$ffd_watcher_pid" 2>/dev/null; then
        kill -TERM "$ffd_watcher_pid" 2>/dev/null || true
        wait "$ffd_watcher_pid" 2>/dev/null || true
    fi
    ffd_watcher_pid=""
}
stop_lift_watcher() {
    if [[ -n "${lift_watcher_pid:-}" ]] && kill -0 "$lift_watcher_pid" 2>/dev/null; then
        kill -TERM "$lift_watcher_pid" 2>/dev/null || true
        wait "$lift_watcher_pid" 2>/dev/null || true
    fi
    lift_watcher_pid=""
}
stop_optimizer_watchdog() {
    if [[ -n "${optimizer_watchdog_pid:-}" ]] && kill -0 "$optimizer_watchdog_pid" 2>/dev/null; then
        kill -TERM "$optimizer_watchdog_pid" 2>/dev/null || true
        wait "$optimizer_watchdog_pid" 2>/dev/null || true
    fi
    optimizer_watchdog_pid=""
}
record_exit_status() {
    exit_code="$?"
    stop_ffd_watcher
    stop_lift_watcher
    stop_optimizer_watchdog
    if (( exit_code != 0 )); then
        printf 'failed during %s (exit code %d)\n' "$current_phase" "$exit_code" > logs/staged_status.txt
    fi
}
trap record_exit_status EXIT

set_status() {
    current_phase="$1"
    printf '%s\n' "$1" > logs/staged_status.txt
    echo
    echo "ITERATIVE JOINT WORKFLOW: $1"
}

clean_processors() {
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
}

run_mpi() {
    task_name=""
    previous_arg=""
    for current_arg in "$@"; do
        if [[ "$previous_arg" == "-task" ]]; then
            task_name="$current_arg"
            break
        fi
        previous_arg="$current_arg"
    done
    case "$task_name" in
        run_primary) task_timeout_seconds="$primary_timeout_seconds" ;;
        run_model) task_timeout_seconds="$model_timeout_seconds" ;;
        compute_validation_adjoint) task_timeout_seconds="$adjoint_timeout_seconds" ;;
        *) task_timeout_seconds="0" ;;
    esac
    clean_processors
    case "$task_name" in
        run_primary) rm -f logs/primary_state.json ;;
        run_model) rm -f logs/baseline.json ;;
    esac
    foamDictionary system/decomposeParDict -entry numberOfSubdomains -set "$n_procs" >/dev/null
    timeout --signal=TERM --kill-after="${timeout_kill_after_seconds}s" \
        "${decompose_timeout_seconds}s" decomposePar -force \
        >"logs/decompose_${task_name:-mpi}.log" 2>&1
    if [[ "$mpi_bind_to_cores" == "1" ]]; then
        mpi_command=(mpirun --bind-to core --map-by core -np "$n_procs" python runScript.py "$@")
    else
        mpi_command=(mpirun --use-hwthread-cpus --bind-to none -np "$n_procs" python runScript.py "$@")
    fi
    if (( task_timeout_seconds > 0 )); then
        timeout --signal=TERM --kill-after="${timeout_kill_after_seconds}s" \
            "${task_timeout_seconds}s" "${mpi_command[@]}" </dev/null
    else
        "${mpi_command[@]}" </dev/null
    fi
}

run_joint_mpi() {
    AOA_LOWER="$aoa_lower" AOA_UPPER="$aoa_upper" \
        FLAP_DEFLECTION_MIN="$flap_lower" FLAP_DEFLECTION_MAX="$flap_upper" \
        MAIN_SHAPE_BOUND="$trust_main" FLAP_SHAPE_BOUND="$trust_flap" \
        LOCAL_AOA_TRUST_DEG="$trust_aoa" \
        LOCAL_FLAP_ROTATION_TRUST_DEG="$trust_rotation" \
        LOCAL_FLAP_TRANSLATION_TRUST_M="$trust_translation" \
        OPT_MAIN_SEPARATION_LIMIT="$main_optimizer_separation_limit" \
        OPT_FLAP_SEPARATION_LIMIT="$flap_optimizer_separation_limit" \
        PROFILE_MAX_CURVATURE_VARIATION_RATIO="$profile_max_curvature_variation_ratio" \
        PROFILE_FAIRNESS_REFERENCE_DIR="$run_fairness_reference_dir" \
        run_mpi "$@"
}

promote_latest_parallel_solution() {
    [[ -d processor0 ]] || return 0
    mapfile -t solution_times < <(
        find processor0 -mindepth 1 -maxdepth 1 -type d -printf '%f\n' |
            awk '/^[0-9]+([.][0-9]+)?$/ && $1 > 0' |
            sort -g
    )
    (( ${#solution_times[@]} > 0 )) || return 0
    latest_time="${solution_times[-1]}"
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
    if [[ -d logs/body_fitted_mesh_current ]]; then
        rm -rf -- "$destination/mesh_artifacts"
        mkdir -p "$destination/mesh_artifacts"
        cp logs/body_fitted_mesh_current/mesh_preview.png \
            logs/body_fitted_mesh_current/mesh_summary.json \
            logs/body_fitted_mesh_current/generator_metadata.json \
            logs/body_fitted_mesh_current/body_fitted_merge_metadata.json \
            logs/body_fitted_mesh_current/extrusion_metadata.json \
            "$destination/mesh_artifacts/"
    fi
}

current_aoa() {
    python -c 'import json; print(json.load(open("cad/geometry.json"))["operating_aoa_deg"])'
}

capture_and_validate_primary() {
    expected_result="$1"
    output_dir="$2"
    promote_fresh_combined="${3:-0}"
    mkdir -p "$output_dir"
    # Start from the authoritative root state. run_joint_mpi removes any
    # decomposition left by an earlier process before solving. Attempting to
    # reconstruct such stale processor meshes can crash reconstructPar after
    # a completed remesh run, and is unnecessary for a primary-only recapture.
    if [[ "$promote_fresh_combined" == "1" ]]; then
        promote_latest_parallel_solution
    fi
    primary_status=0
    set +e
    PRIMAL_MODE=strict OPT_STAGE=joint BASELINE_AOA="$(current_aoa)" \
        run_joint_mpi -task run_primary 2>&1 | tee "$output_dir/primary.log"
    primary_status="${PIPESTATUS[0]}"
    set -e
    if [[ ! -f logs/primary_state.json ]]; then
        echo "The primary-only high-lift state capture failed." >&2
        return 1
    fi
    if (( primary_status != 0 )); then
        echo "WARNING: run_primary exited with status $primary_status after writing its result; validating the result and reconstructed fields before deciding." >&2
    fi
    cp logs/primary_state.json "$output_dir/primary.json"
    if [[ ! -d processor0 ]] || ! find processor0 -mindepth 1 -maxdepth 1 \
        -type d -printf '%f\n' | awk '/^[0-9]+([.][0-9]+)?$/ && $1 > 0 {found=1} END {exit !found}'; then
        echo "The primary-only solve did not leave a reconstructable parallel solution." >&2
        return 1
    fi
    promote_latest_parallel_solution || return 1
    rm -rf -- "$output_dir/case_state"
    mkdir -p "$output_dir/case_state"
    cp -a constant/polyMesh "$output_dir/case_state/polyMesh"
    cp -a 0 "$output_dir/case_state/0"
    primary_u="$output_dir/case_state/0/U"
    [[ -f "$primary_u" ]] || primary_u="$output_dir/case_state/0/U.gz"
    python post/validate_primary_capture.py \
        --combined-result "$expected_result" \
        --primary-result "$output_dir/primary.json" \
        --field "$primary_u" \
        --cl-tolerance "$primary_capture_cl_tolerance" \
        --angle-tolerance-deg "$primary_capture_angle_tolerance" \
        --output "$output_dir/primary_capture.json" >/dev/null
    workflow_step record-primary-exit-status "$output_dir/primary_capture.json" "$primary_status"
}

workflow_fingerprint() {
    {
        sha256sum cad/main.dat cad/flap.dat cad/geometry.json FFD/twoElementFFD.xyz
        sha256sum "$run_fairness_reference_dir/main.dat" \
            "$run_fairness_reference_dir/flap.dat"
        printf '%s\n' "$aoa_upper" "$flap_upper" "$main_optimizer_separation_limit" \
            "$flap_optimizer_separation_limit" "$remesh_max_major" "$remesh_lift_gain" \
            "$mesh_violation_patience" "$mesh_violation_relative_limit" \
            "$profile_max_curvature_variation_ratio" "$fairness_boundary_fraction" \
            "$trust_main" "$trust_flap" "$trust_aoa" "$trust_rotation" \
            "$trust_translation" "$exploration_mesh_backend" \
            "$validation_mesh_backend" "$audit_mesh_backend" \
            "$audit_mesh_interval"
        # Mantle settings enter only Mantle runs, so snappy fingerprints are unchanged.
        if [[ " $exploration_mesh_backend $validation_mesh_backend $audit_mesh_backend " == *" mantle "* ]]; then
            printf 'mantle %s %s %s\n' "${MANTLE_REFINEMENT_OFFSET:-0}" "${MESH_DOMAIN_HALF:-100}" \
                "${MANTLE_GRADE:-}"
        fi
    } | sha256sum | awk '{print $1}'
}

if [[ "$start_mode" == "current" ]]; then
    if [[ ! -f logs/validated_result.json ]]; then
        echo "Current continuation requires logs/validated_result.json." >&2
        exit 3
    fi
    set_status "capturing the exact primary high-lift state for continuation"
    capture_and_validate_primary logs/validated_result.json \
        "$initial_dir/pre_restart/primary_state_capture"
    set_status "archiving the previous result before the continuation restart"
    archive_case_definition "$initial_dir/pre_restart"
    mkdir -p "$initial_dir/pre_restart/case_state"
    cp -a constant/polyMesh "$initial_dir/pre_restart/case_state/polyMesh"
    cp -a 0 "$initial_dir/pre_restart/case_state/0"
    mkdir -p "$initial_dir/pre_restart/branch_source/constant"
    cp -a constant/polyMesh "$initial_dir/pre_restart/branch_source/constant/polyMesh"
    cp -a 0 "$initial_dir/pre_restart/branch_source/0"
    cp -a system "$initial_dir/pre_restart/branch_source/system"
    [[ ! -f OptView.hst ]] || cp OptView.hst "$initial_dir/pre_restart/OptView.hst"
    [[ ! -f opt_Uno.txt ]] || cp opt_Uno.txt "$initial_dir/pre_restart/opt_Uno.txt"
    [[ ! -f logs/validated_result.json ]] || \
        cp logs/validated_result.json "$initial_dir/pre_restart/validated_result.json"
else
    set_status "discarding prior working state for an independent analytic restart"
fi
rm -f logs/validated_result.json

if [[ "$start_mode" == "current" ]]; then
    set_status "remeshing the current validated CAD for the expanded search"
    MESH_BACKEND="$exploration_mesh_backend" \
        MESH_GEOMETRY_MODE=preserve ./mesh/generate_mesh.sh
    if ! mapFields "$initial_dir/pre_restart/branch_source" \
        -sourceTime 0 -mapMethod cellPointInterpolate -noFunctionObjects \
        > "$initial_dir/branch_map.log" 2>&1; then
        echo "Failed to map the validated continuation state onto the initial remesh." >&2
        exit 3
    fi
else
    set_status "generating the original analytic NACA CAD and mesh"
    MESH_BACKEND="$exploration_mesh_backend" ./mesh/generate_mesh.sh
    python cad/generate_geometry.py --preserve-profiles --operating-aoa "$start_aoa" \
        > logs/cad.log 2>&1
fi
cp logs/mesh.log "$initial_dir/mesh.log"
archive_case_definition "$initial_dir/base"

previous_lift=""
stagnant_cycles=0
fairness_stagnant_cycles=0
completed_cycles=0
termination_reason=""
printf 'cycle,validated_cl,improvement,main_separation,flap_separation,main_bound_m,flap_bound_m,aoa_max_deg,flap_max_deg,envelope_expanded,selected_iteration,optimizer_main_separation_limit,optimizer_flap_separation_limit,guard_tightened,validation_mismatch,trust_aoa_deg,trust_rotation_deg,trust_translation_m,trust_decision,model_agreement_ratio,fairness_limited,max_fairness_ratio,fairness_rejections\n' \
    > "$run_dir/convergence.csv"

for (( cycle=1; cycle<=max_cycles; cycle++ )); do
    cycle_dir="$run_dir/$(printf '%02d_joint' "$cycle")"
    base_dir="$cycle_dir/base"
    validation_dir="$cycle_dir/remesh_validation"
    mkdir -p "$cycle_dir"
    if (( cycle > 1 )) && [[ "$exploration_mesh_backend" != "$validation_mesh_backend" ]]; then
        exploration_seed="$cycle_dir/exploration_mesh_seed"
        rm -rf -- "$exploration_seed"
        mkdir -p "$exploration_seed/constant"
        cp -a constant/polyMesh "$exploration_seed/constant/polyMesh"
        cp -a 0 "$exploration_seed/0"
        cp -a system "$exploration_seed/system"
        MESH_BACKEND="$exploration_mesh_backend" \
            MESH_GEOMETRY_MODE=preserve ./mesh/generate_mesh.sh
        if ! mapFields "$exploration_seed" -sourceTime 0 \
            -mapMethod cellPointInterpolate -noFunctionObjects \
            > "$cycle_dir/exploration_branch_map.log" 2>&1; then
            echo "Failed to map the validated body-fitted state onto the exploration mesh." >&2
            exit 3
        fi
    fi
    archive_case_definition "$base_dir"
    base_aoa="$(current_aoa)"
    # Remeshing recentres the FFD variables, but the larger local search
    # envelope remains available on every cycle. Cumulative physical
    # thickness/volume bounds in runScript.py prevent unbounded drift.
    main_bound="$trust_main"
    flap_bound="$trust_flap"
    cycle_trust_aoa="$trust_aoa"
    cycle_trust_rotation="$trust_rotation"
    cycle_trust_translation="$trust_translation"
    cycle_main_optimizer_separation_limit="$main_optimizer_separation_limit"
    cycle_flap_optimizer_separation_limit="$flap_optimizer_separation_limit"
    cycle_fingerprint="$(workflow_fingerprint)"

    rm -f OptView.hst opt_Uno.txt logs/optimization_shapes.json
    rm -f logs/lift_convergence.json logs/lift_convergence_stop.json
    rm -f logs/optimizer_watchdog.json logs/optimizer_watchdog_stop.json
    rm -f logs/planned_optimizer_exit.json
    mkdir -p logs/optimizer_pids
    rm -f logs/optimizer_pids/rank_[0-9]*.pid
    rm -f deformedFFDs_[0-9]*.dat deformedFFDs_[0-9]*.xyz
    set_status "cycle $cycle/$max_cycles: joint baseline at AOA $base_aoa deg"
    if (( cycle == 1 )) && [[ "$start_mode" != "current" ]]; then
        PRIMAL_MODE=cold OPT_STAGE=joint BASELINE_AOA="$base_aoa" \
            run_joint_mpi -task run_model
        cp logs/baseline.json "$cycle_dir/baseline_cold.json"
        promote_latest_parallel_solution
    fi
    # The cold pass initializes a brand-new mesh but is not an authoritative
    # lift reference near stall. Always converge the baseline to the same
    # primal stopping policy used by candidate validation and the optimizer.
    PRIMAL_MODE=strict OPT_STAGE=joint BASELINE_AOA="$base_aoa" \
        run_joint_mpi -task run_model
    cp logs/baseline.json "$cycle_dir/baseline.json"
    baseline_lift="$(python -c 'import json,sys; print(json.load(open(sys.argv[1]))["CL"])' "$cycle_dir/baseline.json")"
    capture_and_validate_primary "$cycle_dir/baseline.json" \
        "$cycle_dir/baseline_primary_state" 1

    set_status "cycle $cycle/$max_cycles: jointly optimizing shape, AOA, flap angle, and translation"
    mkdir -p "$cycle_dir/ffd_snapshots"
    python post/export_ffd_history.py \
        --history OptView.hst \
        --output-dir "$cycle_dir/ffd_snapshots" \
        --watch --poll-seconds 10 --exit-on-history-replaced \
        > "$cycle_dir/ffd_snapshots/watcher.log" 2>&1 &
    ffd_watcher_pid="$!"
    python post/watch_lift_convergence.py \
        --history OptView.hst \
        --pid-dir logs/optimizer_pids \
        --state-file logs/lift_convergence.json \
        --stop-file logs/lift_convergence_stop.json \
        --optimizer-log opt_Uno.txt \
        --window "$lift_stop_window" \
        --range-tol "$lift_stop_range_tol" \
        --improvement-tol "$lift_stop_improvement_tol" \
        --feasibility-tol "$lift_stop_feasibility_tol" \
        --required-windows "$lift_stop_required_windows" \
        --min-major "$lift_stop_min_major" \
        --remesh-max-major "$remesh_max_major" \
        --remesh-lift-gain "$remesh_lift_gain" \
        --reference-lift "$baseline_lift" \
        --mesh-violation-patience "$mesh_violation_patience" \
        --mesh-violation-relative-limit "$mesh_violation_relative_limit" \
        --expected-pids "$n_procs" \
        --termination-mode terminate \
        --kill-after "$optimizer_watchdog_kill_after_seconds" \
        --poll-seconds 10 \
        > "$cycle_dir/lift_convergence_watcher.log" 2>&1 &
    lift_watcher_pid="$!"
    python post/watch_optimizer_progress.py \
        --log logs/pipeline.log \
        --history OptView.hst \
        --pid-dir logs/optimizer_pids \
        --state-file logs/optimizer_watchdog.json \
        --stop-file logs/optimizer_watchdog_stop.json \
        --expected-pids "$n_procs" \
        --pre-solver-timeout "$optimizer_pre_solver_timeout_seconds" \
        --idle-timeout "$optimizer_idle_timeout_seconds" \
        --kill-after "$optimizer_watchdog_kill_after_seconds" \
        --poll-seconds 5 \
        > "$cycle_dir/optimizer_watchdog.log" 2>&1 &
    optimizer_watchdog_pid="$!"
    set +e
    OPT_STAGE=joint BASELINE_AOA="$base_aoa" \
        run_joint_mpi -task run_driver -optimizer Uno
    optimizer_status="$?"
    set -e
    stop_ffd_watcher
    stop_lift_watcher
    stop_optimizer_watchdog
    if (( optimizer_status != 0 )); then
        if python post/check_planned_optimizer_exit.py \
            --lift-stop logs/lift_convergence_stop.json \
            --watchdog-stop logs/optimizer_watchdog_stop.json \
            --output logs/planned_optimizer_exit.json >/dev/null
        then
            echo "WARNING: optimizer ended at a verified workflow checkpoint; continuing with completed candidates." >&2
            cp logs/planned_optimizer_exit.json "$cycle_dir/planned_optimizer_exit.json"
        else
            echo "Joint optimizer failed with exit code $optimizer_status without a verified checkpoint." >&2
            exit "$optimizer_status"
        fi
    fi
    python post/watch_lift_convergence.py \
        --history OptView.hst \
        --state-file logs/lift_convergence.json \
        --stop-file logs/lift_convergence_stop.json \
        --optimizer-log opt_Uno.txt \
        --window "$lift_stop_window" \
        --range-tol "$lift_stop_range_tol" \
        --improvement-tol "$lift_stop_improvement_tol" \
        --feasibility-tol "$lift_stop_feasibility_tol" \
        --required-windows "$lift_stop_required_windows" \
        --min-major "$lift_stop_min_major" \
        --remesh-max-major "$remesh_max_major" \
        --remesh-lift-gain "$remesh_lift_gain" \
        --reference-lift "$baseline_lift" \
        --mesh-violation-patience "$mesh_violation_patience" \
        --mesh-violation-relative-limit "$mesh_violation_relative_limit" \
        --analyze-only >/dev/null
    python post/export_ffd_history.py \
        --history OptView.hst --output-dir "$cycle_dir/ffd_snapshots" \
        >> "$cycle_dir/ffd_snapshots/watcher.log" 2>&1
    # DAFoam stores the exact primal fields used by accepted total-derivative
    # evaluations in fractional processor times.  Preserve them before robust
    # validation cleans the decomposition for its fresh meshes.
    if ! python post/archive_accepted_fields.py \
        --history OptView.hst \
        --output-dir "$cycle_dir/accepted_field_states" \
        --field-scenario "$optimizer_field_scenario" \
        > "$cycle_dir/accepted_field_archive.log" 2>&1; then
        echo "WARNING: one or more accepted optimizer U fields could not be archived; see $cycle_dir/accepted_field_archive.log" >&2
    fi
    mkdir -p "$cycle_dir/native_ffd_snapshots"
    for native_ffd in deformedFFDs_[0-9]*.dat deformedFFDs_[0-9]*.xyz; do
        [[ -f "$native_ffd" ]] || continue
        mv "$native_ffd" "$cycle_dir/native_ffd_snapshots/"
    done
    cp OptView.hst "$cycle_dir/OptView.hst"
    cp opt_Uno.txt "$cycle_dir/opt_Uno.txt"
    for convergence_artifact in \
        logs/lift_convergence.json \
        logs/lift_convergence_stop.json \
        logs/optimizer_watchdog.json \
        logs/optimizer_watchdog_stop.json \
        logs/planned_optimizer_exit.json \
        logs/optimizer_settings.json; do
        [[ -f "$convergence_artifact" ]] || continue
        cp "$convergence_artifact" "$cycle_dir/"
    done

    set_status "cycle $cycle/$max_cycles: remeshing and comparing reproducible candidates"
    MESH_BACKEND="$validation_mesh_backend" \
        AOA_LOWER="$aoa_lower" AOA_UPPER="$aoa_upper" \
        FLAP_DEFLECTION_MIN="$flap_lower" FLAP_DEFLECTION_MAX="$flap_upper" \
        VALIDATION_MAX_CANDIDATES="${VALIDATION_MAX_CANDIDATES:-20}" \
        VALIDATION_BASE_DIR="$base_dir" \
        VALIDATION_HISTORY="$cycle_dir/OptView.hst" \
        VALIDATION_BASELINE_JSON="$cycle_dir/baseline.json" \
        VALIDATION_OUTPUT_DIR="$validation_dir" \
        PROFILE_FAIRNESS_REFERENCE_DIR="$run_fairness_reference_dir" \
        PROFILE_MAX_CURVATURE_VARIATION_RATIO="$profile_max_curvature_variation_ratio" \
        ./robust_validation_workflow.sh "$run_dir"

    validated_lift="$(workflow_step json-field "$validation_dir/validation.json" validated_cl)"
    selected_iteration="$(workflow_step json-field "$validation_dir/validation.json" candidate_iteration)"
    selected_candidate_dir="$(workflow_step json-field "$validation_dir/validation.json" selected_candidate_dir)"
    if [[ -n "$audit_mesh_backend" ]] && (( cycle % audit_mesh_interval == 0 )); then
        set_status "cycle $cycle/$max_cycles: non-vetoing $audit_mesh_backend cross-mesh audit"
        if ! AUDIT_MESH_BACKEND="$audit_mesh_backend" \
            ./cross_mesh_audit.sh "$selected_candidate_dir" "$cycle_dir/mesh_audit"; then
            echo "WARNING: the $audit_mesh_backend audit did not converge; the validated $validation_mesh_backend search branch remains authoritative." >&2
        fi
        set_status "cycle $cycle/$max_cycles: processing validated search result"
    fi
    python post/analyze_fairness_limit.py \
        --candidate-dir "$validation_dir/candidates" \
        --selected-regularity "$selected_candidate_dir/profile_regularity.json" \
        --limit "$profile_max_curvature_variation_ratio" \
        --boundary-fraction "$fairness_boundary_fraction" \
        --output "$cycle_dir/fairness_limit.json" >/dev/null
    read -r fairness_limited maximum_fairness_ratio fairness_rejections < <(
        workflow_step fairness-limit-summary "$cycle_dir/fairness_limit.json")
    validated_separation="$(workflow_step validated-separation "$validation_dir/validation.json")"
    read -r validated_main_separation validated_flap_separation <<< "$validated_separation"
    guard_tightened=0
    validation_mismatch=0
    workflow_step write-separation-guard "$cycle_dir/separation_guard.json" \
        "$main_optimizer_separation_limit" "$flap_optimizer_separation_limit"
    read -r trust_decision model_agreement_ratio \
        trust_main trust_flap trust_aoa trust_rotation trust_translation < <(
        workflow_step update-trust-windows \
            "$validation_dir/model_agreement.json" \
            "$trust_main" "$trust_main_min" "$trust_main_max" \
            "$trust_flap" "$trust_flap_min" "$trust_flap_max" \
            "$trust_aoa" "$trust_aoa_min" "$trust_aoa_max" \
            "$trust_rotation" "$trust_rotation_min" "$trust_rotation_max" \
            "$trust_translation" "$trust_translation_min" "$trust_translation_max" \
            "$trust_shrink_factor" "$trust_expand_factor")
    if [[ "$trust_decision" == "shrink" ]]; then
        validation_mismatch=1
    fi
    shape_window_report="$(python post/check_shape_window.py \
        --history "$cycle_dir/OptView.hst" --iteration "$selected_iteration")"
    shape_window_active="$(workflow_step json-text-int "$shape_window_report" shape_window_active)"
    printf '%s\n' "$shape_window_report" > "$cycle_dir/shape_window.json"
    envelope_report="$(python post/expand_design_envelope.py \
        --metadata cad/geometry.json \
        --aoa-max "$aoa_upper" --aoa-hard-max "$aoa_hard_upper" \
        --aoa-step "$aoa_expansion_step" \
        --flap-max "$flap_upper" --flap-hard-max "$flap_hard_upper" \
        --flap-step "$flap_expansion_step")"
    printf '%s\n' "$envelope_report" > "$cycle_dir/design_envelope.json"
    envelope_expanded="$(workflow_step json-text-int "$envelope_report" envelope_expanded)"
    next_aoa_upper="$(workflow_step json-text-field "$envelope_report" aoa_max)"
    next_flap_upper="$(workflow_step json-text-field "$envelope_report" flap_max)"
    improvement="$(workflow_step cycle-improvement "$previous_lift" "$validated_lift")"
    printf '%d,%.12g,%s,%s,%s,%.12g,%.12g,%.12g,%.12g,%s,%s,%.12g,%.12g,%s,%s,%.12g,%.12g,%.12g,%s,%s,%s,%s,%s\n' \
        "$cycle" "$validated_lift" "$improvement" \
        "$validated_main_separation" "$validated_flap_separation" \
        "$main_bound" "$flap_bound" \
        "$aoa_upper" "$flap_upper" "$envelope_expanded" "$selected_iteration" \
        "$cycle_main_optimizer_separation_limit" \
        "$cycle_flap_optimizer_separation_limit" \
        "$guard_tightened" "$validation_mismatch" \
        "$cycle_trust_aoa" "$cycle_trust_rotation" \
        "$cycle_trust_translation" "$trust_decision" "$model_agreement_ratio" \
        "$fairness_limited" "$maximum_fairness_ratio" "$fairness_rejections" \
        >> "$run_dir/convergence.csv"
    completed_cycles="$cycle"

    if [[ -n "$previous_lift" ]]; then
        insignificant="$(workflow_step below-tolerance "$improvement" "$lift_tolerance")"
        # Ordinary stagnation still requires agreement between the deformed
        # and fresh meshes. A fairness-bound cycle is different: the optimizer
        # and recovery have explicitly explored the blocked direction, so a
        # small reproducible gain counts toward constrained convergence even
        # when the trust model elects to shrink.
        if [[ "$insignificant" == "1" && "$shape_window_active" == "0" && "$envelope_expanded" == "0" && "$validation_mismatch" == "0" ]]; then
            (( stagnant_cycles += 1 ))
        else
            stagnant_cycles=0
        fi
        if [[ "$insignificant" == "1" && "$fairness_limited" == "1" && "$envelope_expanded" == "0" ]]; then
            (( fairness_stagnant_cycles += 1 ))
        else
            fairness_stagnant_cycles=0
        fi
    fi
    previous_lift="$validated_lift"
    aoa_upper="$next_aoa_upper"
    flap_upper="$next_flap_upper"
    next_fingerprint="$(workflow_fingerprint)"

    if [[ "$next_fingerprint" == "$cycle_fingerprint" ]]; then
        termination_reason="search_exhausted"
        break
    fi

    if (( fairness_stagnant_cycles >= required_fairness_stagnant_cycles )); then
        termination_reason="fairness_constrained"
        break
    fi

    if (( stagnant_cycles >= required_stagnant_cycles )); then
        termination_reason="unconstrained_stagnation"
        break
    fi
done

if [[ "$termination_reason" == "fairness_constrained" ]]; then
    set_status "completed: fairness-constrained maximum lift $previous_lift after $completed_cycles remesh cycles"
elif [[ "$termination_reason" == "unconstrained_stagnation" ]]; then
    set_status "completed: validated joint maximum lift $previous_lift after $completed_cycles remesh cycles"
elif [[ "$termination_reason" == "search_exhausted" ]]; then
    set_status "completed: validated search exhausted at lift $previous_lift after $completed_cycles remesh cycles"
elif (( completed_cycles == max_cycles )); then
    set_status "completed $max_cycles joint remesh cycles at the safety cap"
else
    set_status "completed: validated joint maximum lift $previous_lift"
fi
trap - EXIT
echo "Iterative joint optimization artifacts: $run_dir"
echo "Convergence history: $run_dir/convergence.csv"
