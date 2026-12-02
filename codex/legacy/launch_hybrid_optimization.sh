#!/usr/bin/env bash
set -euo pipefail

case_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$case_dir"

# The local benchmark selected 16 physical-core ranks for this 2-D case.
# Keep this overridable so the same launcher remains portable.
if [[ -z "${N_PROCS:-}" ]] && [[ -f logs/optimal_mpi_ranks ]]; then
    read -r N_PROCS < logs/optimal_mpi_ranks
fi
export N_PROCS="${N_PROCS:-16}"
export MPI_BIND_TO_CORES="${MPI_BIND_TO_CORES:-1}"

export DAFOAM_IMAGE="${DAFOAM_IMAGE:-dafoam/opt-packages:v5.1.0-geograd-stallguard-gmsh}"
export MESH_BACKEND=snappy
export EXPLORATION_MESH_BACKEND=snappy
export VALIDATION_MESH_BACKEND=body_fitted_full_quad
export RECOVERY_VALIDATION_MESH_BACKEND="${RECOVERY_VALIDATION_MESH_BACKEND:-$VALIDATION_MESH_BACKEND}"
launch_mode="${1:-optimize}"
case "$launch_mode" in
    optimize)
        export JOINT_START_MODE="${JOINT_START_MODE:-analytic}"
        case "$JOINT_START_MODE" in
            analytic) launch_stage=joint-remesh-fresh ;;
            current) launch_stage=joint-remesh-continue ;;
            *) echo "JOINT_START_MODE must be analytic or current." >&2; exit 2 ;;
        esac
        ;;
    recover)
        export JOINT_START_MODE=current
        launch_stage=joint-remesh-recover
        ;;
    *) echo "Usage: $0 [optimize|recover]" >&2; exit 2 ;;
esac

# Take several cheap optimizer steps on one differentiable snappy topology,
# then rebase only a screened finalist onto the deterministic body-fitted mesh.
export REMESH_MAX_MAJOR="${REMESH_MAX_MAJOR:-3}"
export MESH_VIOLATION_PATIENCE="${MESH_VIOLATION_PATIENCE:-1}"
export VALIDATION_MAX_CANDIDATES="${VALIDATION_MAX_CANDIDATES:-8}"
export VALIDATION_TWO_TIER_SCREENING=1
export VALIDATION_SCREEN_STRICT_BLOCKS="${VALIDATION_SCREEN_STRICT_BLOCKS:-1}"
export VALIDATION_STRICT_BLOCKS="${VALIDATION_STRICT_BLOCKS:-2}"
export VALIDATION_FINALIST_COUNT="${VALIDATION_FINALIST_COUNT:-3}"
export VALIDATION_BACKTRACK_STEPS="${VALIDATION_BACKTRACK_STEPS:-4}"
export VALIDATION_RECOVERY_TARGETS="${VALIDATION_RECOVERY_TARGETS:-1}"
export VALIDATION_SYMMETRIC_PROBE_TARGETS="${VALIDATION_SYMMETRIC_PROBE_TARGETS:-1}"
export VALIDATION_RUN_COLD_DIAGNOSTIC="${VALIDATION_RUN_COLD_DIAGNOSTIC:-0}"
export VALIDATION_ALLOW_FORCE_STABLE_STRICT=1

# Begin with useful but conservative local steps. The trust-region agreement
# logic expands these only after fresh-mesh lift confirms the optimizer model.
export TRUST_MAIN_INITIAL="${TRUST_MAIN_INITIAL:-0.003}"
export TRUST_FLAP_INITIAL="${TRUST_FLAP_INITIAL:-0.002}"
export TRUST_AOA_INITIAL="${TRUST_AOA_INITIAL:-0.75}"
export TRUST_ROTATION_INITIAL="${TRUST_ROTATION_INITIAL:-1.5}"
export TRUST_TRANSLATION_INITIAL="${TRUST_TRANSLATION_INITIAL:-0.001}"
export TRUST_MAIN_MAX="${TRUST_MAIN_MAX:-0.045}"
export TRUST_FLAP_MAX="${TRUST_FLAP_MAX:-0.025}"

exec ./launch.sh "$launch_stage"
