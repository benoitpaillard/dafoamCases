#!/usr/bin/env bash
set -euo pipefail

case_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
container_name="dafoam-structured-primal"
path_file="$case_dir/logs/structured-primal.path"
end_time="${STRUCTURED_PRIMAL_END_TIME:-20000}"
write_interval="${STRUCTURED_PRIMAL_WRITE_INTERVAL:-2000}"

if [[ ! -s "$path_file" ]]; then
    echo "No structured-primal validation is recorded." >&2
    exit 2
fi
validation_rel="$(cat "$path_file")"
validation_dir="$case_dir/$validation_rel"
readarray -t launch_values < <(python3 - "$validation_dir/launch.json" <<'PY'
import json
import sys
data = json.load(open(sys.argv[1], encoding="utf-8"))
print(data["image"])
print(data["ranks"])
PY
)
image="${launch_values[0]}"
n_procs="${launch_values[1]}"

if [[ ! "$end_time" =~ ^[1-9][0-9]*$ ]] || [[ ! "$write_interval" =~ ^[1-9][0-9]*$ ]]; then
    echo "Structured-primal end time and write interval must be positive integers." >&2
    exit 2
fi
if (( n_procs > $(nproc) )); then
    echo "Recorded MPI rank count $n_procs exceeds the available $(nproc) CPUs." >&2
    exit 2
fi
if ! docker image inspect "$image" >/dev/null 2>&1; then
    echo "Required image '$image' is unavailable." >&2
    exit 2
fi
if docker container inspect "$container_name" >/dev/null 2>&1; then
    state="$(docker inspect --format '{{.State.Status}}' "$container_name")"
    if [[ "$state" == "running" ]]; then
        echo "Structured primal is already running in '$container_name'." >&2
        exit 3
    fi
    echo "Removing previous '$state' structured-primal container."
    docker rm "$container_name" >/dev/null
fi

printf '{"end_time":%s,"write_interval":%s,"ranks":%s}\n' \
    "$end_time" "$write_interval" "$n_procs" > "$validation_dir/resume_launch.json"

dafoam_gid="$(docker run --rm "$image" getent group dafoamuser | awk -F: '{print $3}')"
container_id="$(docker run -d \
    --name "$container_name" \
    --shm-size "${DAFOAM_SHM_SIZE:-8g}" \
    --user "$(id -u):$(id -g)" \
    --group-add "$dafoam_gid" \
    --env HOME=/home/dafoamuser \
    --env MPLCONFIGDIR=/tmp/matplotlib \
    --volume "$case_dir:/work" \
    --workdir /work \
    "$image" \
    bash -lc 'set -o pipefail; ./mesh/structured/continue_primal_validation.sh "/work/'"$validation_rel"'" "'"$n_procs"'" "'"$end_time"'" "'"$write_interval"'"' \
)"

echo "Resumed '$validation_rel' in '$container_name' ($container_id)."
echo "MPI ranks: $n_procs; target end time: $end_time; checkpoint interval: $write_interval"
echo "Monitor with: ./legacy/status_structured_primal.sh"
