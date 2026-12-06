#!/usr/bin/env bash
# Host-side: CL roughness source search (user decision 2026-12-07 "Lisser d'abord le CL").
# Baseline (C2 + C4, 10 deg, residual 1e-10): CL and CD ripple ~4e-5 rms about a cubic fit over
# main10 +-3 mm and AOA +-0.2 deg, 100x the repeatability, while both separations are smooth
# (monotone secants). Each variant changes ONE suspected discrete switch (R4 all three), primal only:
#   R1 pilot_r1_spalding_a10 : nutUSpaldingWallFunction tolerance 1e-10, maxIter 100 (default 0.01 / 10)
#   R2 pilot_r2_vanalbada_a10: div(phi,U) bounded Gauss vanAlbadaV (smooth limiter) for linearUpwindV
#   R3 pilot_r3_farfield_a10 : far-field U and nuTilda fixedValue (no inletOutlet flux-sign switch);
#                              diagnostic only (over-specified outflow at 100 chords)
#   R4 pilot_r4_all_a10      : R1 + R2 + R3
# 8 ranks each, cap 24000, derivative-point, 10 deg, residual 1e-10. $1 = study root.
R=$1
img=dafoam/opt-packages:v5.1.0-geograd-stallguard-gmsh
gid=$(docker run --rm $img getent group dafoamuser | awk -F: '{print $3}')
S=/root_study/study
H1="sed -i 's/type nutUSpaldingWallFunction;/type nutUSpaldingWallFunction; tolerance 1e-10; maxIter 100;/' 0/nut && grep -q 'tolerance 1e-10' 0/nut"
H2="sed -i 's/bounded Gauss linearUpwindV grad(U)/bounded Gauss vanAlbadaV/' system/fvSchemes && grep -q 'bounded Gauss vanAlbadaV' system/fvSchemes"
H3="sed -i 's/type *inletOutlet;/type fixedValue;/' 0/U 0/nuTilda && ! grep -q inletOutlet 0/U 0/nuTilda"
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
run codex-pilot-r1 pilot_r1_spalding_a10 "$H1"
run codex-pilot-r2 pilot_r2_vanalbada_a10 "$H2"
run codex-pilot-r3 pilot_r3_farfield_a10 "$H3"
run codex-pilot-r4 pilot_r4_all_a10 "$H1 && $H2 && $H3"
