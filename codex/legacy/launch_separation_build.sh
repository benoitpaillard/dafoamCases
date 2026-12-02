#!/usr/bin/env bash
set -euo pipefail

case_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
builder_name="dafoam-v5.1-stallguard-builder"
base_image="${DAFOAM_BASE_IMAGE:-dafoam/opt-packages:v5.1.0-geograd}"
build_jobs="${DAFOAM_BUILD_JOBS:-16}"

if [[ ! "$build_jobs" =~ ^[1-9][0-9]*$ ]]; then
    echo "DAFOAM_BUILD_JOBS must be a positive integer, got: $build_jobs" >&2
    exit 2
fi

if docker container inspect "$builder_name" >/dev/null 2>&1; then
    state="$(docker inspect "$builder_name" --format '{{.State.Status}}')"
    exit_code="$(docker inspect "$builder_name" --format '{{.State.ExitCode}}')"
    if [[ "$state" == "running" ]]; then
        echo "Separation-image builder is already running."
        exit 0
    fi
    if [[ "$state" == "exited" && "$exit_code" == "0" ]]; then
        echo "The separation-image build already succeeded; run ./legacy/finalize_separation_build.sh." >&2
        exit 4
    fi
    echo "Removing the previous failed builder container ($state, exit $exit_code)."
    docker rm "$builder_name" >/dev/null
fi

if ! docker image inspect "$base_image" >/dev/null 2>&1; then
    echo "Required base image $base_image is unavailable." >&2
    exit 3
fi

builder_id="$(docker run -d \
    --name "$builder_name" \
    --shm-size 8g \
    --user root \
    --env DAFOAM_BUILD_JOBS="$build_jobs" \
    --volume "$case_dir/docker/separation_constraint:/patch:ro" \
    "$base_image" \
    bash -c '/patch/install_wall_shear_constraint.sh')"

echo "Started daemon-owned DAFoam stall-guard builder $builder_name ($builder_id)."
echo "Build parallelism: $build_jobs jobs (bounded independently of solver MPI ranks)."
echo "It will continue independently of this terminal session."
echo "Status: ./legacy/status_separation_build.sh"
