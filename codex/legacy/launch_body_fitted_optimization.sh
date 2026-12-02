#!/usr/bin/env bash
set -euo pipefail

case_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$case_dir"

mesh_pointer="logs/structured-mesh-trial.path"
if [[ ! -s "$mesh_pointer" ]]; then
    echo "No completed body-fitted mesh trial is recorded." >&2
    exit 2
fi
mesh_run="$(<"$mesh_pointer")"
mesh_summary="$mesh_run/case/mesh_summary.json"
python3 - "$mesh_summary" <<'PY'
import json
import sys

summary = json.load(open(sys.argv[1], encoding="utf-8"))
topology = summary.get("body_fitted_topology") or {}
core = topology.get("outer_core_cells") or {}
errors = []
if not summary.get("valid"):
    errors.append("trial mesh is not valid")
if topology.get("generator") != "two_continuous_body_fitted_ogrids_v1":
    errors.append("trial does not contain the two continuous O-grid topology")
if topology.get("structured_zones") != 2:
    errors.append("trial does not contain exactly two O-grid zones")
if not topology.get("conformal_outer_core_interface"):
    errors.append("O-grid/core interface is not conformal")
if topology.get("overset") or topology.get("ami"):
    errors.append("trial unexpectedly uses overset or AMI")
if int(core.get("triangles", -1)) != 0 or int(core.get("quadrilaterals", 0)) <= 0:
    errors.append("outer core is not fully quadrilateral")
if int((summary.get("gmsh_elements") or {}).get("non_hexahedral_volume_cells", 0)):
    errors.append("trial contains non-hexahedral volume cells")
if errors:
    raise SystemExit("Refusing optimization: " + "; ".join(errors))
PY

default_ranks="$(lscpu -p=CORE,SOCKET | awk -F, '!/^#/ {print $1 "," $2}' | sort -u | wc -l)"

echo "Launching fresh all-hexahedral body-fitted optimization from analytic CAD."
echo "Validated mesh prototype: $mesh_run"
echo "Every remesh candidate must pass the same topology and quality gate."

DAFOAM_IMAGE="${DAFOAM_IMAGE:-dafoam/opt-packages:v5.1.0-geograd-stallguard-gmsh}" \
MESH_BACKEND=body_fitted_full_quad \
STRUCTURED_MESH_THREADS="${STRUCTURED_MESH_THREADS:-1}" \
MESH_SKEWNESS_MAX="${MESH_SKEWNESS_MAX:-4.0}" \
MESH_NONORTHO_MAX="${MESH_NONORTHO_MAX:-70.0}" \
N_PROCS="${N_PROCS:-$default_ranks}" \
MPI_BIND_TO_CORES="${MPI_BIND_TO_CORES:-1}" \
TRUST_MAIN_INITIAL="${TRUST_MAIN_INITIAL:-0.0015}" \
TRUST_FLAP_INITIAL="${TRUST_FLAP_INITIAL:-0.0010}" \
TRUST_MAIN_MAX="${TRUST_MAIN_MAX:-0.003}" \
TRUST_FLAP_MAX="${TRUST_FLAP_MAX:-0.002}" \
TRUST_AOA_INITIAL="${TRUST_AOA_INITIAL:-0.5}" \
TRUST_ROTATION_INITIAL="${TRUST_ROTATION_INITIAL:-1.0}" \
TRUST_TRANSLATION_INITIAL="${TRUST_TRANSLATION_INITIAL:-0.0005}" \
TRUST_AOA_MAX="${TRUST_AOA_MAX:-2.0}" \
TRUST_ROTATION_MAX="${TRUST_ROTATION_MAX:-4.0}" \
TRUST_TRANSLATION_MAX="${TRUST_TRANSLATION_MAX:-0.002}" \
REMESH_MAX_MAJOR="${REMESH_MAX_MAJOR:-1}" \
MESH_VIOLATION_PATIENCE="${MESH_VIOLATION_PATIENCE:-1}" \
MESH_VIOLATION_RELATIVE_LIMIT="${MESH_VIOLATION_RELATIVE_LIMIT:-0.02}" \
JOINT_START_MODE=analytic \
./launch.sh joint-remesh-fresh
