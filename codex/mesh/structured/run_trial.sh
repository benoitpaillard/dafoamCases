#!/usr/bin/env bash

# The DAFoam image installs Python and the OpenFOAM utilities in its managed
# environment. Load it before enabling nounset because the setup script probes
# several optional variables while constructing PATH and LD_LIBRARY_PATH.
source /home/dafoamuser/dafoam/loadDAFoam.sh
set -euo pipefail

case_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
run_dir="${1:?Usage: run_trial.sh RUN_DIRECTORY}"
mesh_case="$run_dir/case"
# This mesh is small enough that Gmsh finishes in seconds. One thread makes
# controlled regrids bitwise reproducible; CFD will still use all selected MPI
# ranks after the mesh has been accepted.
threads="${STRUCTURED_MESH_THREADS:-1}"
core_mode="${STRUCTURED_CORE_MODE:-triangular}"

if [[ "$run_dir" != "$case_root"/structured_mesh/runs/* ]]; then
    echo "Refusing output outside $case_root/structured_mesh/runs: $run_dir" >&2
    exit 2
fi
if [[ ! "$threads" =~ ^[1-9][0-9]*$ ]]; then
    echo "STRUCTURED_MESH_THREADS must be a positive integer." >&2
    exit 2
fi
if [[ "$core_mode" != "triangular" && "$core_mode" != "full_quad" ]]; then
    echo "STRUCTURED_CORE_MODE must be triangular or full_quad." >&2
    exit 2
fi

mkdir -p "$mesh_case/constant" "$mesh_case/system" "$mesh_case/logs"
cp "$case_root/constant/thermophysicalProperties" "$mesh_case/constant/"
cp "$case_root/constant/turbulenceProperties" "$mesh_case/constant/"
cp "$case_root/system/controlDict" "$mesh_case/system/"
cp "$case_root/system/decomposeParDict" "$mesh_case/system/"
cp "$case_root/system/fvSchemes" "$mesh_case/system/"
cp "$case_root/system/fvSolution" "$mesh_case/system/"
cp "$case_root/mesh/structured/createPatchDict" "$mesh_case/system/"
cp -R "$case_root/0.orig" "$mesh_case/0"

generator_options=()
circumferential_refinement=1
if [[ "$core_mode" == "full_quad" ]]; then
    generator_options+=(--full-quad-core)
    circumferential_refinement=2
fi

python "$case_root/mesh/structured/generate_body_fitted_ogrids.py" \
    --main "$case_root/cad/main.dat" \
    --flap "$case_root/cad/flap.dat" \
    --config "$case_root/mesh/structured/config.json" \
    --core-geo "$mesh_case/body_fitted_core.geo" \
    --rings "$mesh_case/body_fitted_ogrids.npz" \
    --metadata "$mesh_case/generator_metadata.json" \
    "${generator_options[@]}" \
    > "$mesh_case/logs/generator.log" 2>&1

gmsh "$mesh_case/body_fitted_core.geo" \
    -2 -nt "$threads" -format msh2 \
    -o "$mesh_case/body_fitted_core.msh" \
    > "$mesh_case/logs/gmsh.log" 2>&1

python "$case_root/mesh/structured/merge_body_fitted_mesh.py" \
    --core-msh "$mesh_case/body_fitted_core.msh" \
    --rings "$mesh_case/body_fitted_ogrids.npz" \
    --circumferential-refinement "$circumferential_refinement" \
    --output "$mesh_case/two_element_body_fitted_2d.msh" \
    --metadata "$mesh_case/body_fitted_merge_metadata.json" \
    > "$mesh_case/logs/merge.log" 2>&1

span="$(python - "$case_root/mesh/structured/config.json" <<'PY'
import json
import sys
print(json.load(open(sys.argv[1], encoding="utf-8"))["domain"]["span_m"])
PY
)"
python "$case_root/mesh/structured/extrude_mixed_2d_msh.py" \
    --input "$mesh_case/two_element_body_fitted_2d.msh" \
    --output "$mesh_case/two_element_structured.msh" \
    --span "$span" \
    --metadata "$mesh_case/extrusion_metadata.json" \
    > "$mesh_case/logs/extrude.log" 2>&1

python "$case_root/mesh/structured/render_body_fitted_mesh.py" \
    --msh "$mesh_case/two_element_body_fitted_2d.msh" \
    --output "$mesh_case/mesh_preview.png" \
    > "$mesh_case/logs/render.log" 2>&1

gmshToFoam -case "$mesh_case" "$mesh_case/two_element_structured.msh" \
    > "$mesh_case/logs/gmshToFoam.log" 2>&1
createPatch -case "$mesh_case" -overwrite \
    > "$mesh_case/logs/createPatch.log" 2>&1
python "$case_root/mesh/structured/normalize_boundary_types.py" \
    "$mesh_case/constant/polyMesh/boundary" \
    > "$mesh_case/logs/normalizeBoundary.log" 2>&1
renumberMesh -case "$mesh_case" -overwrite \
    > "$mesh_case/logs/renumberMesh.log" 2>&1
checkMesh -case "$mesh_case" -allGeometry -allTopology \
    > "$mesh_case/logs/checkMesh.log" 2>&1

python "$case_root/mesh/structured/analyze_mesh.py" \
    --msh "$mesh_case/two_element_structured.msh" \
    --check-mesh "$mesh_case/logs/checkMesh.log" \
    --boundary "$mesh_case/constant/polyMesh/boundary" \
    --body-fitted-metadata "$mesh_case/generator_metadata.json" \
    --body-fitted-merge-metadata "$mesh_case/body_fitted_merge_metadata.json" \
    --config "$case_root/mesh/structured/config.json" \
    --output "$mesh_case/mesh_summary.json" \
    > "$mesh_case/logs/analysis.log" 2>&1

touch "$mesh_case/twoElementStructured.foam"
echo "Structured mesh trial completed: $mesh_case"
