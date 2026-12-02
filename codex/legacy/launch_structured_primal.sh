#!/usr/bin/env bash
set -euo pipefail

case_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
image="${STRUCTURED_MESH_IMAGE:-dafoam/opt-packages:v5.1.0-geograd-stallguard-gmsh}"
container_name="dafoam-structured-primal"
n_procs="${STRUCTURED_PRIMAL_RANKS:-32}"
end_time="${STRUCTURED_PRIMAL_END_TIME:-20000}"
write_interval="${STRUCTURED_PRIMAL_WRITE_INTERVAL:-2000}"
available_procs="$(nproc)"
mesh_path_file="$case_dir/logs/structured-mesh-trial.path"

if [[ ! "$n_procs" =~ ^[1-9][0-9]*$ ]] || (( n_procs > available_procs )); then
    echo "STRUCTURED_PRIMAL_RANKS=$n_procs must be between 1 and $available_procs." >&2
    exit 2
fi
if [[ ! "$end_time" =~ ^[1-9][0-9]*$ ]] || [[ ! "$write_interval" =~ ^[1-9][0-9]*$ ]]; then
    echo "Structured-primal end time and write interval must be positive integers." >&2
    exit 2
fi
if [[ ! -s "$mesh_path_file" ]]; then
    echo "No completed structured mesh is recorded." >&2
    exit 2
fi
mesh_run_rel="$(cat "$mesh_path_file")"
mesh_run_dir="$case_dir/$mesh_run_rel"
python3 - "$mesh_run_dir/case/mesh_summary.json" <<'PY'
import json
import sys
summary = json.load(open(sys.argv[1], encoding="utf-8"))
if not summary.get("valid"):
    raise SystemExit("Latest structured mesh is not valid")
topology = summary.get("body_fitted_topology") or {}
if topology.get("generator") != "two_continuous_body_fitted_ogrids_v1":
    raise SystemExit("Latest mesh is not the two-zone body-fitted O-grid topology")
if (
    topology.get("structured_zones") != 2
    or not topology.get("periodic_circumferential")
    or not topology.get("conformal_outer_core_interface")
    or topology.get("overset")
    or topology.get("ami")
):
    raise SystemExit("Latest mesh has no complete conformal body-fitted topology proof")
expected = {"inout": "patch", "main": "wall", "flap": "wall", "sym": "symmetry"}
patches = summary.get("openfoam_patches", {})
wrong = [
    f"{name}={patches.get(name, {}).get('type')!r} (expected {patch_type!r})"
    for name, patch_type in expected.items()
    if patches.get(name, {}).get("type") != patch_type
]
if wrong:
    raise SystemExit(
        "Latest structured mesh has incompatible OpenFOAM patch metadata: "
        + ", ".join(wrong)
    )
PY

if docker container inspect "$container_name" >/dev/null 2>&1; then
    state="$(docker inspect --format '{{.State.Status}}' "$container_name")"
    if [[ "$state" == "running" ]]; then
        echo "Structured primal is already running in '$container_name'." >&2
        exit 3
    fi
    echo "Removing previous '$state' structured-primal container."
    docker rm "$container_name" >/dev/null
fi

stamp="$(date -u +%Y%m%dT%H%M%SZ)"
validation_rel="structured_mesh/primal_validations/$stamp"
validation_dir="$case_dir/$validation_rel"
mkdir -p "$validation_dir"
printf '%s\n' "$validation_rel" > "$case_dir/logs/structured-primal.path"
printf '{"mesh_run":"%s","ranks":%s,"image":"%s","end_time":%s,"write_interval":%s}\n' \
    "$mesh_run_rel" "$n_procs" "$image" "$end_time" "$write_interval" \
    > "$validation_dir/launch.json"

dafoam_gid="$(docker run --rm "$image" getent group dafoamuser | awk -F: '{print $3}')"
container_id="$(docker run -d \
    --name "$container_name" \
    --shm-size "${DAFOAM_SHM_SIZE:-8g}" \
    --user "$(id -u):$(id -g)" \
    --group-add "$dafoam_gid" \
    --env HOME=/home/dafoamuser \
    --env MPLCONFIGDIR=/tmp/matplotlib \
    --env "STRUCTURED_PRIMAL_END_TIME=$end_time" \
    --env "STRUCTURED_PRIMAL_WRITE_INTERVAL=$write_interval" \
    --volume "$case_dir:/work" \
    --workdir /work \
    "$image" \
    bash -lc 'set -o pipefail; ./mesh/structured/run_primal_validation.sh "/work/'"$validation_rel"'" "/work/'"$mesh_run_rel"'" "'"$n_procs"'" 2>&1 | tee "/work/'"$validation_rel"'/pipeline.log"' \
)"

echo "Started structured primary validation '$validation_rel' in '$container_name' ($container_id)."
echo "MPI ranks: $n_procs"
echo "Maximum iterations: $end_time; checkpoint interval: $write_interval"
echo "Monitor with: ./legacy/status_structured_primal.sh"
