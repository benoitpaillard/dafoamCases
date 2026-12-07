#!/usr/bin/env bash
# Host-side: CL roughness source search, round 2 (user decision 2026-12-07 "Lisser d'abord le CL").
# Round 1 (launch_pilot_r.sh): R1 tight Spalding reproduces the baseline ripple to 1e-6 (wall function
# excluded); R2 vanAlbadaV stalls at 1e-5; R3/R4 (U and p both fixed on the far field) diverge
# (over-specified pressure problem, setup error).
#   R5 pilot_r5_upwind_a10    : div(phi,U) bounded Gauss upwind (first order: removes the linearUpwindV
#                               limiter, keeps only upwind-direction switches); diagnostic only
#   R6 pilot_r6_farfield_a10  : far-field U, nuTilda fixedValue, p fixedGradient 0 (DAFoam rejects zeroGradient there) + SIMPLE pRefCell 0 /
#                               pRefValue 0 (no inletOutlet flux-sign switch); diagnostic only
# 8 ranks each, cap 24000, derivative-point, 10 deg, residual 1e-10, pilot_point_sweep.json. $1 = study root.
R=$1
img=dafoam/opt-packages:v5.1.0-geograd-stallguard-gmsh
gid=$(docker run --rm $img getent group dafoamuser | awk -F: '{print $3}')
S=/root_study/study
H5="sed -i 's/bounded Gauss linearUpwindV grad(U)/bounded Gauss upwind/' system/fvSchemes && grep -q 'div(phi,U) *bounded Gauss upwind;' system/fvSchemes"
H6="sed -i 's/type *inletOutlet;/type fixedValue;/' 0/U 0/nuTilda && ! grep -q inletOutlet 0/U 0/nuTilda \
 && foamDictionary 0/p -entry boundaryField/inout -set '{ type fixedGradient; gradient uniform 0; }' >/dev/null \
 && foamDictionary system/fvSolution -entry SIMPLE/pRefCell -add 0 >/dev/null \
 && foamDictionary system/fvSolution -entry SIMPLE/pRefValue -add 0 >/dev/null \
 && foamDictionary 0/p -entry boundaryField/inout/type -value | grep -q fixedGradient"
run() {  # container case hook
    docker rm "$1" >/dev/null 2>&1 || true
    docker run -d --name "$1" --memory 24g --memory-swap 24g --shm-size 8g \
      --user $(id -u):$(id -g) --group-add $gid --env HOME=/home/dafoamuser --env OMP_NUM_THREADS=1 --env MALLOC_ARENA_MAX=2 \
      --env N_PROCS=8 --env PRIMAL_CAP=24000 --env CASE_TIMEOUT=43200 --env FLOW_MODEL=incompressible \
      --env STUDY_ROOT=/root_study --env PILOT_MESH=m_d100_p1 --env PILOT_AOA=10 --env PILOT_RES_TOL=1.0e-10 \
      --env ENABLE_STALL_SLOPE_CONSTRAINT=0 --env FLOW_MODEL_PREPARE=0 --env "PILOT_HOOK=$3" \
      --volume $R:/root_study --workdir /root_study --entrypoint bash $img \
      -c "bash $S/quick_pilot.sh $2 derivative-point $S/pilot_point_sweep.json >> /root_study/logs/$2.out 2>&1"
}
[[ "${ONLY_R6:-0}" == 1 ]] || run codex-pilot-r5 pilot_r5_upwind_a10 "$H5"
run codex-pilot-r6 pilot_r6_farfield_a10 "$H6"
