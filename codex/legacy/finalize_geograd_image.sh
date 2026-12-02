#!/usr/bin/env bash
set -euo pipefail

builder_name="dafoam-v5.1-geograd-builder"
target_image="${DAFOAM_GEOGRAD_IMAGE:-dafoam/opt-packages:v5.1.0-geograd}"

if ! docker container inspect "$builder_name" >/dev/null 2>&1; then
    echo "Builder container '$builder_name' does not exist." >&2
    exit 2
fi

state="$(docker inspect "$builder_name" --format '{{.State.Status}}')"
exit_code="$(docker inspect "$builder_name" --format '{{.State.ExitCode}}')"
if [[ "$state" != "exited" ]] || [[ "$exit_code" != "0" ]]; then
    echo "Builder is not ready: state=$state exit=$exit_code" >&2
    exit 3
fi

docker commit \
    --change 'USER root' \
    --change 'LABEL org.opencontainers.image.title="DAFoam v5.1.0 with GeoGrad"' \
    --change 'LABEL org.opencontainers.image.source="https://github.com/mdolab/geograd"' \
    "$builder_name" "$target_image" >/dev/null

docker run --rm --user dafoamuser "$target_image" bash -lc \
    'source /home/dafoamuser/dafoam/loadDAFoam.sh >/dev/null 2>&1; python -c "from geograd import geograd_parallel; from pygeo.constraints import areaConstraint; assert areaConstraint.geograd_parallel is not None; print(\"GeoGrad image verification passed\")"'

echo "Created and verified image: $target_image"
