#!/usr/bin/env bash
# jony1 host: incompressible production polar stream. $1 = A|B (list_ip$1.txt), root = $2. 6 ranks, cap 16000,
# cold start from the incompressible 0.orig (DAFOAM_SEED=none), current master sources in $2/src.
R=$2
img=dafoam/opt-packages:v5.1.0-geograd-stallguard-gmsh
gid=$(docker run --rm $img getent group dafoamuser | awk -F: '{print $3}')
docker rm "codex-ipolar-$1" >/dev/null 2>&1 || true
docker run -d --name "codex-ipolar-$1" --memory 24g --memory-swap 24g --shm-size 8g \
  --user $(id -u):$(id -g) --group-add $gid --env HOME=/home/dafoamuser --env OMP_NUM_THREADS=1 --env MALLOC_ARENA_MAX=2 \
  --env N_PROCS=6 --env DAFOAM_BIND=0 --env PRIMAL_CAP=16000 --env CASE_TIMEOUT=28800 --env DAFOAM_SEED=none \
  --env FLOW_MODEL=incompressible --env STUDY_ROOT=/root_study \
  --volume $R:/root_study --workdir /root_study --entrypoint bash $img \
  -c "bash /root_study/study/quick_polar.sh /root_study/study/list_ip$1.txt >> /root_study/logs/ipolar_$1.out 2>&1"
