#!/usr/bin/env bash
set -euo pipefail

case_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$case_dir"

if [[ -n "${VALIDATED_REPORT:-}" ]]; then
    validation_report="$VALIDATED_REPORT"
elif [[ -f logs/validated_result.json ]]; then
    validation_report="logs/validated_result.json"
elif [[ -f checkpoints/best_validated_cl_3p297745_20260830/validation.json ]]; then
    validation_report="checkpoints/best_validated_cl_3p297745_20260830/validation.json"
else
    # A fresh clone contains the curated portable checkpoint, not the ignored
    # original runtime directory. Retain the explicitly body-fitted default.
    validation_report="handoff/restart/body_fitted_20260830/validation.json"
fi
if [[ ! -f "$validation_report" ]]; then
    echo "Validated report not found: $validation_report" >&2
    exit 3
fi

selected_dir="$(python3 - "$case_dir" "$validation_report" <<'PY'
import json
import sys
from pathlib import Path

root = Path(sys.argv[1])
report = json.load(open(sys.argv[2], encoding="utf-8"))
if not report.get("restartable", False) or not report.get("adjoint_succeeded", False):
    raise SystemExit("The selected report is not a restartable primal/adjoint result")
selected = Path(report["selected_candidate_dir"])
if not selected.is_absolute():
    selected = root / selected
for required in (
    selected / "cad/main.dat",
    selected / "cad/flap.dat",
    selected / "cad/geometry.json",
    selected / "FFD/twoElementFFD.xyz",
    selected / "case_state/polyMesh",
    selected / "case_state/0",
):
    if not required.exists():
        raise SystemExit(f"Validated candidate input is missing: {required}")
print(selected)
PY
)"

echo "Restoring validated hybrid candidate: $selected_dir"
cp "$selected_dir/cad/main.dat" "$selected_dir/cad/flap.dat" \
    "$selected_dir/cad/geometry.json" cad/
cp "$selected_dir/FFD/twoElementFFD.xyz" FFD/
python3 cad/generate_geometry.py --preserve-profiles > logs/cad.log 2>&1
rm -rf -- constant/polyMesh 0 logs/body_fitted_mesh_current
cp -a "$selected_dir/case_state/polyMesh" constant/polyMesh
cp -a "$selected_dir/case_state/0" 0
if [[ -d "$selected_dir/mesh_artifacts" ]]; then
    cp -a "$selected_dir/mesh_artifacts" logs/body_fitted_mesh_current
    if [[ -f logs/body_fitted_mesh_current/mesh_summary.json ]]; then
        cp logs/body_fitted_mesh_current/mesh_summary.json logs/active_mesh_summary.json
    fi
fi
printf 'body_fitted_full_quad\n' > logs/active_mesh_backend.txt
if [[ "$(readlink -m "$validation_report")" != \
      "$(readlink -m logs/validated_result.json)" ]]; then
    cp "$validation_report" logs/validated_result.json
fi

export JOINT_START_MODE=current
exec ./legacy/launch_hybrid_optimization.sh
