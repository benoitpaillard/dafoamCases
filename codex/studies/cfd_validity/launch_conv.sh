#!/usr/bin/env bash
# jony3 host: $1 = conv variant, $2 = script (quick_conv.sh); NP env = ranks (default 12), cap 20000
R=/home/jony/dafoamRuns/codex_cfd_validity_20261202T150820Z
img=dafoam/opt-packages:v5.1.0-geograd-stallguard-gmsh
gid=$(docker run --rm $img getent group dafoamuser | awk -F: '{print $3}')
docker rm "codex-cfd-validity-conv-$1" >/dev/null 2>&1 || true
docker run -d --name "codex-cfd-validity-conv-$1" --memory 24g --memory-swap 24g --shm-size 8g \
  --user $(id -u):$(id -g) --group-add $gid --env HOME=/home/dafoamuser --env OMP_NUM_THREADS=1 --env MALLOC_ARENA_MAX=2 \
  --env N_PROCS=${NP:-12} --env DAFOAM_BIND=0 --env PRIMAL_CAP=20000 --env CASE_TIMEOUT=28800 --env STUDY_ROOT=/root_study \
  --volume $R:/root_study --workdir /root_study --entrypoint bash $img \
  -c "bash /root_study/study/${2:-quick_p2b.sh} $1 >> /root_study/logs/conv_$1.out 2>&1"
