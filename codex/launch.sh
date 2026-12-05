#!/usr/bin/env bash
set -euo pipefail

case_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
stage="${1:-all}"
image="${DAFOAM_IMAGE:-dafoam/opt-packages:v5.1.0-geograd-stallguard}"
container_name="${DAFOAM_CONTAINER_NAME:-dafoam-two-element-maxlift}"
available_procs="$(nproc)"
n_procs="${N_PROCS:-$available_procs}"
shm_size="${DAFOAM_SHM_SIZE:-8g}"
resource_args=()
if [[ -n "${DAFOAM_MEMORY_LIMIT:-}" ]]; then
    resource_args+=(--memory "$DAFOAM_MEMORY_LIMIT"
        --memory-swap "${DAFOAM_MEMORY_SWAP_LIMIT:-$DAFOAM_MEMORY_LIMIT}")
elif [[ -n "${DAFOAM_MEMORY_SWAP_LIMIT:-}" ]]; then
    echo "DAFOAM_MEMORY_SWAP_LIMIT requires DAFOAM_MEMORY_LIMIT." >&2
    exit 2
fi

case "$stage" in
    mesh|setup|geometry|primal|totals|check|optimize|validate-best|staged|staged-fresh|joint-remesh-fresh|joint-remesh-continue|joint-remesh-recover|joint-validation-recover|staged-resume|tune-resume|all) ;;
    *) echo "Unknown stage '$stage'." >&2; exit 2 ;;
esac
if [[ ! "$n_procs" =~ ^[1-9][0-9]*$ ]] || (( n_procs > available_procs )); then
    echo "N_PROCS=$n_procs must be an integer between 1 and $available_procs." >&2
    exit 2
fi

if [[ "$stage" == "joint-remesh-continue" ]]; then
    default_joint_start_mode="current"
else
    default_joint_start_mode="analytic"
fi
joint_start_mode="${JOINT_START_MODE:-$default_joint_start_mode}"

if ! docker image inspect "$image" >/dev/null 2>&1; then
    echo "Required Docker image '$image' is not installed." >&2
    exit 3
fi

dafoam_gid="$(docker run --rm "$image" getent group dafoamuser | awk -F: '{print $3}')"
if [[ ! "$dafoam_gid" =~ ^[0-9]+$ ]]; then
    echo "Could not resolve the dafoamuser group in '$image'." >&2
    exit 3
fi

if docker container inspect "$container_name" >/dev/null 2>&1; then
    state="$(docker inspect --format '{{.State.Status}}' "$container_name")"
    if [[ "$state" == "running" ]]; then
        echo "Container '$container_name' is already running." >&2
        exit 4
    fi
    echo "Removing previous '$state' container '$container_name'."
    docker rm "$container_name" >/dev/null
fi

mkdir -p "$case_dir/logs"
log_file="$case_dir/logs/pipeline.log"
id_file="$case_dir/logs/container.id"
: > "$log_file"

container_id="$(docker run -d \
    --name "$container_name" \
    "${resource_args[@]}" \
    --shm-size "$shm_size" \
    --user "$(id -u):$(id -g)" \
    --group-add "$dafoam_gid" \
    --env HOME=/home/dafoamuser \
    --env MPLCONFIGDIR=/tmp/matplotlib \
    --env OMP_NUM_THREADS=1 \
    --env OPENBLAS_NUM_THREADS=1 \
    --env MKL_NUM_THREADS=1 \
    --env NUMEXPR_NUM_THREADS=1 \
    --env TF_NUM_INTRAOP_THREADS=1 \
    --env TF_NUM_INTEROP_THREADS=1 \
    --env MALLOC_ARENA_MAX=2 \
    --volume "$case_dir:/work" \
    --workdir /work \
    --env "N_PROCS=$n_procs" \
    --env "MPI_BIND_TO_CORES=${MPI_BIND_TO_CORES:-0}" \
    --env "MESH_BACKEND=${MESH_BACKEND:-snappy}" \
    --env "EXPLORATION_MESH_BACKEND=${EXPLORATION_MESH_BACKEND:-${MESH_BACKEND:-snappy}}" \
    --env "VALIDATION_MESH_BACKEND=${VALIDATION_MESH_BACKEND:-${MESH_BACKEND:-snappy}}" \
    --env "RECOVERY_VALIDATION_MESH_BACKEND=${RECOVERY_VALIDATION_MESH_BACKEND:-${VALIDATION_MESH_BACKEND:-${MESH_BACKEND:-snappy}}}" \
    --env "AUDIT_MESH_BACKEND=${AUDIT_MESH_BACKEND:-}" \
    --env "AUDIT_MESH_INTERVAL=${AUDIT_MESH_INTERVAL:-4}" \
    --env "MESH_REFINEMENT_LEVEL_OFFSET=${MESH_REFINEMENT_LEVEL_OFFSET:-0}" \
    --env "MANTLE_REFINEMENT_OFFSET=${MANTLE_REFINEMENT_OFFSET:-0}" \
    --env "MESH_DOMAIN_HALF=${MESH_DOMAIN_HALF:-100}" \
    --env "MANTLE_GRADE=${MANTLE_GRADE:-}" \
    --env "MESH_GEOMETRY_MODE=${MESH_GEOMETRY_MODE:-analytic}" \
    --env "STRUCTURED_MESH_THREADS=${STRUCTURED_MESH_THREADS:-1}" \
    --env "MESH_SKEWNESS_MAX=${MESH_SKEWNESS_MAX:-7.5}" \
    --env "MESH_NONORTHO_MAX=${MESH_NONORTHO_MAX:-74.0}" \
    --env "BASELINE_AOA=${BASELINE_AOA:-2.0}" \
    --env "FRESH_SHAPE_AOA=${FRESH_SHAPE_AOA:-10.0}" \
    --env "JOINT_MAX_REMESH_CYCLES=${JOINT_MAX_REMESH_CYCLES:-12}" \
    --env "JOINT_LIFT_TOLERANCE=${JOINT_LIFT_TOLERANCE:-0.002}" \
    --env "JOINT_STAGNANT_CYCLES=${JOINT_STAGNANT_CYCLES:-2}" \
    --env "JOINT_MAIN_SHAPE_BOUND=${JOINT_MAIN_SHAPE_BOUND:-0.045}" \
    --env "JOINT_FLAP_SHAPE_BOUND=${JOINT_FLAP_SHAPE_BOUND:-0.025}" \
    --env "JOINT_AOA_MIN=${JOINT_AOA_MIN:-0.0}" \
    --env "JOINT_AOA_MAX=${JOINT_AOA_MAX:-22.0}" \
    --env "JOINT_AOA_HARD_MAX=${JOINT_AOA_HARD_MAX:-28.0}" \
    --env "JOINT_FLAP_DEFLECTION_MIN=${JOINT_FLAP_DEFLECTION_MIN:-0.0}" \
    --env "JOINT_FLAP_DEFLECTION_MAX=${JOINT_FLAP_DEFLECTION_MAX:-50.0}" \
    --env "JOINT_FLAP_DEFLECTION_HARD_MAX=${JOINT_FLAP_DEFLECTION_HARD_MAX:-70.0}" \
    --env "JOINT_START_MODE=$joint_start_mode" \
    --env "VALIDATION_MAX_CANDIDATES=${VALIDATION_MAX_CANDIDATES:-20}" \
    --env "VALIDATION_BASELINE_ONLY=${VALIDATION_BASELINE_ONLY:-0}" \
    --env "OPT_MAX_ITERATIONS=${OPT_MAX_ITERATIONS:-60}" \
    --env "PRIMAL_STOP_POLICY=${PRIMAL_STOP_POLICY:-residual_or_cl}" \
    --env "PRIMAL_CL_STD_TOL=${PRIMAL_CL_STD_TOL:-1e-4}" \
    --env "PRIMAL_CL_SLOPE_TOL=${PRIMAL_CL_SLOPE_TOL:-1e-7}" \
    --env "PRIMAL_CL_WINDOW_FRACTION=${PRIMAL_CL_WINDOW_FRACTION:-0.25}" \
    --env "PRIMAL_CL_MIN_ITERS=${PRIMAL_CL_MIN_ITERS:-100}" \
    --env "PRIMAL_ANGLE_CHANGE_RULE=${PRIMAL_ANGLE_CHANGE_RULE:-residual}" \
    --env "PRIMAL_CL_CONTINUITY_MAX=${PRIMAL_CL_CONTINUITY_MAX:-}" \
    --env "PRIMAL_CL_FIELD_RESIDUAL_MAX=${PRIMAL_CL_FIELD_RESIDUAL_MAX:-}" \
    --env "PRIMAL_HISTORY_INTERVAL=${PRIMAL_HISTORY_INTERVAL:-0}" \
    --env "UNO_PRIMAL_TOL=${UNO_PRIMAL_TOL:-1e-4}" \
    --env "UNO_DUAL_TOL=${UNO_DUAL_TOL:-1e-2}" \
    --env "UNO_LOOSE_PRIMAL_TOL=${UNO_LOOSE_PRIMAL_TOL:-5e-4}" \
    --env "UNO_LOOSE_DUAL_TOL=${UNO_LOOSE_DUAL_TOL:-3e-2}" \
    --env "LIFT_STOP_WINDOW=${LIFT_STOP_WINDOW:-5}" \
    --env "LIFT_STOP_RANGE_TOL=${LIFT_STOP_RANGE_TOL:-1e-4}" \
    --env "LIFT_STOP_IMPROVEMENT_TOL=${LIFT_STOP_IMPROVEMENT_TOL:-1e-4}" \
    --env "LIFT_STOP_FEASIBILITY_TOL=${LIFT_STOP_FEASIBILITY_TOL:-1e-4}" \
    --env "LIFT_STOP_REQUIRED_WINDOWS=${LIFT_STOP_REQUIRED_WINDOWS:-2}" \
    --env "LIFT_STOP_MIN_MAJOR=${LIFT_STOP_MIN_MAJOR:-20}" \
    --env "ENABLE_SEPARATION_CONSTRAINT=${ENABLE_SEPARATION_CONSTRAINT:-1}" \
    --env "ENABLE_STALL_SLOPE_CONSTRAINT=${ENABLE_STALL_SLOPE_CONSTRAINT:-1}" \
    --env "STALL_PROBE_DELTA_DEG=${STALL_PROBE_DELTA_DEG:-1.0}" \
    --env "SEPARATION_MEASURE_MODE=${SEPARATION_MEASURE_MODE:-separatedAreaFraction}" \
    --env "FLOW_MODEL=${FLOW_MODEL:-incompressible}" \
    --env "FLOW_MODEL_PREPARE=${FLOW_MODEL_PREPARE:-1}" \
    --env "SEPARATION_TAU_REF=${SEPARATION_TAU_REF:-1.0}" \
    --env "SEPARATION_SOFTPLUS_BETA=${SEPARATION_SOFTPLUS_BETA:-10.0}" \
    --env "MAIN_SEPARATION_LIMIT=${MAIN_SEPARATION_LIMIT:-0.30}" \
    --env "FLAP_SEPARATION_LIMIT=${FLAP_SEPARATION_LIMIT:-0.30}" \
    --env "OPT_MAIN_SEPARATION_LIMIT=${OPT_MAIN_SEPARATION_LIMIT:-0.30}" \
    --env "OPT_FLAP_SEPARATION_LIMIT=${OPT_FLAP_SEPARATION_LIMIT:-0.30}" \
    --env "AOA_DV_SCALER=${AOA_DV_SCALER:-0.20}" \
    --env "FLAP_ROTATION_DV_SCALER=${FLAP_ROTATION_DV_SCALER:-0.20}" \
    --env "FLAP_TRANSLATION_DV_SCALER=${FLAP_TRANSLATION_DV_SCALER:-100.0}" \
    --env "MAIN_SHAPE_DV_SCALER=${MAIN_SHAPE_DV_SCALER:-20.0}" \
    --env "FLAP_SHAPE_DV_SCALER=${FLAP_SHAPE_DV_SCALER:-30.0}" \
    --env "FFD_SECOND_DIFFERENCE_FRACTION=${FFD_SECOND_DIFFERENCE_FRACTION:-0.5}" \
    --env "VALIDATION_COLD_BLOCKS=${VALIDATION_COLD_BLOCKS:-3}" \
    --env "VALIDATION_STRICT_BLOCKS=${VALIDATION_STRICT_BLOCKS:-2}" \
    --env "VALIDATION_REQUIRE_ADJOINT=${VALIDATION_REQUIRE_ADJOINT:-1}" \
    --env "VALIDATION_TWO_TIER_SCREENING=${VALIDATION_TWO_TIER_SCREENING:-1}" \
    --env "VALIDATION_SCREEN_STRICT_BLOCKS=${VALIDATION_SCREEN_STRICT_BLOCKS:-1}" \
    --env "VALIDATION_FINALIST_COUNT=${VALIDATION_FINALIST_COUNT:-3}" \
    --env "VALIDATION_RUN_COLD_DIAGNOSTIC=${VALIDATION_RUN_COLD_DIAGNOSTIC:-0}" \
    --env "VALIDATION_ALLOW_FORCE_STABLE_STRICT=${VALIDATION_ALLOW_FORCE_STABLE_STRICT:-1}" \
    --env "VALIDATION_BACKTRACK_STEPS=${VALIDATION_BACKTRACK_STEPS:-7}" \
    --env "VALIDATION_RECOVERY_TARGETS=${VALIDATION_RECOVERY_TARGETS:-2}" \
    --env "VALIDATION_RECOVERY_GAIN=${VALIDATION_RECOVERY_GAIN:-${JOINT_LIFT_TOLERANCE:-0.002}}" \
    --env "VALIDATION_BRANCH_MAPPING=${VALIDATION_BRANCH_MAPPING:-1}" \
    --env "VALIDATION_SYMMETRIC_PROBE_TARGETS=${VALIDATION_SYMMETRIC_PROBE_TARGETS:-1}" \
    --env "VALIDATION_SYMMETRIC_PROBE_MAX_FRACTION=${VALIDATION_SYMMETRIC_PROBE_MAX_FRACTION:-0.125}" \
    --env "PROFILE_MAX_TURN_DEG=${PROFILE_MAX_TURN_DEG:-5.0}" \
    --env "PROFILE_MAX_CURVATURE_VARIATION_RATIO=${PROFILE_MAX_CURVATURE_VARIATION_RATIO:-3.5}" \
    --env "PROFILE_FAIRNESS_ROOT_DIR=${PROFILE_FAIRNESS_ROOT_DIR:-reference/analytic_cad}" \
    --env "PRIMARY_CAPTURE_CL_TOLERANCE=${PRIMARY_CAPTURE_CL_TOLERANCE:-0.002}" \
    --env "PRIMARY_CAPTURE_ANGLE_TOLERANCE_DEG=${PRIMARY_CAPTURE_ANGLE_TOLERANCE_DEG:-0.001}" \
    --env "DECOMPOSE_TIMEOUT_SECONDS=${DECOMPOSE_TIMEOUT_SECONDS:-180}" \
    --env "VALIDATION_MODEL_TIMEOUT_SECONDS=${VALIDATION_MODEL_TIMEOUT_SECONDS:-1200}" \
    --env "VALIDATION_PRIMARY_TIMEOUT_SECONDS=${VALIDATION_PRIMARY_TIMEOUT_SECONDS:-900}" \
    --env "VALIDATION_ADJOINT_TIMEOUT_SECONDS=${VALIDATION_ADJOINT_TIMEOUT_SECONDS:-3600}" \
    --env "VALIDATION_TIMEOUT_KILL_AFTER_SECONDS=${VALIDATION_TIMEOUT_KILL_AFTER_SECONDS:-30}" \
    --env "OPTIMIZER_PRE_SOLVER_TIMEOUT_SECONDS=${OPTIMIZER_PRE_SOLVER_TIMEOUT_SECONDS:-300}" \
    --env "OPTIMIZER_IDLE_TIMEOUT_SECONDS=${OPTIMIZER_IDLE_TIMEOUT_SECONDS:-1200}" \
    --env "OPTIMIZER_WATCHDOG_KILL_AFTER_SECONDS=${OPTIMIZER_WATCHDOG_KILL_AFTER_SECONDS:-30}" \
    --env "FAIRNESS_BOUNDARY_FRACTION=${FAIRNESS_BOUNDARY_FRACTION:-0.95}" \
    --env "FAIRNESS_STAGNANT_CYCLES=${FAIRNESS_STAGNANT_CYCLES:-3}" \
    --env "TRUST_MAIN_INITIAL=${TRUST_MAIN_INITIAL:-0.003}" \
    --env "TRUST_FLAP_INITIAL=${TRUST_FLAP_INITIAL:-0.002}" \
    --env "TRUST_AOA_INITIAL=${TRUST_AOA_INITIAL:-0.75}" \
    --env "TRUST_ROTATION_INITIAL=${TRUST_ROTATION_INITIAL:-1.5}" \
    --env "TRUST_TRANSLATION_INITIAL=${TRUST_TRANSLATION_INITIAL:-0.001}" \
    --env "TRUST_MAIN_MIN=${TRUST_MAIN_MIN:-0.000375}" \
    --env "TRUST_FLAP_MIN=${TRUST_FLAP_MIN:-0.00025}" \
    --env "TRUST_MAIN_MAX=${TRUST_MAIN_MAX:-${JOINT_MAIN_SHAPE_BOUND:-0.045}}" \
    --env "TRUST_FLAP_MAX=${TRUST_FLAP_MAX:-${JOINT_FLAP_SHAPE_BOUND:-0.025}}" \
    --env "TRUST_AOA_MIN=${TRUST_AOA_MIN:-0.125}" \
    --env "TRUST_ROTATION_MIN=${TRUST_ROTATION_MIN:-0.25}" \
    --env "TRUST_TRANSLATION_MIN=${TRUST_TRANSLATION_MIN:-0.000125}" \
    --env "TRUST_AOA_MAX=${TRUST_AOA_MAX:-4.0}" \
    --env "TRUST_ROTATION_MAX=${TRUST_ROTATION_MAX:-8.0}" \
    --env "TRUST_TRANSLATION_MAX=${TRUST_TRANSLATION_MAX:-0.005}" \
    --env "TRUST_SHRINK_FACTOR=${TRUST_SHRINK_FACTOR:-0.5}" \
    --env "TRUST_EXPAND_FACTOR=${TRUST_EXPAND_FACTOR:-1.5}" \
    --env "TRUST_ACCEPT_RATIO=${TRUST_ACCEPT_RATIO:-0.10}" \
    --env "TRUST_EXPAND_RATIO=${TRUST_EXPAND_RATIO:-0.75}" \
    --env "REMESH_MAX_MAJOR=${REMESH_MAX_MAJOR:-2}" \
    --env "REMESH_LIFT_GAIN=${REMESH_LIFT_GAIN:-0.0}" \
    --env "MESH_VIOLATION_PATIENCE=${MESH_VIOLATION_PATIENCE:-0}" \
    --env "MESH_VIOLATION_RELATIVE_LIMIT=${MESH_VIOLATION_RELATIVE_LIMIT:-0.02}" \
    --env "WORKFLOW_STAGE=$stage" \
    "$image" \
    bash -lc 'set -o pipefail; source /home/dafoamuser/dafoam/loadDAFoam.sh && ./workflow.sh "$WORKFLOW_STAGE" 2>&1 | tee logs/pipeline.log' \
)"

printf '%s\n' "$container_id" > "$id_file"
echo "Started '$stage' in detached container '$container_name' ($container_id)."
echo "MPI ranks: $n_procs of $available_procs available logical CPUs."
echo "Container shared memory: $shm_size."
echo "Log: $log_file"

# Keep the monitoring page synchronized for every optimization launch. The
# dashboard launcher is idempotent: it reuses healthy watcher/server processes
# and starts only the missing pieces.
if [[ "${AUTO_DASHBOARD:-1}" == "1" ]]; then
    if ! DASHBOARD_INTERVAL="${DASHBOARD_INTERVAL:-20}" "$case_dir/launch_dashboard.sh"; then
        echo "Warning: optimization is running, but automatic dashboard startup failed." >&2
        echo "Retry with: ./launch_dashboard.sh" >&2
    fi
fi
