#!/usr/bin/env bash
set -euo pipefail

case_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
image="${STRUCTURED_MESH_IMAGE:-dafoam/opt-packages:v5.1.0-geograd-stallguard-gmsh}"
container_name="dafoam-structured-mesh-trial"
threads="${STRUCTURED_MESH_THREADS:-1}"
core_mode="${STRUCTURED_CORE_MODE:-triangular}"
run_stamp="$(date -u +%Y%m%dT%H%M%SZ)"
run_rel="structured_mesh/runs/$run_stamp"
run_dir="$case_dir/$run_rel"

if ! docker image inspect "$image" >/dev/null 2>&1; then
    echo "Required image '$image' is unavailable. Run ./legacy/launch_structured_mesh_setup.sh first." >&2
    exit 2
fi
if docker container inspect "$container_name" >/dev/null 2>&1; then
    state="$(docker inspect --format '{{.State.Status}}' "$container_name")"
    if [[ "$state" == "running" ]]; then
        echo "Structured-mesh trial is already running in '$container_name'." >&2
        exit 3
    fi
    echo "Removing previous '$state' trial container."
    docker rm "$container_name" >/dev/null
fi

mkdir -p "$run_dir"
printf '%s\n' "$run_rel" > "$case_dir/logs/structured-mesh-trial.path"
printf '{"run":"%s","image":"%s","threads":%s,"core_mode":"%s"}\n' \
    "$run_rel" "$image" "$threads" "$core_mode" > "$run_dir/launch.json"

dafoam_gid="$(docker run --rm "$image" getent group dafoamuser | awk -F: '{print $3}')"
container_id="$(docker run -d \
    --name "$container_name" \
    --user "$(id -u):$(id -g)" \
    --group-add "$dafoam_gid" \
    --env HOME=/home/dafoamuser \
    --env "STRUCTURED_MESH_THREADS=$threads" \
    --env "STRUCTURED_CORE_MODE=$core_mode" \
    --volume "$case_dir:/work" \
    --workdir /work \
    "$image" \
    bash -lc 'set -o pipefail; ./mesh/structured/run_trial.sh "/work/'"$run_rel"'" 2>&1 | tee "/work/'"$run_rel"'/pipeline.log"' \
)"

echo "Started structured-mesh trial '$run_rel' in '$container_name' ($container_id)."
echo "Monitor with: ./legacy/status_structured_mesh_trial.sh"
