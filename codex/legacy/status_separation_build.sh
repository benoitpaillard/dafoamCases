#!/usr/bin/env bash
set -euo pipefail

builder_name="dafoam-v5.1-stallguard-builder"
target_image="${DAFOAM_SEPARATION_IMAGE:-dafoam/opt-packages:v5.1.0-geograd-stallguard}"

if ! docker container inspect "$builder_name" >/dev/null 2>&1; then
    echo "Builder status: not started"
elif [[ "$(docker inspect "$builder_name" --format '{{.State.Status}}')" == "running" ]]; then
    echo "Builder status: RUNNING"
else
    state="$(docker inspect "$builder_name" --format '{{.State.Status}}')"
    exit_code="$(docker inspect "$builder_name" --format '{{.State.ExitCode}}')"
    echo "Builder status: ${state^^} (exit $exit_code)"
    if [[ "$state" == "exited" && "$exit_code" == "0" ]]; then
        echo "Next step: ./legacy/finalize_separation_build.sh"
    fi
fi

if docker image inspect "$target_image" >/dev/null 2>&1; then
    echo "Target image: available ($target_image)"
else
    echo "Target image: not finalized"
fi

if docker container inspect "$builder_name" >/dev/null 2>&1; then
    echo "Recent build output:"
    docker logs --tail 40 "$builder_name" 2>&1
fi
