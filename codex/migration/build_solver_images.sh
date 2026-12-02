#!/usr/bin/env bash
# Deliberately does not launch an optimization after building the images.
set -euo pipefail
case_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
base_image="${DAFOAM_BASE_IMAGE:-dafoam/opt-packages:v5.1.0}"
build_jobs="${DAFOAM_BUILD_JOBS:-16}"
if [[ ! "$build_jobs" =~ ^[1-9][0-9]*$ ]]; then
    echo "DAFOAM_BUILD_JOBS must be a positive integer." >&2
    exit 2
fi
if ! command -v docker >/dev/null || ! docker info >/dev/null 2>&1; then
    echo "A functional Docker Engine accessible to this user is required." >&2
    exit 3
fi
if ! docker image inspect "$base_image" >/dev/null 2>&1; then
    echo "Required base image is missing: $base_image" >&2
    echo "Install it first with: docker pull $base_image" >&2
    exit 3
fi
docker build --build-arg "DAFOAM_BASE_IMAGE=$base_image" \
    --tag dafoam/opt-packages:v5.1.0-geograd "$case_dir/docker/geograd"
docker build --build-arg "DAFOAM_BUILD_JOBS=$build_jobs" \
    --tag dafoam/opt-packages:v5.1.0-geograd-stallguard \
    "$case_dir/docker/separation_constraint"
docker build --tag dafoam/opt-packages:v5.1.0-geograd-stallguard-gmsh \
    "$case_dir/docker/structured_mesh"
echo "All three images built. No simulation was launched."
