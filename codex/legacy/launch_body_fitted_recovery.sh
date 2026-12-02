#!/usr/bin/env bash
set -euo pipefail

case_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$case_dir"

if [[ ! -f logs/staged_run_dir ]] || [[ ! -d "$(<logs/staged_run_dir)" ]]; then
    echo "No interrupted iterative run is recorded in logs/staged_run_dir." >&2
    exit 2
fi

default_ranks="$(lscpu -p=CORE,SOCKET | awk -F, '!/^#/ {print $1 "," $2}' | sort -u | wc -l)"
echo "Recovering $(<logs/staged_run_dir), then continuing from its highest restartable result."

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
./launch.sh joint-remesh-recover
