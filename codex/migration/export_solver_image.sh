#!/usr/bin/env bash
# Optional large off-Git export. Run this explicitly; packaging does not run it.
set -euo pipefail
case_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
image="${DAFOAM_IMAGE:-dafoam/opt-packages:v5.1.0-geograd-stallguard-gmsh}"
if [[ $# != 1 ]]; then
    echo "Usage: $0 /absolute/path/outside/the/repository/dafoam-solver.tar" >&2
    exit 2
fi
archive_path="$(realpath -m -- "$1")"
repo_dir="$(git -C "$case_dir" rev-parse --show-toplevel)"
if [[ "$archive_path" == "$repo_dir" || "$archive_path" == "$repo_dir/"* ]]; then
    echo "Export the multi-gigabyte solver image outside the Git repository." >&2
    exit 2
fi
if [[ ! -d "$(dirname "$archive_path")" ]]; then
    echo "The export parent directory must already exist." >&2
    exit 2
fi
for path in "$archive_path" "$archive_path.partial" "$archive_path.sha256"; do
    if [[ -e "$path" ]]; then
        echo "Refusing to overwrite export data: $path" >&2
        exit 3
    fi
done
docker image inspect "$image" >/dev/null
echo "Saving $image to $archive_path (large, potentially several minutes)."
docker image save --output "$archive_path.partial" "$image"
mv -- "$archive_path.partial" "$archive_path"
cd "$(dirname "$archive_path")"
sha256sum -- "$(basename "$archive_path")" > "$archive_path.sha256"
echo "Export and checksum complete. Transfer both files; neither belongs in Git."
