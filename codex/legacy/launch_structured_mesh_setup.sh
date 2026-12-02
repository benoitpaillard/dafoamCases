#!/usr/bin/env bash
set -euo pipefail

case_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
base_image="${DAFOAM_BASE_IMAGE:-dafoam/opt-packages:v5.1.0-geograd-stallguard}"
target_image="${STRUCTURED_MESH_IMAGE:-dafoam/opt-packages:v5.1.0-geograd-stallguard-gmsh}"
builder_name="dafoam-structured-mesh-image-builder"
log_file="$case_dir/logs/structured-mesh-image-build.log"
exit_file="$case_dir/logs/structured-mesh-image-build.exit"

if ! docker image inspect "$base_image" >/dev/null 2>&1; then
    echo "Required base image '$base_image' is not installed." >&2
    exit 2
fi

if docker container inspect "$builder_name" >/dev/null 2>&1; then
    state="$(docker inspect --format '{{.State.Status}}' "$builder_name")"
    if [[ "$state" == "running" ]]; then
        echo "Structured-mesh image build is already running in '$builder_name'." >&2
        exit 3
    fi
    echo "Removing previous '$state' builder container."
    docker rm "$builder_name" >/dev/null
fi

mkdir -p "$case_dir/logs"
: > "$log_file"
rm -f -- "$exit_file"
chmod 666 "$log_file"

container_id="$(docker run -d \
    --name "$builder_name" \
    --user root \
    --volume /var/run/docker.sock:/var/run/docker.sock \
    --volume /usr/bin/docker:/usr/bin/docker:ro \
    --volume "$case_dir:/work" \
    --workdir /work \
    --env "BUILD_BASE_IMAGE=$base_image" \
    --env "BUILD_TARGET_IMAGE=$target_image" \
    "$base_image" \
    bash -lc 'set -o pipefail; /usr/bin/docker build --build-arg "DAFOAM_BASE_IMAGE=$BUILD_BASE_IMAGE" --tag "$BUILD_TARGET_IMAGE" /work/docker/structured_mesh 2>&1 | tee /work/logs/structured-mesh-image-build.log; rc=${PIPESTATUS[0]}; printf "%s\n" "$rc" > /work/logs/structured-mesh-image-build.exit; exit "$rc"' \
)"

echo "Started the structured-mesh image build in '$builder_name' ($container_id)."
echo "Target image: $target_image"
echo "Monitor with: ./legacy/status_structured_mesh_setup.sh"
echo "Log: $log_file"
