#!/usr/bin/env bash
# Host-side (jony3): fresh study root for the NLR7301 scheme validation, then one detached container.
# Root = current codex sources (pilot root src, incompressible flow_models), Mantle prototype and
# mesh_study from the CFD-validity root, current study scripts. $1 = new root, $2 = pilot root, $3 = validity root.
set -e
R=$1 P=$2 V=$3
mkdir -p "$R/logs" "$R/meshes" "$R/cases_nlr"
cp -a "$P/src" "$R/src"; cp -a "$P/seed" "$R/seed"; cp -a "$P/study" "$R/study"
cp -a "$V/mesh_study" "$R/mesh_study"; cp -a "$V/home" "$R/home"
img=dafoam/opt-packages:v5.1.0-geograd-stallguard-gmsh
gid=$(docker run --rm $img getent group dafoamuser | awk -F: '{print $3}')
docker rm codex-nlr7301 >/dev/null 2>&1 || true
docker run -d --name codex-nlr7301 --memory 48g --memory-swap 48g --shm-size 8g \
  --user $(id -u):$(id -g) --group-add $gid --env HOME=/home/dafoamuser --env OMP_NUM_THREADS=1 --env MALLOC_ARENA_MAX=2 \
  --env N_PROCS=8 --env NLR_PARALLEL=${NLR_PARALLEL:-3} --env STUDY_ROOT=/root_study \
  --volume $R:/root_study --workdir /root_study --entrypoint bash $img \
  -c "bash /root_study/study/nlr7301/run_nlr.sh >> /root_study/logs/nlr.out 2>&1"
