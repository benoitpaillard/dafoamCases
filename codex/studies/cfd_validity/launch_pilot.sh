#!/usr/bin/env bash
# Host-side launcher: adjoint-vs-FD pilot, two streams of PILOT_NP ranks (default 6; jony3: 8).
#   stream 1: full-Jacobian base (derivative-totals), then FD AOA / flap rotation
#   stream 2: FD mainShape[10] at 3 and 1.5 mm + base repeat
# $1 = study root (holds src/, seed/, study/, meshes/m_d100_p1).
R=$1
img=dafoam/opt-packages:v5.1.0-geograd-stallguard-gmsh
gid=$(docker run --rm $img getent group dafoamuser | awk -F: '{print $3}')
S=/root_study/study
run() {  # container-name command
    docker rm "$1" >/dev/null 2>&1 || true
    docker run -d --name "$1" --memory 24g --memory-swap 24g --shm-size 8g \
      --user $(id -u):$(id -g) --group-add $gid --env HOME=/home/dafoamuser --env OMP_NUM_THREADS=1 --env MALLOC_ARENA_MAX=2 \
      --env N_PROCS=${PILOT_NP:-6} --env PRIMAL_CAP=16000 --env CASE_TIMEOUT=36000 --env FLOW_MODEL=incompressible \
      --env STUDY_ROOT=/root_study --env PILOT_MESH=m_d100_p1 --env PILOT_AOA=10 --env PILOT_RES_TOL=1.0e-8 \
      --volume $R:/root_study --workdir /root_study --entrypoint bash $img -c "$2"
}
run codex-pilot-1 "bash $S/quick_pilot.sh pilot_totals derivative-totals $S/pilot_point_totals.json >> /root_study/logs/pilot_1.out 2>&1; bash $S/quick_pilot.sh pilot_fdB derivative-point $S/pilot_point_fdB.json >> /root_study/logs/pilot_1.out 2>&1"
run codex-pilot-2 "bash $S/quick_pilot.sh pilot_fdA derivative-point $S/pilot_point_fdA.json >> /root_study/logs/pilot_2.out 2>&1"
