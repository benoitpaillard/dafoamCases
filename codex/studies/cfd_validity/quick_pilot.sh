#!/usr/bin/env bash
# Adjoint-vs-FD pilot on the retained production mesh (user decision 2026-12-05:
# Mantle +1, ±100 m ring, incompressible DASimpleFoam, +2 kept as a control).
# Runs INSIDE the solver image with the study root at /root_study.
# Usage: quick_pilot.sh NAME TASK POINTFILE   (TASK = derivative-totals | derivative-point)
# Case = production sources ($ROOT/src) + Oct 5 CAD + the separated FFD
# (studies/adaptive_topology/ffd, user decision 2026-11-11), cold start from
# the incompressible 0.orig, residual-only stopping at PILOT_RES_TOL (1e-8
# diagnostic, user decision 2026-11-11), cap $CAP. IDWarp rotations off (default).
STUDY_LIB_ONLY=1 source /root_study/study/run_study.sh
name="$1"; task="$2"; point="$3"
mesh="${PILOT_MESH:-m_d100_p1}"; aoa="${PILOT_AOA:-10}"; tol="${PILOT_RES_TOL:-1.0e-8}"
d="$ROOT/cases/$name"
[[ -f "$d/derivative.json" ]] && { say "skip $name (done)"; exit 0; }
[[ -f "$ROOT/meshes/$mesh/.ok" ]] || { say "pilot $name: mesh $mesh missing"; exit 1; }
say "pilot $name: $task mesh=$mesh aoa=$aoa tol=$tol np=$NP cap=$CAP"
rm -rf "$d"; copy_src "$d"
t0=$SECONDS; rc=0
(
    set -e
    cd "$d"
    cp -a studies/adaptive_topology/ffd/twoElementFFD_separated_snappy_control_20261005.xyz FFD/twoElementFFD.xyz
    sha256sum FFD/twoElementFFD.xyz cad/geometry.json > logs/pilot_inputs.sha256
    cp "$point" logs/derivative_point.json
    cp -a "$ROOT/meshes/$mesh/constant/polyMesh" constant/polyMesh
    cp -a 0.orig 0
    $CFDV setu --file 0/U --aoa "$aoa"
    foamDictionary system/controlDict -entry endTime -set "$CAP" > /dev/null
    # writeInterval must follow the cap: an intermediate write (default 4000) survives
    # deletePrevPrimalSolTime and makes the second scenario's adjoint renameSolution
    # fail ("0.0001 already exists"), as in the first pilot_totals (2026-12-05).
    foamDictionary system/controlDict -entry writeInterval -set "$CAP" > /dev/null
    # optional study-only case edit (recorded); needs FLOW_MODEL_PREPARE=0 to survive workflow.sh
    if [[ -n "${PILOT_HOOK:-}" ]]; then echo "$PILOT_HOOK" > logs/pilot_hook.txt; eval "$PILOT_HOOK"; fi
    touch twoElement.foam
    printf '{"case":"%s","task":"%s","mesh":"%s","aoa_deg":%s,"res_tol":%s,"cap":%s,"ranks":%s,"flow_model":"%s","ffd":"separated_snappy_control_20261005","stall_probe":"%s","gmres_rel_tol":"%s"}\n' \
        "$name" "$task" "$mesh" "$aoa" "$tol" "$CAP" "$NP" "${FLOW_MODEL:-incompressible}" "${ENABLE_STALL_SLOPE_CONSTRAINT:-1}" "${ADJ_GMRES_REL_TOL:-1.0e-6}" > meta.json
    BASELINE_AOA="$aoa" PRIMAL_STOP_POLICY=residual PRIMAL_MIN_RES_TOL="$tol" N_PROCS="$NP" MPI_BIND_TO_CORES=0 \
    DERIVATIVE_POINT_FILE="$d/logs/derivative_point.json" DERIVATIVE_OUTPUT="$d/derivative.json" \
        timeout "$CASE_TIMEOUT" ./workflow.sh "$task" > logs/run.log 2>&1 </dev/null
) || rc=$?
rm -rf "$d"/processor* "$d"/dRdWColoring_*
say "pilot $name exit=$rc wall=$((SECONDS - t0))s output=$([[ -f $d/derivative.json ]] && echo yes || echo NO)"
exit $rc
