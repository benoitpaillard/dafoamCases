#!/usr/bin/env bash
set -euo pipefail

case_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$case_dir"

if [[ ! -f runScript.py ]] || [[ ! -d stages ]] || [[ "$case_dir" == "/" ]]; then
    echo "Refusing cleanup outside the expected DAFoam case." >&2
    exit 2
fi
if docker ps --filter name=dafoam-two-element-maxlift --format '{{.Names}}' | \
    grep -qx dafoam-two-element-maxlift; then
    echo "Refusing cleanup while the optimization container is running." >&2
    exit 3
fi

validation_report="${PRESERVE_VALIDATION_REPORT:-stages/current_joint_run_20260830T143244Z/03_joint/remesh_validation/validation.json}"
checkpoint_name="${CHECKPOINT_NAME:-best_validated_cl_3p297745_20260830}"
checkpoint_dir="$case_dir/checkpoints/$checkpoint_name"
if [[ ! -f "$validation_report" ]]; then
    echo "Best validation report is missing: $validation_report" >&2
    exit 3
fi
if [[ -e "$checkpoint_dir" ]]; then
    echo "Checkpoint already exists; refusing to overwrite it: $checkpoint_dir" >&2
    exit 3
fi

before_bytes="$(du -sx --block-size=1 "$case_dir" | awk '{print $1}')"
mkdir -p "$checkpoint_dir/candidate" "$case_dir/checkpoints/history_summaries"

python3 - "$case_dir" "$validation_report" "$checkpoint_dir" <<'PY'
import json
import shutil
import sys
from pathlib import Path

root = Path(sys.argv[1]).resolve()
report_path = (root / sys.argv[2]).resolve()
checkpoint = Path(sys.argv[3]).resolve()
report = json.loads(report_path.read_text(encoding="utf-8"))
if not report.get("restartable", False) or not report.get("adjoint_succeeded", False):
    raise SystemExit("Preserved result is not a restartable primal/adjoint state")
selected = Path(report["selected_candidate_dir"])
if not selected.is_absolute():
    selected = root / selected
selected = selected.resolve()
selected.relative_to(root / "stages")

for directory in ("cad", "FFD", "case_state", "mesh_artifacts"):
    source = selected / directory
    if not source.is_dir():
        raise SystemExit(f"Checkpoint source is missing: {source}")
    shutil.copytree(source, checkpoint / "candidate" / directory)
for filename in (
    "validation.json",
    "profile_regularity.json",
    "primary.json",
    "primary_capture.json",
    "strict.json",
    "mesh.log",
    "primary.log",
    "strict.log",
    "adjoint.log",
):
    source = selected / filename
    if source.is_file():
        shutil.copy2(source, checkpoint / "candidate" / filename)

report["selected_candidate_dir"] = str(
    (checkpoint / "candidate").relative_to(root)
)
report["storage_checkpoint"] = {
    "compacted": True,
    "original_validation_report": str(report_path.relative_to(root)),
    "original_selected_candidate_dir": str(selected.relative_to(root)),
}
(checkpoint / "validation.json").write_text(
    json.dumps(report, indent=2) + "\n", encoding="utf-8"
)

run = report_path.parents[2]
for filename in ("convergence.csv", "termination.json"):
    source = run / filename
    if source.is_file():
        shutil.copy2(source, checkpoint / filename)
cycle = report_path.parents[1]
for filename in ("OptView.hst", "opt_Uno.txt", "baseline.json", "fairness_limit.json"):
    source = cycle / filename
    if source.is_file():
        shutil.copy2(source, checkpoint / filename)
fairness = run / "00_initial/fairness_reference"
if fairness.is_dir():
    shutil.copytree(fairness, checkpoint / "fairness_reference")

manifest = {
    "validated_cl": report["validated_cl"],
    "candidate_iteration": report["candidate_iteration"],
    "checkpoint": str(checkpoint.relative_to(root)),
    "restartable": report["restartable"],
    "adjoint_succeeded": report["adjoint_succeeded"],
}
(checkpoint / "manifest.json").write_text(
    json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
)
PY

# Preserve inexpensive run-level convergence histories and the final geometry
# of each validated remesh cycle.  Flow fields, decompositions, solver logs,
# and mesh intermediates deliberately stay out of these summaries.
python3 - "$case_dir" <<'PY'
import json
import shutil
import sys
from pathlib import Path

root = Path(sys.argv[1]).resolve()
summary_root = root / "checkpoints/history_summaries"
for run in sorted((root / "stages").iterdir()):
    if not run.is_dir():
        continue
    output = summary_root / run.name
    output.mkdir(parents=True, exist_ok=True)
    for filename in ("convergence.csv", "termination.json"):
        source = run / filename
        if source.is_file():
            shutil.copy2(source, output / filename)
    for validation in sorted(run.glob("[0-9][0-9]_joint/remesh_validation/validation.json")):
        cycle_output = output / validation.parents[1].name
        cycle_output.mkdir(parents=True, exist_ok=True)
        shutil.copy2(validation, cycle_output / "validation.json")
        try:
            report = json.loads(validation.read_text(encoding="utf-8"))
            selected = Path(report["selected_candidate_dir"])
            if not selected.is_absolute():
                selected = root / selected
            selected = selected.resolve()
            selected.relative_to(root / "stages")
        except (OSError, KeyError, ValueError, json.JSONDecodeError):
            continue
        for directory in ("cad", "FFD"):
            source = selected / directory
            if source.is_dir():
                shutil.copytree(source, cycle_output / directory, dirs_exist_ok=True)
        regularity = selected / "profile_regularity.json"
        if regularity.is_file():
            shutil.copy2(regularity, cycle_output / regularity.name)
PY

# The checkpoint has been verified above. These are generated, reproducible
# artifacts and are permanently removed to recover disk space.
for run_dir in "$case_dir"/stages/*; do
    [[ -d "$run_dir" ]] || continue
    rm -rf -- "$run_dir"
done
rm -rf -- "$case_dir/structured_mesh"
rm -rf -- "$case_dir/postProcessing"
rm -rf -- "$case_dir/logs/u_fields" "$case_dir/logs/structured_mesh_snapshots"
rm -rf -- "$case_dir/runScript_out" "$case_dir/<stdin>_out"
for processor_dir in "$case_dir"/processor[0-9]*; do
    [[ -d "$processor_dir" ]] || continue
    rm -rf -- "$processor_dir"
done
for cache_file in "$case_dir"/dRdWColoring_*.bin "$case_dir"/dRdWColoring_*.bin.info; do
    [[ -f "$cache_file" ]] || continue
    rm -f -- "$cache_file"
done

# Make the compact checkpoint the authoritative local restart and restore its
# mesh/fields so no failed cycle remains in the working case.
cp "$checkpoint_dir/candidate/cad/main.dat" \
    "$checkpoint_dir/candidate/cad/flap.dat" \
    "$checkpoint_dir/candidate/cad/geometry.json" cad/
cp "$checkpoint_dir/candidate/FFD/twoElementFFD.xyz" FFD/
python3 cad/generate_geometry.py --preserve-profiles > logs/cad.log 2>&1
rm -rf -- constant/polyMesh 0 logs/body_fitted_mesh_current
cp -a "$checkpoint_dir/candidate/case_state/polyMesh" constant/polyMesh
cp -a "$checkpoint_dir/candidate/case_state/0" 0
cp -a "$checkpoint_dir/candidate/mesh_artifacts" logs/body_fitted_mesh_current
cp logs/body_fitted_mesh_current/mesh_summary.json logs/active_mesh_summary.json
printf 'body_fitted_full_quad\n' > logs/active_mesh_backend.txt
cp "$checkpoint_dir/validation.json" logs/validated_result.json
rm -f -- logs/staged_run_dir
printf 'stopped after near-stall failure; compact restart: %s\n' \
    "${checkpoint_dir#$case_dir/}" > logs/staged_status.txt

after_bytes="$(du -sx --block-size=1 "$case_dir" | awk '{print $1}')"
python3 - "$checkpoint_dir/cleanup_report.json" "$before_bytes" "$after_bytes" <<'PY'
import json
import sys
from datetime import datetime, timezone

path, before, after = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
report = {
    "completed_at": datetime.now(timezone.utc).isoformat(),
    "bytes_before": before,
    "bytes_after": after,
    "bytes_reclaimed": before - after,
    "permanent": True,
}
open(path, "w", encoding="utf-8").write(json.dumps(report, indent=2) + "\n")
print(json.dumps(report))
PY
