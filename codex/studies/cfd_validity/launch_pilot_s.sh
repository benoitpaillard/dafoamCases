#!/usr/bin/env bash
# Host-side: smooth second-order convection candidates (user decision 2026-12-07 "Tester 3 schémas lisses").
# Round 2 (R5): first-order upwind removes the CL ripple (3.8e-5 -> 3.0e-7 rms), so the linearUpwindV
# limiter is the source; unlimited linearUpwind (C3) and vanAlbadaV (R2) do not converge.
# The limited gradient gets its own name (limitedGradU) so grad(U) used by SA/stress stays Gauss linear.
#   S1 pilot_s1_venkat_a10 : div(phi,U) bounded Gauss linearUpwind limitedGradU, cellLimited<Venkatakrishnan> Gauss linear 1
#   S2 pilot_s2_cubic_a10  : same with cellLimited<cubic> 1.5 Gauss linear 1
#   S3 pilot_s3_lust_a10   : div(phi,U) bounded Gauss LUST grad(U) (75 % linear / 25 % linearUpwind, unlimited)
# 8 ranks each, cap 24000, derivative-point, 10 deg, residual 1e-10, pilot_point_sweep.json. $1 = study root.
R=$1
img=dafoam/opt-packages:v5.1.0-geograd-stallguard-gmsh
gid=$(docker run --rm $img getent group dafoamuser | awk -F: '{print $3}')
S=/root_study/study
lim() {  # $1 = limited gradient scheme
    echo "sed -i 's/bounded Gauss linearUpwindV grad(U)/bounded Gauss linearUpwind limitedGradU/' system/fvSchemes \
 && sed -i 's/gradSchemes { default Gauss linear; }/gradSchemes { default Gauss linear; limitedGradU $1; }/' system/fvSchemes \
 && grep -q 'linearUpwind limitedGradU' system/fvSchemes && grep -q 'limitedGradU $1;' system/fvSchemes"
}
H1=$(lim "cellLimited<Venkatakrishnan> Gauss linear 1")
H2=$(lim "cellLimited<cubic> 1.5 Gauss linear 1")
H3="sed -i 's/bounded Gauss linearUpwindV grad(U)/bounded Gauss LUST grad(U)/' system/fvSchemes && grep -q 'bounded Gauss LUST grad(U)' system/fvSchemes"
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
run codex-pilot-s1 pilot_s1_venkat_a10 "$H1"
run codex-pilot-s2 pilot_s2_cubic_a10 "$H2"
run codex-pilot-s3 pilot_s3_lust_a10 "$H3"
