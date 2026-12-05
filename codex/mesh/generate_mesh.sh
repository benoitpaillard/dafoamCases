#!/usr/bin/env bash
set -euo pipefail

case_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$case_dir"

mesh_backend="${MESH_BACKEND:-snappy}"
case "$mesh_backend" in
    snappy) ;;
    body_fitted_full_quad)
        exec "$case_dir/mesh/generate_body_fitted_mesh.sh"
        ;;
    mantle)
        # Mantle 2-D mesh of the reference block + stitched graded ring
        # (MANTLE_REFINEMENT_OFFSET, MESH_DOMAIN_HALF; see the script header).
        exec "$case_dir/mesh/generate_mantle_mesh.sh"
        ;;
    *)
        echo "Unsupported MESH_BACKEND=$mesh_backend" >&2
        exit 2
        ;;
esac

# Mesh-refinement study control (docs/MIGRATION.md section 11): -1, 0 or +1
# shifts every snappy feature/surface/region refinement level; layers follow
# through relativeSizes. 0 (default) meshes from the unchanged template.
refinement_offset="${MESH_REFINEMENT_LEVEL_OFFSET:-0}"
case "$refinement_offset" in
    -1|0|1|+1) ;;
    *)
        echo "MESH_REFINEMENT_LEVEL_OFFSET must be -1, 0 or 1; got $refinement_offset" >&2
        exit 2
        ;;
esac

if [[ -z "${WM_PROJECT_DIR:-}" ]] || ! command -v snappyHexMesh >/dev/null; then
    echo "OpenFOAM/DAFoam environment is not loaded." >&2
    exit 2
fi

# DAFoam names the coloring cache only by MPI size. It does not encode the
# mesh topology, so every remesh must invalidate it to avoid conflicting
# Jacobian colors during the first adjoint.
for cache_file in "$case_dir"/dRdWColoring_*.bin "$case_dir"/dRdWColoring_*.bin.info; do
    [[ -f "$cache_file" ]] || continue
    rm -f -- "$cache_file"
done

mkdir -p logs constant/triSurface
# A snappy exploration mesh must not inherit the previous body-fitted preview
# or quality summary.  Those generated artifacts would otherwise be archived
# and displayed as if they belonged to the current exploration mesh.
rm -rf -- logs/body_fitted_mesh_current logs/mantle_mesh_current
rm -f -- logs/active_mesh_summary.json
printf 'snappy\n' > logs/active_mesh_backend.txt
if [[ "${MESH_GEOMETRY_MODE:-analytic}" == "preserve" ]]; then
    python cad/generate_geometry.py --preserve-profiles > logs/cad.log 2>&1
else
    python cad/generate_geometry.py > logs/cad.log 2>&1
fi

rm -rf constant/polyMesh constant/extendedFeatureEdgeMesh 0
rm -rf logs/mesh_refinement logs/mesh_refinement.json
snappy_dict="$(python mesh/snappy_refinement.py --offset "$refinement_offset" \
    --output logs/mesh_refinement/snappyHexMeshDict --record logs/mesh_refinement.json)"
snappy_args=(-overwrite)
[[ "$snappy_dict" == "system/snappyHexMeshDict" ]] || snappy_args+=(-dict "$snappy_dict")

printf 'MESH_REFINEMENT_LEVEL_OFFSET=%s snappyHexMeshDict=%s\n' "$refinement_offset" "$snappy_dict" > logs/mesh.log
blockMesh >> logs/mesh.log 2>&1
surfaceFeatureExtract >> logs/mesh.log 2>&1
snappyHexMesh "${snappy_args[@]}" >> logs/mesh.log 2>&1
extrudeMesh >> logs/mesh.log 2>&1
transformPoints -scale '(1 1 0.1)' >> logs/mesh.log 2>&1
createPatch -overwrite >> logs/mesh.log 2>&1
renumberMesh -overwrite >> logs/mesh.log 2>&1
checkMesh -allGeometry -allTopology >> logs/mesh.log 2>&1

cp -r 0.orig 0
touch twoElement.foam
echo "CAD and mesh generation completed. See logs/mesh.log."
