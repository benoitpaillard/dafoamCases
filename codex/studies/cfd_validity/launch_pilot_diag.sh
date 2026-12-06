#!/usr/bin/env bash
# Host-side: adjoint diagnostic after the Dec 6 pilot (user decision "Diagnostic ciblé").
#   D1 pilot_d1_noprobe10 : high lift only (ENABLE_STALL_SLOPE_CONSTRAINT=0), 10 deg -> scenario-sharing test
#   D2 pilot_d2_gmres1e10 : both scenarios, 10 deg, GMRES rel tol 1e-10 -> adjoint solve accuracy
#   D3 pilot_d3_noprobe9  : high lift only at 9 deg -> the probe's CL derivative without a shared solver
# Each stream: 8 ranks, residual 1e-8, cap 16000, Mantle +1, base leg + full Jacobian. $1 = study root.
R=$1
img=dafoam/opt-packages:v5.1.0-geograd-stallguard-gmsh
gid=$(docker run --rm $img getent group dafoamuser | awk -F: '{print $3}')
S=/root_study/study
run() {  # name case aoa probe gmres
    docker rm "$1" >/dev/null 2>&1 || true
    docker run -d --name "$1" --memory 24g --memory-swap 24g --shm-size 8g \
      --user $(id -u):$(id -g) --group-add $gid --env HOME=/home/dafoamuser --env OMP_NUM_THREADS=1 --env MALLOC_ARENA_MAX=2 \
      --env N_PROCS=8 --env PRIMAL_CAP=16000 --env CASE_TIMEOUT=36000 --env FLOW_MODEL=incompressible \
      --env STUDY_ROOT=/root_study --env PILOT_MESH=m_d100_p1 --env PILOT_AOA=$3 --env PILOT_RES_TOL=1.0e-8 \
      --env ENABLE_STALL_SLOPE_CONSTRAINT=$4 --env ADJ_GMRES_REL_TOL=$5 \
      --volume $R:/root_study --workdir /root_study --entrypoint bash $img \
      -c "bash $S/quick_pilot.sh $2 derivative-totals $S/pilot_point_totals.json >> /root_study/logs/$2.out 2>&1"
}
run codex-pilot-d1 pilot_d1_noprobe10 10 0 1.0e-6
run codex-pilot-d2 pilot_d2_gmres1e10 10 1 1.0e-10
run codex-pilot-d3 pilot_d3_noprobe9 9 0 1.0e-6
