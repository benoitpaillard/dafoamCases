#!/usr/bin/env bash
# Host-side: rerun only the full-Jacobian base (derivative-totals) of the pilot. $1 = study root.
R=$1
img=dafoam/opt-packages:v5.1.0-geograd-stallguard-gmsh
gid=$(docker run --rm $img getent group dafoamuser | awk -F: '{print $3}')
S=/root_study/study
docker rm codex-pilot-1 >/dev/null 2>&1 || true
docker run -d --name codex-pilot-1 --memory 24g --memory-swap 24g --shm-size 8g \
  --user $(id -u):$(id -g) --group-add $gid --env HOME=/home/dafoamuser --env OMP_NUM_THREADS=1 --env MALLOC_ARENA_MAX=2 \
  --env N_PROCS=${PILOT_NP:-8} --env PRIMAL_CAP=16000 --env CASE_TIMEOUT=36000 --env FLOW_MODEL=incompressible \
  --env STUDY_ROOT=/root_study --env PILOT_MESH=m_d100_p1 --env PILOT_AOA=10 --env PILOT_RES_TOL=1.0e-8 \
  --volume $R:/root_study --workdir /root_study --entrypoint bash $img \
  -c "bash $S/quick_pilot.sh pilot_totals derivative-totals $S/pilot_point_totals.json >> /root_study/logs/pilot_1.out 2>&1"
