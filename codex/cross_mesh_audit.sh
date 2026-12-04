#!/usr/bin/env bash
set -euo pipefail

case_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$case_dir"

selected_dir="${1:-}"
output_dir="${2:-}"
audit_backend="${AUDIT_MESH_BACKEND:-body_fitted_full_quad}"
n_procs="${N_PROCS:-16}"
mpi_bind_to_cores="${MPI_BIND_TO_CORES:-1}"
model_timeout_seconds="${VALIDATION_MODEL_TIMEOUT_SECONDS:-1200}"
timeout_kill_after_seconds="${VALIDATION_TIMEOUT_KILL_AFTER_SECONDS:-30}"
if [[ -z "$selected_dir" || -z "$output_dir" ]]; then
    echo "Usage: cross_mesh_audit.sh SELECTED_CANDIDATE OUTPUT_DIR" >&2
    exit 2
fi
for required in \
    "$selected_dir/cad/main.dat" "$selected_dir/cad/flap.dat" \
    "$selected_dir/cad/geometry.json" "$selected_dir/FFD/twoElementFFD.xyz" \
    "$selected_dir/case_state/polyMesh" "$selected_dir/case_state/0"; do
    if [[ ! -e "$required" ]]; then
        echo "Cross-mesh audit input is missing: $required" >&2
        exit 3
    fi
done
if [[ "$audit_backend" != "snappy" && "$audit_backend" != "body_fitted_full_quad" && "$audit_backend" != "mantle" ]]; then
    echo "Unsupported audit backend: $audit_backend" >&2
    exit 2
fi
if [[ ! "$n_procs" =~ ^[1-9][0-9]*$ ]]; then
    echo "N_PROCS must be a positive integer." >&2
    exit 2
fi
for timeout_value in "$model_timeout_seconds" "$timeout_kill_after_seconds"; do
    if [[ ! "$timeout_value" =~ ^[1-9][0-9]*$ ]]; then
        echo "Audit timeout controls must be positive integers." >&2
        exit 2
    fi
done

# The search mesh backend is restored after the audit (snappy unless recorded).
search_backend="$(cat logs/active_mesh_backend.txt 2>/dev/null || true)"
search_backend="${search_backend:-snappy}"

rm -rf -- "$output_dir"
mkdir -p "$output_dir"
source_case="$(mktemp -d "$case_dir/.cross_mesh_audit_source.XXXXXX")"
mkdir -p "$source_case/constant"
cp -a "$selected_dir/case_state/polyMesh" "$source_case/constant/polyMesh"
cp -a "$selected_dir/case_state/0" "$source_case/0"
cp -a system "$source_case/system"
# The search mesh record (snappy or Mantle recipe) must survive the audit remesh.
[[ ! -f logs/mesh_refinement.json ]] || cp logs/mesh_refinement.json "$source_case/search_mesh_refinement.json"

clean_processors() {
    for processor_dir in "$case_dir"/processor[0-9]*; do
        [[ -d "$processor_dir" ]] || continue
        rm -rf -- "$processor_dir"
    done
}

restore_search_state() {
    set +e
    clean_processors
    cp "$selected_dir/cad/main.dat" "$selected_dir/cad/flap.dat" \
        "$selected_dir/cad/geometry.json" cad/
    cp "$selected_dir/FFD/twoElementFFD.xyz" FFD/
    python cad/generate_geometry.py --preserve-profiles > logs/cad.log 2>&1
    rm -rf -- constant/polyMesh 0 logs/body_fitted_mesh_current logs/mantle_mesh_current
    cp -a "$selected_dir/case_state/polyMesh" constant/polyMesh
    cp -a "$selected_dir/case_state/0" 0
    rm -f -- logs/active_mesh_summary.json
    printf '%s\n' "$search_backend" > logs/active_mesh_backend.txt
    [[ ! -f "$selected_dir/mesh.log" ]] || cp "$selected_dir/mesh.log" logs/mesh.log
    if [[ -f "$source_case/search_mesh_refinement.json" ]]; then
        cp "$source_case/search_mesh_refinement.json" logs/mesh_refinement.json
    else
        rm -f -- logs/mesh_refinement.json
    fi
    rm -rf -- "$source_case"
}
trap restore_search_state EXIT

cp "$selected_dir/cad/main.dat" "$selected_dir/cad/flap.dat" \
    "$selected_dir/cad/geometry.json" cad/
cp "$selected_dir/FFD/twoElementFFD.xyz" FFD/
MESH_BACKEND="$audit_backend" MESH_GEOMETRY_MODE=preserve \
    ./mesh/generate_mesh.sh > "$output_dir/mesh_driver.log" 2>&1
cp logs/mesh.log "$output_dir/mesh.log"
if [[ -d logs/body_fitted_mesh_current ]]; then
    cp -a logs/body_fitted_mesh_current "$output_dir/mesh_artifacts"
fi
if [[ -d logs/mantle_mesh_current ]]; then
    cp -a logs/mantle_mesh_current "$output_dir/mantle_mesh_artifacts"
fi

mapFields "$source_case" -sourceTime 0 -mapMethod cellPointInterpolate \
    -noFunctionObjects > "$output_dir/map.log" 2>&1
clean_processors
foamDictionary system/decomposeParDict -entry numberOfSubdomains -set "$n_procs" >/dev/null
decomposePar -force > "$output_dir/decompose.log" 2>&1

rm -f logs/baseline.json
audit_aoa="$(python -c 'import json; print(json.load(open("cad/geometry.json"))["operating_aoa_deg"])')"
set +e
if [[ "$mpi_bind_to_cores" == "1" ]]; then
    PRIMAL_MODE=strict OPT_STAGE=joint BASELINE_AOA="$audit_aoa" \
        timeout --signal=TERM --kill-after="${timeout_kill_after_seconds}s" \
        "${model_timeout_seconds}s" \
        mpirun --bind-to core --map-by core -np "$n_procs" \
        python runScript.py -task run_model </dev/null \
        > "$output_dir/strict.log" 2>&1
else
    PRIMAL_MODE=strict OPT_STAGE=joint BASELINE_AOA="$audit_aoa" \
        timeout --signal=TERM --kill-after="${timeout_kill_after_seconds}s" \
        "${model_timeout_seconds}s" \
        mpirun --use-hwthread-cpus --bind-to none -np "$n_procs" \
        python runScript.py -task run_model </dev/null \
        > "$output_dir/strict.log" 2>&1
fi
solver_status="$?"
set -e

printf '{}\n' > "$output_dir/cold.json"
: > "$output_dir/cold.log"
if [[ -f logs/baseline.json ]]; then
    cp logs/baseline.json "$output_dir/strict.json"
    python post/analyze_validation.py \
        --cold-log "$output_dir/cold.log" \
        --cold-result "$output_dir/cold.json" \
        --strict-log "$output_dir/strict.log" \
        --strict-result "$output_dir/strict.json" \
        --iteration audit --allow-force-stable-strict \
        --output "$output_dir/audit.json" >/dev/null
else
    printf '{}\n' > "$output_dir/strict.json"
    python - "$output_dir/audit.json" <<'PY'
import json
import sys
open(sys.argv[1], "w").write(json.dumps({
    "validated": False,
    "validated_cl": None,
    "failure_reason": "audit primal did not produce a complete result",
}, indent=2) + "\n")
PY
fi
python - "$output_dir/audit.json" "$selected_dir/validation.json" \
    "$audit_backend" "$solver_status" "$audit_aoa" <<'PY'
import json
import sys

path, source_path, backend, status, audit_aoa = sys.argv[1:]
report = json.load(open(path))
source = json.load(open(source_path))
report["audit_backend"] = backend
report["authoritative"] = False
report["non_vetoing"] = True
report["solver_exit_status"] = int(status)
report["search_validated_cl"] = source.get("validated_cl")
report["audit_aoa_deg"] = float(audit_aoa)
audit_cl = report.get("validated_cl")
report["cross_mesh_cl_delta"] = (
    None if audit_cl is None or source.get("validated_cl") is None
    else float(audit_cl) - float(source["validated_cl"])
)
open(path, "w").write(json.dumps(report, indent=2) + "\n")
PY

exit "$solver_status"
