#!/usr/bin/env bash
set -euo pipefail

case_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$case_dir"

builder_name="dafoam-v5.1-stallguard-builder"
target_image="${DAFOAM_SEPARATION_IMAGE:-dafoam/opt-packages:v5.1.0-geograd-stallguard}"
n_procs="${N_PROCS:-16}"
start_aoa="${FRESH_SHAPE_AOA:-6.0}"

./validate_workflow.sh

if ! docker container inspect "$builder_name" >/dev/null 2>&1; then
    echo "Builder container $builder_name does not exist." >&2
    exit 2
fi
state="$(docker inspect "$builder_name" --format '{{.State.Status}}')"
exit_code="$(docker inspect "$builder_name" --format '{{.State.ExitCode}}')"
if [[ "$state" != "exited" || "$exit_code" != "0" ]]; then
    echo "Builder is not ready: state=$state exit=$exit_code" >&2
    exit 3
fi

echo "Committing the compiled DAFoam libraries to $target_image"
docker commit \
    --change 'USER root' \
    --change 'LABEL org.opencontainers.image.title="DAFoam v5.1.0 with GeoGrad and robust stall guard"' \
    "$builder_name" "$target_image" >/dev/null

dafoam_gid="$(docker run --rm "$target_image" getent group dafoamuser | awk -F: '{print $3}')"
if [[ ! "$dafoam_gid" =~ ^[0-9]+$ ]]; then
    echo "Could not resolve the dafoamuser group in $target_image." >&2
    exit 3
fi

echo "Smoke-testing separated-area and two-point stall-margin registration in MPhys"
docker run --rm \
    --user "$(id -u):$(id -g)" \
    --group-add "$dafoam_gid" \
    --env HOME=/home/dafoamuser \
    --env MPLCONFIGDIR=/tmp/matplotlib \
    --env ENABLE_SEPARATION_CONSTRAINT=1 \
    --volume "$case_dir:/work" \
    --workdir /work \
    "$target_image" \
    bash -c 'source /home/dafoamuser/dafoam/loadDAFoam.sh >/dev/null 2>&1 && python runScript.py -task setup_only'

echo "Launching a fresh constrained optimization at AOA $start_aoa deg on $n_procs MPI ranks"
DAFOAM_IMAGE="$target_image" \
N_PROCS="$n_procs" \
FRESH_SHAPE_AOA="$start_aoa" \
ENABLE_SEPARATION_CONSTRAINT=1 \
ENABLE_STALL_SLOPE_CONSTRAINT=1 \
SEPARATION_MEASURE_MODE=separatedAreaFraction \
SEPARATION_TAU_REF="${SEPARATION_TAU_REF:-1.0}" \
SEPARATION_SOFTPLUS_BETA="${SEPARATION_SOFTPLUS_BETA:-10.0}" \
MAIN_SEPARATION_LIMIT="${MAIN_SEPARATION_LIMIT:-0.30}" \
FLAP_SEPARATION_LIMIT="${FLAP_SEPARATION_LIMIT:-0.30}" \
./launch.sh joint-remesh-fresh

echo "Image finalized, smoke test passed, and constrained optimization launched."
