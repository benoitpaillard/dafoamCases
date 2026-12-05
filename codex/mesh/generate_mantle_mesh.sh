#!/usr/bin/env bash
# MESH_BACKEND=mantle: CAD/FFD, Mantle 2-D mesh of the reference inner block,
# graded blockMesh ring out to +-MESH_DOMAIN_HALF m stitched on, checkMesh.
#
#   MANTLE_REFINEMENT_OFFSET  0 (default), 1 or 2; -1 is refused
#   MESH_DOMAIN_HALF          outer half size in m (default 100), or
#                             'reference' for the -8..12 x -6..6 m block alone
#   MANTLE_GRADE              optional base size gradient (recipe default)
#   MESH_GEOMETRY_MODE        analytic (default) or preserve, as for snappy
#
# Mantle is the vendored prototype mesh/mantle/vendor/sfhm2d_v7.py (unmodified,
# digest-checked); every setting comes from mesh/mantle/recipe.py, recorded in
# logs/mesh_refinement.json together with the recipe digest. Final patches:
# main, flap (wall), sym (symmetry: z = 0 and z = 0.1), inout (patch).
set -euo pipefail

case_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$case_dir"
export PYTHONDONTWRITEBYTECODE=1

offset="${MANTLE_REFINEMENT_OFFSET:-0}"
domain_half="${MESH_DOMAIN_HALF:-100}"
grade="${MANTLE_GRADE:-}"

command -v python >/dev/null || { echo "OpenFOAM/DAFoam environment is not loaded (python)." >&2; exit 2; }
# Validate the settings and the vendored source before touching the case.
mkdir -p logs
work_dir="$case_dir/.mantle_work"
recipe_tmp="$(mktemp "$case_dir/logs/.mantle_recipe.XXXXXX")"
# Step logs stay in logs/mantle_mesh_current; scratch meshes never outlive the run.
trap 'rm -f -- "$recipe_tmp"; rm -rf -- "$work_dir"' EXIT
python mesh/mantle/recipe.py --offset "$offset" --domain-half "$domain_half" --grade "$grade" \
    --output "$recipe_tmp" > /dev/null
python -c 'import sys; sys.dont_write_bytecode = True; sys.path.insert(0, "mesh/mantle"); import recipe; recipe.verify_vendored_source()'

for command_name in checkMesh renumberMesh; do
    command -v "$command_name" >/dev/null || { echo "OpenFOAM/DAFoam environment is not loaded ($command_name)." >&2; exit 2; }
done
if [[ "$domain_half" != "reference" ]]; then
    for command_name in blockMesh mergeMeshes stitchMesh createPatch; do
        command -v "$command_name" >/dev/null || { echo "OpenFOAM/DAFoam environment is not loaded ($command_name)." >&2; exit 2; }
    done
fi
python -c 'import numpy, scipy.sparse.linalg, scipy.spatial, scipy.ndimage' 2>/dev/null \
    || { echo "Mantle needs numpy and scipy in the solver image's python." >&2; exit 2; }

# DAFoam's coloring cache is keyed by MPI size, not mesh topology: every
# remesh must invalidate it.
for cache_file in "$case_dir"/dRdWColoring_*.bin "$case_dir"/dRdWColoring_*.bin.info; do
    [[ -f "$cache_file" ]] || continue
    rm -f -- "$cache_file"
done

# A Mantle mesh must not inherit the previous body-fitted preview/summary or
# snappy refinement record.
rm -rf -- logs/body_fitted_mesh_current logs/mesh_refinement
rm -f -- logs/active_mesh_summary.json logs/mesh_refinement.json
artifact_dir="logs/mantle_mesh_current"
rm -rf -- "$artifact_dir" "$work_dir"
mkdir -p "$artifact_dir/logs" "$work_dir"

if [[ "${MESH_GEOMETRY_MODE:-analytic}" == "preserve" ]]; then
    python cad/generate_geometry.py --preserve-profiles > logs/cad.log 2>&1
else
    python cad/generate_geometry.py > logs/cad.log 2>&1
fi
rm -rf -- constant/polyMesh constant/extendedFeatureEdgeMesh 0

: > logs/mesh.log
run_logged() {
    local step_log="$artifact_dir/logs/$1" status
    shift
    set +e
    "$@" > "$step_log" 2>&1
    status="$?"
    set -e
    cat "$step_log" >> logs/mesh.log
    if (( status != 0 )); then
        echo "Mantle mesh step failed ($*); see $step_log." >&2
        return "$status"
    fi
}

printf 'MESH_BACKEND=mantle MANTLE_REFINEMENT_OFFSET=%s MESH_DOMAIN_HALF=%s MANTLE_GRADE=%s MESH_GEOMETRY_MODE=%s\n' \
    "$offset" "$domain_half" "${grade:-default}" "${MESH_GEOMETRY_MODE:-analytic}" >> logs/mesh.log
outer_patch=inout
[[ "$domain_half" == "reference" ]] || outer_patch=mantleOuter
start_seconds="$SECONDS"
run_logged mantle.log python mesh/mantle/mesh_mantle.py "$work_dir/mantle" \
    --main cad/main.dat --flap cad/flap.dat --offset "$offset" --grade "$grade" \
    --outer-patch "$outer_patch" --record "$artifact_dir/mantle_info.json"
mantle_seconds=$(( SECONDS - start_seconds ))
cp -a "$work_dir/mantle/constant/polyMesh" constant/polyMesh

if [[ "$domain_half" != "reference" ]]; then
    mkdir -p "$work_dir/ring/system" "$work_dir/ring/constant"
    cp system/controlDict system/fvSchemes system/fvSolution "$work_dir/ring/system/"
    python mesh/mantle/ring_blockmesh.py --half "$domain_half" \
        --output "$work_dir/ring/system/blockMeshDict" > "$artifact_dir/ring_layout.json"
    cp "$work_dir/ring/system/blockMeshDict" "$artifact_dir/ring_blockMeshDict"
    run_logged ring_blockMesh.log blockMesh -case "$work_dir/ring"
    # A perfect stitch needs the Mantle outer edge to be the 0.25 m lattice of
    # the ring hole, face for face. Integral stitching crashes on these
    # one-cell-thick meshes, so a mismatch rejects the mesh instead.
    python - constant/polyMesh/boundary "$work_dir/ring/constant/polyMesh/boundary" <<'PY'
import re, sys
def faces(path, name):
    match = re.search(name + r"\s*\{[^}]*?nFaces\s+(\d+)", open(path).read())
    if not match:
        sys.exit(f"patch {name} missing in {path}")
    return int(match.group(1))
outer, inner = faces(sys.argv[1], "mantleOuter"), faces(sys.argv[2], "ringInner")
if outer != inner:
    sys.exit(f"Mantle outer edge has {outer} faces, the ring hole {inner}: no perfect stitch "
             "(raise MANTLE_GRADE so the outer cells reach 0.25 m)")
print(f"perfect stitch: {outer} faces")
PY
    run_logged mergeMeshes.log mergeMeshes . "$work_dir/ring" -overwrite
    run_logged stitchMesh.log stitchMesh -perfect -overwrite mantleOuter ringInner
    run_logged createPatch.log createPatch -overwrite -dict mesh/mantle/createPatchDict.ring
    # stitchMesh leaves 0/meshPhi with the old patch names; it breaks renumberMesh/checkMesh.
    rm -rf -- 0
fi
run_logged renumberMesh.log renumberMesh -overwrite
run_logged checkMesh.log checkMesh -allGeometry -allTopology

python - constant/polyMesh/boundary <<'PY'
import gzip, os, re, sys
path = sys.argv[1]
text = open(path).read() if os.path.isfile(path) else gzip.open(path + ".gz", "rt").read()
names = [n for n in re.findall(r"\n\s*(\w+)\s*\{", text) if n != "FoamFile"]
if sorted(names) != ["flap", "inout", "main", "sym"]:
    sys.exit(f"Mantle mesh patches are {names}, expected main, flap, sym, inout")
types = dict(re.findall(r"\n\s*(\w+)\s*\{[^}]*?\btype\s+(\w+);", text))
expected = {"main": "wall", "flap": "wall", "sym": "symmetry", "inout": "patch"}
if any(types.get(k) != v for k, v in expected.items()):
    sys.exit(f"Mantle mesh patch types are {types}, expected {expected}")
PY

python - "$recipe_tmp" logs/mesh_refinement.json "$artifact_dir" "$mantle_seconds" <<'PY'
import gzip, json, re, sys
from pathlib import Path
record = json.loads(Path(sys.argv[1]).read_text())
artifacts = Path(sys.argv[3])
poly = Path("constant/polyMesh")
def read(name):  # writeCompression may store name.gz
    path = poly / name
    return path.read_text(errors="replace") if path.is_file() else gzip.open(f"{path}.gz", "rt", errors="replace").read()
cells = re.search(r"nCells:\s*(\d+)", read("owner")[:4096])
boundary = read("boundary")
patches = {n: int(c) for n, c in re.findall(r"\n\s*(\w+)\s*\{[^}]*?nFaces\s+(\d+);", boundary)}
info = json.loads(artifacts.joinpath("mantle_info.json").read_text())
record["mesh_info"] = {"cells": int(cells.group(1)) if cells else None,
                       "wall_faces": {k: patches.get(k) for k in ("main", "flap")}, "boundary_faces": patches,
                       "mantle_cells_inner_block": info.get("n_cells"), "mantle_seconds": int(sys.argv[4]),
                       "cad": info.get("cad")}
Path(sys.argv[2]).write_text(json.dumps(record, indent=2) + "\n")
artifacts.joinpath("meshinfo.json").write_text(json.dumps(record["mesh_info"], indent=2) + "\n")
print(json.dumps(record["mesh_info"]))
PY
cp logs/mesh_refinement.json "$artifact_dir/mesh_refinement.json"

printf 'mantle\n' > logs/active_mesh_backend.txt
cp -r 0.orig 0
touch twoElement.foam
echo "CAD and Mantle mesh generation completed. See logs/mesh.log."
