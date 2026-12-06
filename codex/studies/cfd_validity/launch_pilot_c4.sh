#!/usr/bin/env bash
# Host-side: FD step refinement (user decision 2026-12-06 "Trancher l'origine").
# Finding (C2, residual 1e-10): CL adjoint still differs from FD (5 % main10 / 23 % AOA at 10 deg,
# 28-44 % main10 at 9 deg) while separation adjoints verify; noise 1e-6. Question: does FD tend to the
# adjoint as h -> 0 (non-smooth response) or not (CL-specific partial error)? CD adjoint added as a
# second force function (DERIVATIVE_EXTRA_OF).
#   C4a pilot_c4_steps_a10 : 10 deg, residual 1e-10, main10 +-0.75/+-0.375 mm, AOA +-0.1/+-0.05 deg
#   C4b pilot_c4_steps_a9  : same at 9 deg
# 8 ranks each, cap 24000, derivative-totals (totals at the final warm base leg). $1 = study root.
R=$1
img=dafoam/opt-packages:v5.1.0-geograd-stallguard-gmsh
gid=$(docker run --rm $img getent group dafoamuser | awk -F: '{print $3}')
S=/root_study/study
run() {  # container case aoa tol point
    docker rm "$1" >/dev/null 2>&1 || true
    docker run -d --name "$1" --memory 24g --memory-swap 24g --shm-size 8g \
      --user $(id -u):$(id -g) --group-add $gid --env HOME=/home/dafoamuser --env OMP_NUM_THREADS=1 --env MALLOC_ARENA_MAX=2 \
      --env N_PROCS=8 --env PRIMAL_CAP=24000 --env CASE_TIMEOUT=43200 --env FLOW_MODEL=incompressible \
      --env STUDY_ROOT=/root_study --env PILOT_MESH=m_d100_p1 --env PILOT_AOA=$3 --env PILOT_RES_TOL=$4 \
      --env ENABLE_STALL_SLOPE_CONSTRAINT=0 --env ADJ_GMRES_REL_TOL=1.0e-8 \
      --env DERIVATIVE_EXTRA_OF=high_lift.aero_post.CD \
      --volume $R:/root_study --workdir /root_study --entrypoint bash $img \
      -c "bash $S/quick_pilot.sh $2 derivative-totals $S/$5 >> /root_study/logs/$2.out 2>&1"
}
run codex-pilot-c4a pilot_c4_steps_a10 10 1.0e-10 pilot_point_c4.json
run codex-pilot-c4b pilot_c4_steps_a9 9 1.0e-10 pilot_point_c4.json
