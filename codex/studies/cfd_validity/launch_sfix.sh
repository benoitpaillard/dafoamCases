#!/usr/bin/env bash
# jony3 host: $1 = mantle (24 ranks, cap 16000) | sdiag (24 ranks)
R=/home/jony/dafoamRuns/codex_cfd_validity_20261202T150820Z
img=dafoam/opt-packages:v5.1.0-geograd-stallguard-gmsh
gid=$(docker run --rm $img getent group dafoamuser | awk -F: '{print $3}')
docker rm "codex-cfd-validity-p2b-$1" >/dev/null 2>&1 || true
docker run -d --name "codex-cfd-validity-p2b-$1" --memory 64g --memory-swap 64g --shm-size 8g \
  --user $(id -u):$(id -g) --group-add $gid --env HOME=/home/dafoamuser --env OMP_NUM_THREADS=1 --env MALLOC_ARENA_MAX=2 \
  --env N_PROCS=24 --env DAFOAM_BIND=0 --env PRIMAL_CAP=16000 --env CASE_TIMEOUT=28800 --env STUDY_ROOT=/root_study \
  --volume $R:/root_study --workdir /root_study --entrypoint bash $img \
  -c "bash /root_study/study/${2:-quick_p2b.sh} $1 >> /root_study/logs/p2b_$1.out 2>&1"
