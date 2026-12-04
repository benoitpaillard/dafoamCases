#!/usr/bin/env bash
# jony3 host: wait for the Mantle plan container to exit, then start the Mantle unsteady run.
R=/home/jony/dafoamRuns/codex_cfd_validity_20261202T150820Z
while docker ps --format '{{.Names}}' | grep -q '^codex-cfd-validity-mantle$'; do sleep 60; done
img=dafoam/opt-packages:v5.1.0-geograd-stallguard-gmsh
gid=$(docker run --rm $img getent group dafoamuser | awk -F: '{print $3}')
docker run -d --name codex-cfd-validity-munsteady --memory 32g --memory-swap 32g --shm-size 8g \
  --user $(id -u):$(id -g) --group-add $gid --env HOME=/home/dafoamuser --env OMP_NUM_THREADS=1 --env MALLOC_ARENA_MAX=2 \
  --env N_PROCS=16 --env STUDY_ROOT=/root_study --volume $R:/root_study --workdir /root_study --entrypoint bash $img \
  -c 'bash /root_study/study/quick_munsteady.sh > /root_study/logs/munsteady.out 2>&1'
