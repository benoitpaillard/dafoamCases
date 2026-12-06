#!/usr/bin/env bash
# Host-side: primal/adjoint consistency test (user decision 2026-12-06 "Diagnostic de cohérence").
# Finding: DAFoam's full residual still falls 10x per decade at the 1e-8 stop, CL moves ~1e-4 cold vs warm.
#   C2a pilot_c2_tol1e10_a10 : high lift only, 10 deg, residual 1e-10, FD + adjoint
#   C2b pilot_c2_tol1e10_a9  : high lift only, 9 deg (the probe's point), residual 1e-10, FD + adjoint
#   C3  pilot_c3_lu_a10      : as D1 (1e-8) with div(phi,U) bounded Gauss linearUpwind grad(U) (no V limiter)
# 8 ranks each, cap 24000, derivative-totals (totals at the final warm base leg). $1 = study root.
R=$1
img=dafoam/opt-packages:v5.1.0-geograd-stallguard-gmsh
gid=$(docker run --rm $img getent group dafoamuser | awk -F: '{print $3}')
S=/root_study/study
run() {  # container case aoa tol point [hook]
    docker rm "$1" >/dev/null 2>&1 || true
    local extra=()
    [[ -n "${6:-}" ]] && extra=(--env FLOW_MODEL_PREPARE=0 --env "PILOT_HOOK=$6")
    docker run -d --name "$1" --memory 24g --memory-swap 24g --shm-size 8g \
      --user $(id -u):$(id -g) --group-add $gid --env HOME=/home/dafoamuser --env OMP_NUM_THREADS=1 --env MALLOC_ARENA_MAX=2 \
      --env N_PROCS=8 --env PRIMAL_CAP=24000 --env CASE_TIMEOUT=36000 --env FLOW_MODEL=incompressible \
      --env STUDY_ROOT=/root_study --env PILOT_MESH=m_d100_p1 --env PILOT_AOA=$3 --env PILOT_RES_TOL=$4 \
      --env ENABLE_STALL_SLOPE_CONSTRAINT=0 --env ADJ_GMRES_REL_TOL=1.0e-8 "${extra[@]}" \
      --volume $R:/root_study --workdir /root_study --entrypoint bash $img \
      -c "bash $S/quick_pilot.sh $2 derivative-totals $S/$5 >> /root_study/logs/$2.out 2>&1"
}
run codex-pilot-c2a pilot_c2_tol1e10_a10 10 1.0e-10 pilot_point_c2.json
run codex-pilot-c2b pilot_c2_tol1e10_a9 9 1.0e-10 pilot_point_c2.json
run codex-pilot-c3 pilot_c3_lu_a10 10 1.0e-8 pilot_point_c3.json \
    "sed -i 's/bounded Gauss linearUpwindV grad(U)/bounded Gauss linearUpwind grad(U)/' system/fvSchemes && grep -q 'bounded Gauss linearUpwind grad(U)' system/fvSchemes"
