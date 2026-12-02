#!/usr/bin/env bash
set -euo pipefail

case_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
base_image="${DAFOAM_BASE_IMAGE:-dafoam/opt-packages:v5.1.0}"
builder_name="dafoam-v5.1-geograd-builder"
log_file="$case_dir/logs/geograd-build.log"
exit_file="$case_dir/logs/geograd-build.exit"

if ! docker image inspect "$base_image" >/dev/null 2>&1; then
    echo "Required base image '$base_image' is not installed." >&2
    exit 2
fi

if docker container inspect "$builder_name" >/dev/null 2>&1; then
    state="$(docker inspect "$builder_name" --format '{{.State.Status}}')"
    if [[ "$state" == "running" ]]; then
        echo "Builder '$builder_name' is already running." >&2
        exit 3
    fi
    echo "Removing previous '$state' builder container."
    docker rm "$builder_name" >/dev/null
fi

mkdir -p "$case_dir/logs"
: > "$log_file"
: > "$exit_file"
chmod 666 "$log_file" "$exit_file"

container_id="$(docker run -d \
    --name "$builder_name" \
    --user dafoamuser \
    --env GEOGRAD_COMMIT=aad2cf59b469efc7079eb973b1ee1c86febba511 \
    --env OMP_NUM_THREADS=1 \
    --env OPENBLAS_NUM_THREADS=1 \
    --env MKL_NUM_THREADS=1 \
    --volume "$case_dir:/work" \
    "$base_image" \
    bash -lc 'set -o pipefail; /work/docker/geograd/install_geograd.sh 2>&1 | tee /work/logs/geograd-build.log; rc=${PIPESTATUS[0]}; printf "%s\n" "$rc" > /work/logs/geograd-build.exit; exit "$rc"' \
)"

echo "Started GeoGrad build in container '$builder_name' ($container_id)."
echo "Monitor with: ./legacy/status_geograd_build.sh"
