#!/usr/bin/env bash
set -euo pipefail

case_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$case_dir"

# Python steps formerly embedded here as heredocs: post/workflow_steps.py.
workflow_step() {
    PYTHONPATH="$case_dir/post" python -m workflow_steps "$@"
}

# A cached validation is reused only under a valid acceptance certificate (exact
# CAD/FFD, mesh, recipe, solver image, flow, policy and reference identity); a
# bare seed field never qualifies. The default can be overridden for diagnosis.
export ACCEPTANCE_CERTIFICATE_POLICY="${ACCEPTANCE_CERTIFICATE_POLICY:-required}"

n_procs="${N_PROCS:-$(getconf _NPROCESSORS_ONLN)}"
available_procs="$(getconf _NPROCESSORS_ONLN)"
mpi_bind_to_cores="${MPI_BIND_TO_CORES:-0}"
cold_blocks="${VALIDATION_COLD_BLOCKS:-3}"
strict_blocks="${VALIDATION_STRICT_BLOCKS:-2}"
require_adjoint="${VALIDATION_REQUIRE_ADJOINT:-1}"
two_tier_screening="${VALIDATION_TWO_TIER_SCREENING:-1}"
screen_strict_blocks="${VALIDATION_SCREEN_STRICT_BLOCKS:-1}"
finalist_count="${VALIDATION_FINALIST_COUNT:-3}"
run_cold_diagnostic="${VALIDATION_RUN_COLD_DIAGNOSTIC:-0}"
allow_force_stable_strict="${VALIDATION_ALLOW_FORCE_STABLE_STRICT:-1}"
backtrack_steps="${VALIDATION_BACKTRACK_STEPS:-7}"
recovery_targets="${VALIDATION_RECOVERY_TARGETS:-2}"
recovery_gain="${VALIDATION_RECOVERY_GAIN:-${JOINT_LIFT_TOLERANCE:-0.002}}"
branch_mapping="${VALIDATION_BRANCH_MAPPING:-1}"
symmetric_probe_targets="${VALIDATION_SYMMETRIC_PROBE_TARGETS:-1}"
symmetric_probe_max_fraction="${VALIDATION_SYMMETRIC_PROBE_MAX_FRACTION:-0.125}"
profile_max_turn_deg="${PROFILE_MAX_TURN_DEG:-5.0}"
profile_max_curvature_variation_ratio="${PROFILE_MAX_CURVATURE_VARIATION_RATIO:-3.5}"
primary_capture_cl_tolerance="${PRIMARY_CAPTURE_CL_TOLERANCE:-0.002}"
primary_capture_angle_tolerance="${PRIMARY_CAPTURE_ANGLE_TOLERANCE_DEG:-0.001}"
decompose_timeout_seconds="${DECOMPOSE_TIMEOUT_SECONDS:-180}"
model_timeout_seconds="${VALIDATION_MODEL_TIMEOUT_SECONDS:-1200}"
primary_timeout_seconds="${VALIDATION_PRIMARY_TIMEOUT_SECONDS:-900}"
adjoint_timeout_seconds="${VALIDATION_ADJOINT_TIMEOUT_SECONDS:-3600}"
timeout_kill_after_seconds="${VALIDATION_TIMEOUT_KILL_AFTER_SECONDS:-30}"
stall_slope_enabled="${ENABLE_STALL_SLOPE_CONSTRAINT:-1}"
validation_mesh_backend="${MESH_BACKEND:-snappy}"
baseline_only="${VALIDATION_BASELINE_ONLY:-0}"
run_dir="${1:-}"
if [[ -z "$run_dir" ]] && [[ -f logs/staged_run_dir ]]; then
    run_dir="$(<logs/staged_run_dir)"
fi
if [[ -z "$run_dir" ]]; then
    echo "A run directory is required for robust validation." >&2
    exit 3
fi
if [[ ! "$n_procs" =~ ^[1-9][0-9]*$ ]] || (( n_procs > available_procs )); then
    echo "N_PROCS=$n_procs must be an integer between 1 and $available_procs." >&2
    exit 2
fi
if [[ ! "$mpi_bind_to_cores" =~ ^[01]$ ]]; then
    echo "MPI_BIND_TO_CORES must be 0 or 1; got $mpi_bind_to_cores." >&2
    exit 2
fi
if [[ ! "$baseline_only" =~ ^[01]$ ]] || \
   [[ ! "$cold_blocks" =~ ^[1-9][0-9]*$ ]] || \
   [[ ! "$strict_blocks" =~ ^[1-9][0-9]*$ ]] || \
   [[ ! "$backtrack_steps" =~ ^[1-9][0-9]*$ ]] || \
   [[ ! "$recovery_targets" =~ ^[0-9]+$ ]] || \
   [[ ! "$symmetric_probe_targets" =~ ^[0-9]+$ ]] || \
   [[ ! "$screen_strict_blocks" =~ ^[1-9][0-9]*$ ]] || \
   [[ ! "$finalist_count" =~ ^[1-9][0-9]*$ ]] || \
   [[ ! "$two_tier_screening" =~ ^[01]$ ]] || \
   [[ ! "$run_cold_diagnostic" =~ ^[01]$ ]] || \
   [[ ! "$allow_force_stable_strict" =~ ^[01]$ ]] || \
   [[ ! "$branch_mapping" =~ ^[01]$ ]] || \
   [[ ! "$stall_slope_enabled" =~ ^[01]$ ]] || \
   [[ ! "$require_adjoint" =~ ^[01]$ ]]; then
    echo "Validation block/step counts must be positive, target counts nonnegative, and boolean controls must be 0 or 1." >&2
    exit 2
fi
analysis_convergence_args=()
if [[ "$allow_force_stable_strict" == "1" ]]; then
    analysis_convergence_args+=(--allow-force-stable-strict)
fi
for timeout_name in \
    decompose_timeout_seconds model_timeout_seconds primary_timeout_seconds \
    adjoint_timeout_seconds timeout_kill_after_seconds; do
    timeout_value="${!timeout_name}"
    if [[ ! "$timeout_value" =~ ^[1-9][0-9]*$ ]]; then
        echo "$timeout_name must be a positive integer; got $timeout_value" >&2
        exit 2
    fi
done
workflow_step check-validation-controls "$recovery_gain" "$symmetric_probe_max_fraction" "$profile_max_turn_deg" \
    "$profile_max_curvature_variation_ratio" "$primary_capture_cl_tolerance" \
    "$primary_capture_angle_tolerance" >/dev/null

shape_base="${VALIDATION_BASE_DIR:-$run_dir/01_shape/rebased}"
position_history="${VALIDATION_HISTORY:-$run_dir/02_position/OptView.hst}"
baseline_result="${VALIDATION_BASELINE_JSON:-$run_dir/02_position/baseline.json}"
profile_fairness_reference_dir="${PROFILE_FAIRNESS_REFERENCE_DIR:-$run_dir/00_initial/base/cad}"
if [[ ! -f "$shape_base/cad/geometry.json" ]] || [[ ! -f "$shape_base/FFD/twoElementFFD.xyz" ]]; then
    echo "The remesh-validation base CAD/FFD is incomplete: $shape_base" >&2
    exit 3
fi
if [[ ! -f "$position_history" ]] || [[ ! -f "$baseline_result" ]]; then
    echo "Validation history or baseline result is missing." >&2
    exit 3
fi
if [[ ! -f "$profile_fairness_reference_dir/main.dat" ]] || \
   [[ ! -f "$profile_fairness_reference_dir/flap.dat" ]]; then
    echo "The cumulative profile-fairness reference is incomplete: $profile_fairness_reference_dir" >&2
    exit 3
fi

validation_dir="${VALIDATION_OUTPUT_DIR:-$run_dir/04_robust_validation}"
baseline_cache_dir=""
baseline_cache_report=""
for cache_report in \
    logs/validated_result.json \
    "$run_dir/00_initial/pre_restart/validated_result.json"; do
    if [[ -f "$cache_report" ]]; then
        baseline_cache_report="$cache_report"
        break
    fi
done
if [[ -n "$baseline_cache_report" ]]; then
    baseline_cache_dir="$(workflow_step baseline-cache-dir "$case_dir" "$baseline_cache_report")"
fi
if [[ -d "$validation_dir" ]]; then
    archive_suffix="$(date -u +%Y%m%dT%H%M%SZ)"
    mv "$validation_dir" "${validation_dir}_previous_${archive_suffix}"
fi
mkdir -p "$validation_dir/candidates"
rm -f logs/validated_result.json
printf 'remesh-validating accepted designs for reproducible lift\n' > logs/staged_status.txt

record_exit_status() {
    exit_code="$?"
    if (( exit_code != 0 )); then
        printf 'robust validation failed (exit code %d)\n' "$exit_code" > logs/staged_status.txt
    fi
}
trap record_exit_status EXIT

reuse_cached_baseline() {
    source_dir="$1"
    destination_dir="$2"
    optimizer_cl="$3"
    [[ -n "$source_dir" ]] || return 1
    cache_decision=""
    if ! cache_decision="$(workflow_step baseline-cache-decision "$source_dir" "$shape_base" \
        constant/polyMesh "$baseline_result" "$primary_capture_cl_tolerance" \
        "$validation_mesh_backend")"; then
        printf '%s\n' "$cache_decision" > "$validation_dir/baseline_cache_decision.json"
        echo "Baseline cache rejected; revalidating on $validation_mesh_backend."
        return 1
    fi
    printf '%s\n' "$cache_decision" > "$validation_dir/baseline_cache_decision.json"
    if [[ "$baseline_only" == "1" ]]; then
        echo "Baseline-only audit requires a fresh solve; skipping the eligible cache."
        return 1
    fi

    rm -rf -- "$destination_dir"
    mkdir -p "$destination_dir"
    cp -a "$source_dir"/. "$destination_dir"/
    workflow_step mark-reused-baseline "$destination_dir/validation.json" "$source_dir" "$optimizer_cl" \
        "$cache_decision"
    clean_processors
    rm -rf -- constant/polyMesh 0
    cp -a "$destination_dir/case_state/polyMesh" constant/polyMesh
    cp -a "$destination_dir/case_state/0" 0
    python post/validation_recovery.py invalidate-coloring "$case_dir" constant/polyMesh >/dev/null || true
    echo "Reused byte-identical restartable baseline validation from $source_dir."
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

run_task_logged() {
    mode="$1"
    task="$2"
    output_log="$3"
    case "$task" in
        run_primary) task_timeout_seconds="$primary_timeout_seconds" ;;
        compute_validation_adjoint) task_timeout_seconds="$adjoint_timeout_seconds" ;;
        *) task_timeout_seconds="$model_timeout_seconds" ;;
    esac
    decompose_log="${output_log%.log}.decompose.log"
    clean_processors
    rm -f logs/baseline.json logs/primary_state.json logs/primal_state_provenance.json
    # logs/primal_stops.jsonl is append-only across tasks; remember where this
    # task starts so its own stop records (criterion per solve) can be saved.
    stops_before="$(wc -l < logs/primal_stops.jsonl 2>/dev/null || echo 0)"
    foamDictionary system/decomposeParDict -entry numberOfSubdomains -set "$n_procs" >/dev/null
    # DAFoam can decompose from rank zero during Python/MPI initialization,
    # leaving every other rank in a hot spin if that in-process field transfer
    # stalls.  Decompose deterministically before mpirun instead.  DAFoam then
    # reads the existing processor meshes, which is also measurably faster.
    set +e
    timeout --signal=TERM --kill-after="${timeout_kill_after_seconds}s" \
        "${decompose_timeout_seconds}s" decomposePar -force \
        >"$decompose_log" 2>&1
    decompose_status="$?"
    set -e
    if (( decompose_status != 0 )); then
        echo "Pre-MPI decomposition failed or timed out for $task (status $decompose_status); see $decompose_log." >&2
        return "$decompose_status"
    fi
    set +e
    if [[ "$mpi_bind_to_cores" == "1" ]]; then
        PRIMAL_MODE="$mode" OPT_STAGE=joint BASELINE_AOA="$(current_aoa)" \
            timeout --signal=TERM --kill-after="${timeout_kill_after_seconds}s" \
            "${task_timeout_seconds}s" \
            mpirun --bind-to core --map-by core -np "$n_procs" \
            python runScript.py -task "$task" </dev/null 2>&1 | tee "$output_log"
    else
        PRIMAL_MODE="$mode" OPT_STAGE=joint BASELINE_AOA="$(current_aoa)" \
            timeout --signal=TERM --kill-after="${timeout_kill_after_seconds}s" \
            "${task_timeout_seconds}s" \
            mpirun --use-hwthread-cpus --bind-to none -np "$n_procs" \
            python runScript.py -task "$task" </dev/null 2>&1 | tee "$output_log"
    fi
    model_status="${PIPESTATUS[0]}"
    set -e
    if [[ -f logs/primal_stops.jsonl ]]; then
        tail -n "+$(( stops_before + 1 ))" logs/primal_stops.jsonl \
            > "${output_log%.log}.stops.jsonl" || true
    fi
    # Compact per-iteration CL/CD/residual history (no fields); never fatal.
    python post/extract_primal_history.py "$output_log" \
        -o "$(dirname "$output_log")/history/$(basename "${output_log%.log}").csv" \
        >/dev/null 2>&1 || true
    if (( model_status == 124 || model_status == 137 )); then
        echo "$task exceeded its ${task_timeout_seconds}s validation watchdog." >&2
    fi
    return "$model_status"
}

current_aoa() {
    python -c 'import json; print(json.load(open("cad/geometry.json"))["operating_aoa_deg"])'
}

promote_latest_parallel_solution() {
    [[ -d processor0 ]] || return 1
    mapfile -t solution_times < <(
        find processor0 -mindepth 1 -maxdepth 1 -type d -printf '%f\n' |
            awk '/^[0-9]+([.][0-9]+)?$/ && $1 > 0' |
            sort -g
    )
    (( ${#solution_times[@]} > 0 )) || return 1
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

restore_shape_base() {
    cp "$shape_base/cad/main.dat" "$shape_base/cad/flap.dat" \
        "$shape_base/cad/geometry.json" cad/
    cp "$shape_base/FFD/twoElementFFD.xyz" FFD/
}

archive_case_definition() {
    destination="$1"
    mkdir -p "$destination/cad" "$destination/FFD"
    cp cad/main.dat cad/flap.dat cad/geometry.json "$destination/cad/"
    cp FFD/twoElementFFD.xyz "$destination/FFD/"
}

archive_active_mesh_artifacts() {
    local destination source_dir
    destination="$1"
    source_dir="logs/body_fitted_mesh_current"
    [[ -d "$source_dir" ]] || return 0
    rm -rf -- "$destination/mesh_artifacts"
    mkdir -p "$destination/mesh_artifacts"
    for artifact in mesh_preview.png mesh_summary.json generator_metadata.json \
        body_fitted_merge_metadata.json extrusion_metadata.json; do
        [[ ! -f "$source_dir/$artifact" ]] || \
            cp "$source_dir/$artifact" "$destination/mesh_artifacts/"
    done
    [[ ! -d "$source_dir/logs" ]] || \
        cp -a "$source_dir/logs" "$destination/mesh_artifacts/logs"
}

archive_current_state() {
    destination="$1"
    rm -rf -- "$destination"
    mkdir -p "$destination"
    cp -a constant/polyMesh "$destination/polyMesh"
    cp -a 0 "$destination/0"
}

capture_primary_state() {
    candidate_dir="$1"
    combined_result="$2"
    scenario_dir="$candidate_dir/scenario_states"
    mkdir -p "$scenario_dir"

    # At this point the combined model has executed stall_probe last. Retain
    # it as a diagnostic, then run a one-scenario strict solve so the branch
    # state cannot be confused with the lower-AOA probe again.
    if [[ "$stall_slope_enabled" == "1" ]]; then
        archive_current_state "$scenario_dir/stall_probe"
    fi
    primary_status=0
    run_task_logged strict run_primary "$candidate_dir/primary.log" || primary_status="$?"
    if [[ ! -f logs/primary_state.json ]]; then
        echo "Primary-only state capture failed for $candidate_dir." >&2
        return 1
    fi
    if (( primary_status != 0 )); then
        echo "WARNING: run_primary exited with status $primary_status after writing its result; validating the result and reconstructed fields before deciding." >&2
    fi
    cp logs/primary_state.json "$candidate_dir/primary.json"
    if ! promote_latest_parallel_solution; then
        echo "Primary-only processor fields could not be reconstructed for $candidate_dir." >&2
        return 1
    fi
    archive_current_state "$scenario_dir/high_lift"

    primary_u="$scenario_dir/high_lift/0/U"
    [[ -f "$primary_u" ]] || primary_u="$scenario_dir/high_lift/0/U.gz"
    if [[ ! -f "$primary_u" ]]; then
        echo "Primary-only U field is missing for $candidate_dir." >&2
        return 1
    fi
    if ! python post/validate_primary_capture.py \
        --combined-result "$combined_result" \
        --primary-result "$candidate_dir/primary.json" \
        --field "$primary_u" \
        --cl-tolerance "$primary_capture_cl_tolerance" \
        --angle-tolerance-deg "$primary_capture_angle_tolerance" \
        --output "$candidate_dir/primary_capture.json" >/dev/null; then
        echo "Primary-only state does not reproduce the validated high-lift branch for $candidate_dir." >&2
        return 1
    fi
    workflow_step record-primary-exit-status "$candidate_dir/primary_capture.json" "$primary_status"
    archive_current_state "$candidate_dir/case_state"
    # Bind run_primary's accepted high_lift state to the archived fields/mesh.
    # Only an exact restore of them may then use the warm CL rule; a missing or
    # unbindable certificate merely forces residual stops (never fatal).
    rm -f "$candidate_dir/primal_seed_certificate.json"
    python post/primal_stopping.py bind-seed-certificate \
        --provenance logs/primal_state_provenance.json \
        --state-dir "$candidate_dir/case_state" \
        --require-owner high_lift --require-task run_primary \
        --output "$candidate_dir/primal_seed_certificate.json" \
        >"$candidate_dir/primal_seed_certificate.log" 2>&1 || true
    if ! workflow_step record-mesh-provenance "$candidate_dir" "$validation_mesh_backend"
    then
        echo "Archived primary mesh provenance could not be verified." >&2
        return 1
    fi
    # Seed-state provenance (exact identity, family diagnostics); never fatal and
    # never an acceptance certificate.
    python post/validation_recovery.py record-model-identity "$candidate_dir" "$case_dir" \
        "$validation_mesh_backend" >"$candidate_dir/model_identity.log" 2>&1 || true
}

prepare_branch_source() {
    state_dir="$1"
    source_dir="$2"
    rm -rf -- "$source_dir"
    mkdir -p "$source_dir/constant"
    cp -a "$state_dir/polyMesh" "$source_dir/constant/polyMesh"
    cp -a "$state_dir/0" "$source_dir/0"
    cp -a system "$source_dir/system"
}

prepare_root_branch_source() {
    source_dir="$1"
    rm -rf -- "$source_dir"
    mkdir -p "$source_dir/constant"
    cp -a constant/polyMesh "$source_dir/constant/polyMesh"
    cp -a 0 "$source_dir/0"
    cp -a system "$source_dir/system"
}

map_branch_source() {
    source_dir="$1"
    output_log="$2"
    set +e
    mapFields "$source_dir" -sourceTime 0 -mapMethod cellPointInterpolate \
        -noFunctionObjects >"$output_log" 2>&1
    map_status="$?"
    set -e
    return "$map_status"
}

validate_current_candidate() {
    candidate_dir="$1"
    iteration="$2"
    optimizer_cl="$3"
    branch_source="${4:-}"
    validation_tier="${5:-full}"
    if [[ "$validation_tier" != "screen" && "$validation_tier" != "full" ]]; then
        echo "Unknown candidate validation tier: $validation_tier" >&2
        return 2
    fi
    if [[ "$validation_tier" == "screen" ]]; then
        active_strict_blocks="$screen_strict_blocks"
    else
        active_strict_blocks="$strict_blocks"
    fi
    mkdir -p "$candidate_dir"
    if ! python post/check_profile_regularity.py \
        --max-turn-deg "$profile_max_turn_deg" \
        --reference-main "$profile_fairness_reference_dir/main.dat" \
        --reference-flap "$profile_fairness_reference_dir/flap.dat" \
        --max-curvature-variation-ratio "$profile_max_curvature_variation_ratio" \
        --output "$candidate_dir/profile_regularity.json" >/dev/null; then
        mkdir -p "$candidate_dir/cad"
        cp cad/main.dat cad/flap.dat cad/geometry.json "$candidate_dir/cad/"
        workflow_step write-premesh-rejection \
            "$candidate_dir/profile_regularity.json" \
            "$candidate_dir/validation.json" "$iteration" "$optimizer_cl"
        echo "CAD slope/curvature fairness rejected iteration $iteration before meshing." >&2
        return 1
    fi
    if ! MESH_GEOMETRY_MODE=preserve ./mesh/generate_mesh.sh; then
        mkdir -p "$candidate_dir/cad"
        cp cad/main.dat cad/flap.dat cad/geometry.json "$candidate_dir/cad/"
        [[ ! -f logs/mesh.log ]] || cp logs/mesh.log "$candidate_dir/mesh.log"
        archive_active_mesh_artifacts "$candidate_dir"
        workflow_step write-mesh-rejection "$candidate_dir/validation.json" "$iteration" "$optimizer_cl"
        echo "Fresh $validation_mesh_backend mesh rejected iteration $iteration; continuing recovery." >&2
        return 1
    fi
    cp logs/mesh.log "$candidate_dir/mesh.log"
    [[ ! -f logs/mesh_refinement.json ]] || cp logs/mesh_refinement.json "$candidate_dir/mesh_refinement.json"
    archive_case_definition "$candidate_dir"
    archive_active_mesh_artifacts "$candidate_dir"

    # Preserve the generic fresh-mesh initialization for a later robustness
    # diagnostic.  The authoritative solve is seeded from the already
    # validated high-lift branch before any convergence decision is made.
    cold_seed_dir="$candidate_dir/cold_start_seed"
    rm -rf -- "$cold_seed_dir"
    cp -a 0 "$cold_seed_dir"
    branch_seed_requested=0
    branch_seed_succeeded=0
    if [[ -n "$branch_source" ]] && [[ "$branch_mapping" == "1" ]]; then
        branch_seed_requested=1
        if map_branch_source "$branch_source" "$candidate_dir/branch_map.log"; then
            branch_seed_succeeded=1
        else
            echo "Branch-preserving mapFields failed for iteration $iteration." >&2
            return 1
        fi
    else
        printf 'branch mapping not requested for the reference baseline\n' \
            > "$candidate_dir/branch_map.log"
    fi

    # analyze_validation accepts an empty cold record because its promotion
    # decision is intentionally based on the strict mapped solution.  The
    # actual independent cold diagnostic is added after strict convergence.
    : > "$candidate_dir/cold.log"
    printf '{}\n' > "$candidate_dir/cold.json"

    # The mapped primal must meet its selected residual/CL stopping policy.
    # Primary recapture and the optional objective adjoint test restartability.
    strict_status=1
    validated=0
    for (( strict_block=1; strict_block<=active_strict_blocks; strict_block++ )); do
        strict_block_log="$candidate_dir/strict_block_${strict_block}.log"
        strict_status=0
        run_task_logged strict run_model "$strict_block_log" || strict_status="$?"
        cp "$strict_block_log" "$candidate_dir/strict.log"
        if [[ -f logs/baseline.json ]]; then
            cp logs/baseline.json "$candidate_dir/strict.json"
            cp logs/baseline.json "$candidate_dir/strict_block_${strict_block}.json"
        else
            printf '{}\n' > "$candidate_dir/strict.json"
        fi
        python post/analyze_validation.py \
            --cold-log "$candidate_dir/cold.log" \
            --cold-result "$candidate_dir/cold.json" \
            --strict-log "$candidate_dir/strict.log" \
            --strict-result "$candidate_dir/strict.json" \
            --iteration "$iteration" \
            --optimizer-cl "$optimizer_cl" \
            "${analysis_convergence_args[@]}" \
            --output "$candidate_dir/validation.json" >/dev/null
        validated="$(python -c 'import json,sys; print(int(json.load(open(sys.argv[1]))["validated"]))' "$candidate_dir/validation.json")"
        if (( strict_status == 0 )) && [[ "$validated" == "1" ]]; then
            break
        fi
        strict_retryable="$(workflow_step strict-retryable "$candidate_dir/validation.json")"
        if (( strict_block == active_strict_blocks )) || [[ "$strict_retryable" != "1" ]]; then
            break
        fi
        promote_latest_parallel_solution || break
        echo "Mapped primal solve remains bounded for iteration $iteration; extending block $strict_block/$active_strict_blocks."
    done
    if (( strict_status == 0 )) && [[ "$validated" == "1" ]]; then
        if [[ "$validation_tier" == "screen" ]]; then
            workflow_step mark-screening-passed "$candidate_dir/validation.json"
            clean_processors
            return 0
        fi
        # The combined strict model ends on stall_probe because both scenarios
        # share one DAFoam solver. Reconstruct it for diagnostics, then create
        # and verify an unambiguous high_lift-only continuation state.
        promote_latest_parallel_solution
        if ! capture_primary_state "$candidate_dir" "$candidate_dir/strict.json"; then
            return 1
        fi

        cold_stable=0
        cold_bounded=0
        cold_status=0
        cold_blocks_completed=0
        if [[ "$run_cold_diagnostic" == "1" ]]; then
            clean_processors
            rm -rf -- 0
            cp -a "$cold_seed_dir" 0
            for (( block=1; block<=cold_blocks; block++ )); do
                cold_blocks_completed="$block"
                cold_block_log="$candidate_dir/cold_block_${block}.log"
                cold_status=0
                run_task_logged cold run_model "$cold_block_log" || cold_status="$?"
                cp "$cold_block_log" "$candidate_dir/cold.log"
                if [[ -f logs/baseline.json ]]; then
                    cp logs/baseline.json "$candidate_dir/cold.json"
                    cp logs/baseline.json "$candidate_dir/cold_block_${block}.json"
                else
                    printf '{}\n' > "$candidate_dir/cold.json"
                fi
                python post/analyze_validation.py \
                    --cold-log "$candidate_dir/cold.log" \
                    --cold-result "$candidate_dir/cold.json" \
                    --iteration "$iteration" \
                    --optimizer-cl "$optimizer_cl" \
                    --output "$candidate_dir/cold_validation.json" >/dev/null
                read -r cold_stable cold_bounded < <(workflow_step cold-diagnostic-state "$candidate_dir/cold_validation.json")
                if (( cold_status != 0 )) || [[ "$cold_bounded" != "1" ]]; then
                    echo "Cold diagnostic left the bounded branch for iteration $iteration; retaining the validated mapped branch."
                    break
                fi
                promote_latest_parallel_solution
                if [[ "$cold_stable" == "1" ]]; then
                    break
                fi
                echo "Cold diagnostic remains bounded for iteration $iteration; extending block $block/$cold_blocks."
            done
        else
            printf 'cold diagnostic deferred until final workflow audit\n' > "$candidate_dir/cold.log"
            printf '{}\n' > "$candidate_dir/cold.json"
            cold_bounded=1
        fi

        # Restore exactly the mapped strict state. The cold result is retained
        # only in the report and cannot alter the adjoint or promotion state.
        clean_processors
        rm -rf -- constant/polyMesh 0
        cp -a "$candidate_dir/case_state/polyMesh" constant/polyMesh
        cp -a "$candidate_dir/case_state/0" 0
        python post/analyze_validation.py \
            --cold-log "$candidate_dir/cold.log" \
            --cold-result "$candidate_dir/cold.json" \
            --strict-log "$candidate_dir/strict.log" \
            --strict-result "$candidate_dir/strict.json" \
            --iteration "$iteration" \
            --optimizer-cl "$optimizer_cl" \
            "${analysis_convergence_args[@]}" \
            --output "$candidate_dir/validation.json" >/dev/null

        adjoint_status=0
        if [[ "$require_adjoint" == "1" ]]; then
            # The restored primary state is verified against its certificate by
            # runScript (load_seed_state); stale or absent means residual stops.
            rm -f logs/primal_seed_certificate.json
            if [[ -f "$candidate_dir/primal_seed_certificate.json" ]]; then
                cp "$candidate_dir/primal_seed_certificate.json" logs/primal_seed_certificate.json
            fi
            run_task_logged strict compute_validation_adjoint "$candidate_dir/adjoint.log" || adjoint_status="$?"
            rm -f logs/primal_seed_certificate.json
            # DAFoam names its coloring cache only by MPI size: bind it to this mesh.
            python post/validation_recovery.py bind-coloring "$case_dir" constant/polyMesh >/dev/null 2>&1 || true
        else
            printf 'adjoint validation disabled\n' > "$candidate_dir/adjoint.log"
        fi
        workflow_step finalize-full-validation "$candidate_dir/validation.json" "$adjoint_status" "$require_adjoint" \
            "$branch_seed_requested" "$branch_seed_succeeded" \
            "$cold_status" "$cold_bounded" "$cold_stable" "$cold_blocks_completed" \
            "$run_cold_diagnostic"
        python post/validation_recovery.py issue-certificate "$candidate_dir" "$case_dir" \
            >"$candidate_dir/acceptance_certificate.log" 2>&1 || true
        if (( adjoint_status != 0 )); then
            return 1
        fi
        # compute_totals evaluates the probe again. Never overwrite case_state
        # with that shared-solver tail; restore the verified primary archive.
        clean_processors
        rm -rf -- constant/polyMesh 0
        cp -a "$candidate_dir/case_state/polyMesh" constant/polyMesh
        cp -a "$candidate_dir/case_state/0" 0
        return 0
    fi
    if [[ "$validation_tier" == "screen" ]] && [[ -f "$candidate_dir/validation.json" ]]; then
        workflow_step mark-screening-failed "$candidate_dir/validation.json"
    fi
    return 1
}

if [[ "$baseline_only" == "1" ]]; then
    printf '[]\n' > "$validation_dir/candidates.json"
    : > "$validation_dir/candidates.tsv"
else
    python post/list_validation_candidates.py \
    --history "$position_history" \
    --metadata "$shape_base/cad/geometry.json" \
    --max-candidates "${VALIDATION_MAX_CANDIDATES:-10}" \
    --output "$validation_dir/candidates.json" \
    > "$validation_dir/candidates.tsv"
fi

echo "Validating the remeshed baseline and establishing the branch-transfer source."
incoming_branch_source="$validation_dir/incoming_branch_source"
if [[ "$branch_mapping" == "1" ]] && [[ -d constant/polyMesh ]] && [[ -d 0 ]]; then
    prepare_root_branch_source "$incoming_branch_source"
else
    incoming_branch_source=""
fi
restore_shape_base
transient_fallback_cl="$(workflow_step json-field "$baseline_result" CL)"
candidate_dir="$validation_dir/candidates/shape_baseline"
baseline_ready=0
if ! reuse_cached_baseline \
    "$baseline_cache_dir" "$candidate_dir" "$transient_fallback_cl"; then
    if validate_current_candidate \
        "$candidate_dir" base "$transient_fallback_cl" "$incoming_branch_source"; then
        baseline_ready=1
    else
        echo "Even the remeshed baseline failed robust validation." >&2
    fi
else
    baseline_ready=1
fi
if [[ "$baseline_ready" != "1" ]] || \
   [[ ! -d "$candidate_dir/case_state/polyMesh" ]] || \
   [[ ! -d "$candidate_dir/case_state/0" ]]; then
    echo "No restartable baseline state is available; stopping validation without promoting or dereferencing the failed candidate." >&2
    exit 4
fi
fallback_cl="$(workflow_step validated-base-lift "$candidate_dir/validation.json" "$transient_fallback_cl")"
branch_source_dir="$validation_dir/branch_source"
if [[ "$branch_mapping" == "1" ]]; then
    prepare_branch_source "$candidate_dir/case_state" "$branch_source_dir"
else
    branch_source_dir=""
fi
candidate_validation_tier="full"
if [[ "$two_tier_screening" == "1" ]]; then
    candidate_validation_tier="screen"
fi

selected_dir=""
while IFS=$'\t' read -r iteration optimizer_cl; do
    [[ -n "$iteration" ]] || continue
    candidate_dir="$validation_dir/candidates/iteration_${iteration}"
    printf 'Validating accepted iteration %s (optimizer CL %.6f) after remeshing.\n' \
        "$iteration" "$optimizer_cl"
    restore_shape_base
    python post/export_best_design.py \
        --history "$position_history" \
        --output-dir "$candidate_dir/export" \
        --iteration "$iteration" \
        --accepted-only --allow-mesh-only-infeasible \
        --apply-to-case >/dev/null
    if validate_current_candidate \
        "$candidate_dir" "$iteration" "$optimizer_cl" "$branch_source_dir" \
        "$candidate_validation_tier"; then
        echo "Iteration $iteration passed $candidate_validation_tier validation; continuing candidate ranking."
    else
        echo "Iteration $iteration was not reproducible from a fresh remesh; trying the next candidate."
    fi
done < "$validation_dir/candidates.tsv"

# A rejected endpoint does not imply that the full design direction is bad.
# Always backtrack toward the highest finite, non-restartable high-lift
# endpoint. The validated base is fraction zero, so bisection can find the
# largest restartable fraction even when the endpoint is separated, post-stall,
# fails primal convergence, or has an invalid fresh mesh.
# Rank the primary high-lift endpoint first. If that direction cannot improve
# the fresh-mesh base, the earliest and a mid-trajectory failed endpoint give
# two materially different recovery directions without multiplying the cost
# of every successful cycle.
mapfile -t backtrack_targets < <(workflow_step rank-failed-targets \
    "$validation_dir/candidates" "$transient_fallback_cl" "$recovery_targets")

candidate_optimizer_cl() {
    workflow_step candidate-optimizer-cl "$validation_dir/candidates.json" "$1"
}

backtrack_candidate() {
    backtrack_target="$1"
    target_optimizer_cl="$(candidate_optimizer_cl "$backtrack_target")"
    low_fraction="0.0"
    high_fraction="1.0"
    for (( backtrack_step=1; backtrack_step<=backtrack_steps; backtrack_step++ )); do
        fraction="$(workflow_step bisection-fraction "$low_fraction" "$high_fraction")"
        fraction_tag="$(workflow_step fraction-tag "$fraction")"
        interpolated_cl="$(workflow_step interpolate-cl "$transient_fallback_cl" "$target_optimizer_cl" "$fraction")"
        candidate_dir="$validation_dir/candidates/interpolation_${backtrack_target}_${fraction_tag}"
        restore_shape_base
        python post/export_best_design.py \
            --history "$position_history" \
            --output-dir "$candidate_dir/export" \
            --iteration "$backtrack_target" \
            --interpolation-fraction "$fraction" \
            --accepted-only --allow-mesh-only-infeasible \
            --apply-to-case >/dev/null
        if validate_current_candidate \
            "$candidate_dir" "interpolation_${backtrack_target}_${fraction}" \
            "$interpolated_cl" "$branch_source_dir" \
            "$candidate_validation_tier"; then
            low_fraction="$fraction"
            echo "Backtracking accepted fraction $fraction toward iteration $backtrack_target."
        else
            high_fraction="$fraction"
            echo "Backtracking rejected fraction $fraction toward iteration $backtrack_target."
        fi
    done
}

directional_probe() {
    probe_target="$1"
    target_optimizer_cl="$(candidate_optimizer_cl "$probe_target")"
    probe_fraction="$symmetric_probe_max_fraction"
    probe_tag="$(workflow_step fraction-tag "$probe_fraction")"
    for probe_sign in plus minus; do
        if [[ "$probe_sign" == "plus" ]]; then
            signed_fraction="$probe_fraction"
        else
            signed_fraction="-$probe_fraction"
        fi
        predicted_cl="$(workflow_step interpolate-cl "$transient_fallback_cl" "$target_optimizer_cl" "$signed_fraction")"
        candidate_dir="$validation_dir/candidates/probe_${probe_target}_${probe_sign}_${probe_tag}"
        restore_shape_base
        python post/export_best_design.py \
            --history "$position_history" \
            --output-dir "$candidate_dir/export" \
            --iteration "$probe_target" \
            --interpolation-fraction "$signed_fraction" \
            --accepted-only --allow-mesh-only-infeasible \
            --apply-to-case >/dev/null
        if validate_current_candidate \
            "$candidate_dir" "probe_${probe_target}_${signed_fraction}" \
            "$predicted_cl" "$branch_source_dir" \
            "$candidate_validation_tier"; then
            echo "Directional $probe_sign probe at fraction $probe_fraction toward iteration $probe_target is restartable."
        else
            echo "Directional $probe_sign probe at fraction $probe_fraction toward iteration $probe_target was rejected."
        fi
    done
}

best_candidate_cl() {
    workflow_step best-candidate-cl "$validation_dir/candidates"
}

recovery_triggered=0
directional_probes_completed=0
primary_target="${backtrack_targets[0]:-}"
if [[ -n "$primary_target" ]]; then
    backtrack_candidate "$primary_target"
    if (( directional_probes_completed < symmetric_probe_targets )); then
        directional_probe "$primary_target"
        (( directional_probes_completed += 1 ))
    fi
fi
best_after_primary="$(best_candidate_cl)"
needs_recovery="$(workflow_step needs-alternate-recovery "$best_after_primary" "$fallback_cl" "$recovery_gain")"
if [[ "$needs_recovery" == "1" ]] && (( ${#backtrack_targets[@]} > 1 )); then
    recovery_triggered=1
    echo "Primary backtracking did not improve fresh-mesh CL by $recovery_gain; exploring alternate directions."
    for backtrack_target in "${backtrack_targets[@]:1}"; do
        backtrack_candidate "$backtrack_target"
        if (( directional_probes_completed < symmetric_probe_targets )); then
            directional_probe "$backtrack_target"
            (( directional_probes_completed += 1 ))
        fi
    done
fi
best_after_recovery="$(best_candidate_cl)"
workflow_step write-recovery-report "$validation_dir/recovery.json" "$fallback_cl" "$recovery_gain" \
    "$primary_target" "$recovery_triggered" "$best_after_primary" \
    "$best_after_recovery" "${backtrack_targets[*]:-}"

# Mesh/strict screening is deliberately cheap. Only the highest-lift screened
# candidates now pay for primary-state recapture and the objective adjoint.
# If the best screen fails that production gate, try the next finalist rather
# than performing full validation at every bisection fraction.
if [[ "$two_tier_screening" == "1" ]]; then
    mapfile -t finalists < <(workflow_step rank-finalists "$validation_dir/candidates" "$finalist_count")
    for candidate_dir in "${finalists[@]}"; do
        cp "$candidate_dir/validation.json" "$candidate_dir/screening.json"
        [[ ! -f "$candidate_dir/strict.log" ]] || \
            cp "$candidate_dir/strict.log" "$candidate_dir/screening_strict.log"
        read -r finalist_iteration finalist_optimizer_cl < <(
            workflow_step finalist-identity "$candidate_dir/screening.json")
        cp "$candidate_dir/cad/main.dat" "$candidate_dir/cad/flap.dat" \
            "$candidate_dir/cad/geometry.json" cad/
        cp "$candidate_dir/FFD/twoElementFFD.xyz" FFD/
        echo "Running full primary/adjoint validation for screened finalist $candidate_dir."
        if validate_current_candidate \
            "$candidate_dir" "$finalist_iteration" "$finalist_optimizer_cl" \
            "$branch_source_dir" full; then
            echo "Screened finalist $candidate_dir passed full restartability validation."
            break
        fi
        echo "Screened finalist $candidate_dir failed full validation; trying the next ranked finalist." >&2
    done
fi

PYTHONPATH=post python post/model_agreement.py \
    --candidate-dir "$validation_dir/candidates" \
    --base-cl "$fallback_cl" \
    --exploration-base-cl "$transient_fallback_cl" \
    --required-gain "$recovery_gain" \
    --accept-ratio "${TRUST_ACCEPT_RATIO:-0.10}" \
    --expand-ratio "${TRUST_EXPAND_RATIO:-0.75}" \
    --output "$validation_dir/model_agreement.json" >/dev/null

selected_dir="$(workflow_step select-restartable-candidate "$validation_dir/candidates")"

# Restore the CAD, generated surfaces/FFD, mesh, and strictly converged fields
# belonging to the actual maximum validated CL.
cp "$selected_dir/cad/main.dat" "$selected_dir/cad/flap.dat" \
    "$selected_dir/cad/geometry.json" cad/
python cad/generate_geometry.py --preserve-profiles > logs/cad.log 2>&1
rm -rf -- constant/polyMesh 0
cp -a "$selected_dir/case_state/polyMesh" constant/polyMesh
cp -a "$selected_dir/case_state/0" 0
python post/validation_recovery.py invalidate-coloring "$case_dir" constant/polyMesh >/dev/null || true
if [[ -d "$selected_dir/mesh_artifacts" ]]; then
    rm -rf -- logs/body_fitted_mesh_current
    cp -a "$selected_dir/mesh_artifacts" logs/body_fitted_mesh_current
    if [[ -f logs/body_fitted_mesh_current/mesh_summary.json ]]; then
        cp logs/body_fitted_mesh_current/mesh_summary.json logs/active_mesh_summary.json
    fi
fi
[[ ! -f "$selected_dir/mesh.log" ]] || cp "$selected_dir/mesh.log" logs/mesh.log

cp "$selected_dir/validation.json" "$validation_dir/validation.json"
workflow_step finalize-selection "$validation_dir/validation.json" "$selected_dir" "$baseline_only"
cp "$validation_dir/validation.json" logs/validated_result.json
printf 'robust validation completed: %s\n' "$validation_dir" > logs/staged_status.txt
trap - EXIT
echo "Robust validation completed: $validation_dir/validation.json"
