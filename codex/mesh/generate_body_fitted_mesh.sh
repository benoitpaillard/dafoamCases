#!/usr/bin/env bash
set -euo pipefail

case_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$case_dir"

for command_name in gmsh gmshToFoam createPatch renumberMesh checkMesh; do
    if ! command -v "$command_name" >/dev/null; then
        echo "Required body-fitted mesh command is unavailable: $command_name" >&2
        exit 2
    fi
done

threads="${STRUCTURED_MESH_THREADS:-1}"
if [[ ! "$threads" =~ ^[1-9][0-9]*$ ]]; then
    echo "STRUCTURED_MESH_THREADS must be a positive integer." >&2
    exit 2
fi

# DAFoam's coloring cache is keyed by MPI size, not mesh topology.  It must
# never survive a controlled rebase onto a newly generated mesh.
for cache_file in "$case_dir"/dRdWColoring_*.bin "$case_dir"/dRdWColoring_*.bin.info; do
    [[ -f "$cache_file" ]] || continue
    rm -f -- "$cache_file"
done

mkdir -p logs
artifact_dir="$case_dir/logs/body_fitted_mesh_current"
rm -rf -- "$artifact_dir" "$case_dir/logs/mantle_mesh_current"
mkdir -p "$artifact_dir/logs"
: > logs/mesh.log

run_logged() {
    local step_log step_status
    step_log="$1"
    shift
    set +e
    "$@" > "$step_log" 2>&1
    step_status="$?"
    set -e
    cat "$step_log" >> logs/mesh.log
    return "$step_status"
}

if [[ "${MESH_GEOMETRY_MODE:-analytic}" == "preserve" ]]; then
    python cad/generate_geometry.py --preserve-profiles > logs/cad.log 2>&1
else
    python cad/generate_geometry.py > logs/cad.log 2>&1
fi

rm -rf -- constant/polyMesh constant/extendedFeatureEdgeMesh 0

run_logged "$artifact_dir/logs/generator.log" \
    python mesh/structured/generate_body_fitted_ogrids.py \
        --main cad/main.dat \
        --flap cad/flap.dat \
        --config mesh/structured/config.json \
        --core-geo "$artifact_dir/body_fitted_core.geo" \
        --rings "$artifact_dir/body_fitted_ogrids.npz" \
        --metadata "$artifact_dir/generator_metadata.json" \
        --full-quad-core

run_logged "$artifact_dir/logs/gmsh.log" \
    gmsh "$artifact_dir/body_fitted_core.geo" \
        -2 -nt "$threads" -format msh2 \
        -o "$artifact_dir/body_fitted_core.msh"

run_logged "$artifact_dir/logs/merge.log" \
    python mesh/structured/merge_body_fitted_mesh.py \
        --core-msh "$artifact_dir/body_fitted_core.msh" \
        --rings "$artifact_dir/body_fitted_ogrids.npz" \
        --circumferential-refinement 2 \
        --output "$artifact_dir/two_element_body_fitted_2d.msh" \
        --metadata "$artifact_dir/body_fitted_merge_metadata.json"

span="$(python - mesh/structured/config.json <<'PY'
import json
import sys
print(json.load(open(sys.argv[1], encoding="utf-8"))["domain"]["span_m"])
PY
)"
run_logged "$artifact_dir/logs/extrude.log" \
    python mesh/structured/extrude_mixed_2d_msh.py \
        --input "$artifact_dir/two_element_body_fitted_2d.msh" \
        --output "$artifact_dir/two_element_body_fitted_3d.msh" \
        --span "$span" \
        --metadata "$artifact_dir/extrusion_metadata.json"

run_logged "$artifact_dir/logs/render.log" \
    python mesh/structured/render_body_fitted_mesh.py \
        --msh "$artifact_dir/two_element_body_fitted_2d.msh" \
        --output "$artifact_dir/mesh_preview.png"

run_logged "$artifact_dir/logs/gmshToFoam.log" \
    gmshToFoam -case "$case_dir" "$artifact_dir/two_element_body_fitted_3d.msh"
run_logged "$artifact_dir/logs/createPatch.log" \
    createPatch -case "$case_dir" \
        -dict "$case_dir/mesh/structured/createPatchDict" -overwrite
run_logged "$artifact_dir/logs/normalizeBoundary.log" \
    python mesh/structured/normalize_boundary_types.py \
        constant/polyMesh/boundary
run_logged "$artifact_dir/logs/renumberMesh.log" \
    renumberMesh -case "$case_dir" -overwrite
run_logged "$artifact_dir/logs/checkMesh.log" \
    checkMesh -case "$case_dir" -allGeometry -allTopology

# This is the authoritative remesh gate.  Besides configured quality limits,
# it proves that both periodic O-grids remain conformal to the outer core and
# that every 3-D cell is a hexahedron.  A failed gate rejects the candidate.
run_logged "$artifact_dir/logs/analysis.log" \
    python mesh/structured/analyze_mesh.py \
        --msh "$artifact_dir/two_element_body_fitted_3d.msh" \
        --check-mesh "$artifact_dir/logs/checkMesh.log" \
        --boundary constant/polyMesh/boundary \
        --body-fitted-metadata "$artifact_dir/generator_metadata.json" \
        --body-fitted-merge-metadata "$artifact_dir/body_fitted_merge_metadata.json" \
        --config mesh/structured/config.json \
        --strict-all-hex \
        --output "$artifact_dir/mesh_summary.json"

cp "$artifact_dir/mesh_summary.json" logs/active_mesh_summary.json
printf 'body_fitted_full_quad\n' > logs/active_mesh_backend.txt
cp -a 0.orig 0
touch twoElement.foam
echo "All-hexahedral body-fitted CAD and mesh generation completed. See logs/mesh.log."
