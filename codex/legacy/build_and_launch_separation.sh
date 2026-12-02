#!/usr/bin/env bash
set -euo pipefail

case_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$case_dir"

target_image="${DAFOAM_SEPARATION_IMAGE:-dafoam/opt-packages:v5.1.0-geograd-stallguard}"
n_procs="${N_PROCS:-16}"
start_aoa="${FRESH_SHAPE_AOA:-6.0}"
status_file="$case_dir/logs/separation_build_status.txt"
mkdir -p "$case_dir/logs"

current_phase="initializing"
record_exit_status() {
    exit_code="$?"
    if (( exit_code != 0 )); then
        printf 'failed during %s (exit code %d)\n' "$current_phase" "$exit_code" > "$status_file"
    fi
}
trap record_exit_status EXIT

current_phase="running workflow regression checks"
printf '%s\n' "$current_phase" > "$status_file"
./validate_workflow.sh

current_phase="building the DAFoam separated-area stall-guard image"
printf '%s\n' "$current_phase" > "$status_file"
echo "Building $target_image"
docker build \
    --tag "$target_image" \
    --file docker/separation_constraint/Dockerfile \
    docker/separation_constraint

dafoam_gid="$(docker run --rm "$target_image" getent group dafoamuser | awk -F: '{print $3}')"
if [[ ! "$dafoam_gid" =~ ^[0-9]+$ ]]; then
    echo "Could not resolve the dafoamuser group in $target_image." >&2
    exit 3
fi

current_phase="smoke-testing separated-area and two-point stall-margin setup"
printf '%s\n' "$current_phase" > "$status_file"
echo "Running a DAFoam/MPhys setup smoke test for wallShearStressSoftplus"
docker run --rm \
    --user "$(id -u):$(id -g)" \
    --group-add "$dafoam_gid" \
    --env HOME=/home/dafoamuser \
    --env MPLCONFIGDIR=/tmp/matplotlib \
    --env ENABLE_SEPARATION_CONSTRAINT=1 \
    --volume "$case_dir:/work" \
    --workdir /work \
    "$target_image" \
    bash -lc 'source /home/dafoamuser/dafoam/loadDAFoam.sh >/dev/null 2>&1 && python runScript.py -task setup_only'

current_phase="launching the fresh stall-constrained optimization"
printf '%s\n' "$current_phase" > "$status_file"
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

printf 'completed: image built and constrained optimization launched\n' > "$status_file"
trap - EXIT
echo "Build, smoke test, and constrained optimization launch completed."
