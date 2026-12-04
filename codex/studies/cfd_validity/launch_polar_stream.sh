#!/usr/bin/env bash
# jony3 host: start one polar stream ($1 = snappy|mantle), optionally after container $2 exits.
R=/home/jony/dafoamRuns/codex_cfd_validity_20261202T150820Z
if [[ -n "${2:-}" ]]; then while docker ps --format '{{.Names}}' | grep -q "^$2\$"; do sleep 60; done; fi
img=dafoam/opt-packages:v5.1.0-geograd-stallguard-gmsh
gid=$(docker run --rm $img getent group dafoamuser | awk -F: '{print $3}')
docker rm "codex-cfd-validity-polar-$1" >/dev/null 2>&1 || true
docker run -d --name "codex-cfd-validity-polar-$1" --memory 16g --memory-swap 16g --shm-size 4g \
  --user $(id -u):$(id -g) --group-add $gid --env HOME=/home/dafoamuser --env OMP_NUM_THREADS=1 --env MALLOC_ARENA_MAX=2 \
  --env N_PROCS=8 --env STUDY_ROOT=/root_study --volume $R:/root_study --workdir /root_study --entrypoint bash $img \
  -c "bash /root_study/study/quick_polar.sh /root_study/study/list_$1.txt >> /root_study/logs/polar_$1.out 2>&1"
