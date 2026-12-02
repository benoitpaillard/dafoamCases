#!/usr/bin/env bash

source /home/dafoamuser/dafoam/loadDAFoam.sh
set -euo pipefail

case_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
validation_dir="${1:?Usage: run_primal_validation.sh VALIDATION_DIR MESH_RUN_DIR MPI_RANKS}"
mesh_run_dir="${2:?Usage: run_primal_validation.sh VALIDATION_DIR MESH_RUN_DIR MPI_RANKS}"
n_procs="${3:?Usage: run_primal_validation.sh VALIDATION_DIR MESH_RUN_DIR MPI_RANKS}"
mesh_case="$mesh_run_dir/case"
cfd_case="$validation_dir/case"
end_time="${STRUCTURED_PRIMAL_END_TIME:-20000}"
write_interval="${STRUCTURED_PRIMAL_WRITE_INTERVAL:-2000}"

if [[ "$validation_dir" != "$case_root"/structured_mesh/primal_validations/* ]]; then
    echo "Refusing output outside structured_mesh/primal_validations: $validation_dir" >&2
    exit 2
fi
if [[ "$mesh_run_dir" != "$case_root"/structured_mesh/runs/* ]]; then
    echo "Invalid structured mesh run: $mesh_run_dir" >&2
    exit 2
fi
if [[ ! "$n_procs" =~ ^[1-9][0-9]*$ ]]; then
    echo "MPI rank count must be positive." >&2
    exit 2
fi
if [[ ! "$end_time" =~ ^[1-9][0-9]*$ ]] || [[ ! "$write_interval" =~ ^[1-9][0-9]*$ ]]; then
    echo "Structured-primal end time and write interval must be positive integers." >&2
    exit 2
fi
python - "$mesh_case/mesh_summary.json" <<'PY'
import json
import sys
summary = json.load(open(sys.argv[1], encoding="utf-8"))
if not summary.get("valid"):
    raise SystemExit("Refusing CFD validation on an invalid structured mesh")
topology = summary.get("body_fitted_topology") or {}
if topology.get("generator") != "two_continuous_body_fitted_ogrids_v1":
    raise SystemExit("Refusing CFD validation: latest mesh is not the two-zone body-fitted O-grid topology")
if (
    topology.get("structured_zones") != 2
    or not topology.get("periodic_circumferential")
    or not topology.get("conformal_outer_core_interface")
    or topology.get("overset")
    or topology.get("ami")
):
    raise SystemExit("Refusing CFD validation: conformal body-fitted topology proof is incomplete")
expected = {"inout": "patch", "main": "wall", "flap": "wall", "sym": "symmetry"}
patches = summary.get("openfoam_patches", {})
wrong = [
    f"{name}={patches.get(name, {}).get('type')!r} (expected {patch_type!r})"
    for name, patch_type in expected.items()
    if patches.get(name, {}).get("type") != patch_type
]
if wrong:
    raise SystemExit(
        "Refusing CFD validation because OpenFOAM patch metadata is incompatible: "
        + ", ".join(wrong)
    )
PY

mkdir -p "$validation_dir"
cp -a "$mesh_case" "$cfd_case"
cp -a "$case_root/cad" "$cfd_case/cad"
cp -a "$case_root/FFD" "$cfd_case/FFD"
cp -a "$case_root/post" "$cfd_case/post"
cp -a "$case_root/reference" "$cfd_case/reference"
cp "$case_root/runScript.py" "$cfd_case/runScript.py"
cp "$case_root/system/mapFieldsDict" "$cfd_case/system/mapFieldsDict"

cd "$cfd_case"
foamDictionary system/controlDict -entry startFrom -set startTime >/dev/null
foamDictionary system/controlDict -entry startTime -set 0 >/dev/null
foamDictionary system/controlDict -entry endTime -set "$end_time" >/dev/null
foamDictionary system/controlDict -entry writeInterval -set "$write_interval" >/dev/null
foamDictionary system/controlDict -entry purgeWrite -set 5 >/dev/null
mapFields "$case_root" -sourceTime 0 -mapMethod cellPointInterpolate \
    -noFunctionObjects > "$validation_dir/mapFields.log" 2>&1

foamDictionary system/decomposeParDict \
    -entry numberOfSubdomains -set "$n_procs" >/dev/null

export OMP_NUM_THREADS=1
export OPENBLAS_NUM_THREADS=1
export MKL_NUM_THREADS=1
export NUMEXPR_NUM_THREADS=1
export ENABLE_STALL_SLOPE_CONSTRAINT=0
export PRIMAL_MODE=strict

mpirun --use-hwthread-cpus --bind-to none -np "$n_procs" \
    python runScript.py -task run_primary \
    2>&1 | tee "$validation_dir/primal.log"

python "$case_root/mesh/structured/compare_primal.py" \
    --primary "$cfd_case/logs/primary_state.json" \
    --root "$case_root" \
    --mesh-summary "$cfd_case/mesh_summary.json" \
    --output "$validation_dir/comparison.json" \
    > "$validation_dir/comparison.log" 2>&1

echo "Structured primary validation completed: $validation_dir"
