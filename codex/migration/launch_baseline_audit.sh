#!/usr/bin/env bash
# Run this only in an isolated, fresh source copy on the solver host.
set -euo pipefail
case_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$case_dir"
backend="${1:-snappy}"
case "$backend" in
    snappy|body_fitted_full_quad) ;;
    *) echo "Unsupported audit backend: $backend" >&2; exit 2 ;;
esac
for program in docker python3 systemd-run du; do
    command -v "$program" >/dev/null || { echo "Required command is missing: $program" >&2; exit 3; }
done
systemctl --user show-environment >/dev/null
export DAFOAM_IMAGE="${DAFOAM_IMAGE:-dafoam/opt-packages:v5.1.0-geograd-stallguard-gmsh}"
export DAFOAM_CONTAINER_NAME=dafoam-two-element-baseline-audit
# Host-aware bounds. jony3 (125 GiB) uses the 48 GiB default; a smaller host
# such as jony4 (31 GiB) needs AUDIT_MEMORY_LIMIT_GIB=24 with
# AUDIT_MIN_AVAILABLE_RAM_GIB lowered accordingly. Observed baseline-only
# peaks are 5.3-8.1 GiB. Swap stays disabled: the swap limit equals the cap.
export AUDIT_MEMORY_LIMIT_GIB="${AUDIT_MEMORY_LIMIT_GIB:-48}"
export AUDIT_MIN_AVAILABLE_RAM_GIB="${AUDIT_MIN_AVAILABLE_RAM_GIB:-64}"
[[ "$AUDIT_MEMORY_LIMIT_GIB" =~ ^[1-9][0-9]*$ && "$AUDIT_MIN_AVAILABLE_RAM_GIB" =~ ^[1-9][0-9]*$ ]] \
    || { echo "AUDIT_MEMORY_LIMIT_GIB and AUDIT_MIN_AVAILABLE_RAM_GIB must be positive integers." >&2; exit 2; }
(( AUDIT_MEMORY_LIMIT_GIB <= AUDIT_MIN_AVAILABLE_RAM_GIB )) \
    || { echo "The container cap must not exceed the required available RAM." >&2; exit 2; }
export DAFOAM_MEMORY_LIMIT="${AUDIT_MEMORY_LIMIT_GIB}g"
export DAFOAM_MEMORY_SWAP_LIMIT="${AUDIT_MEMORY_LIMIT_GIB}g"
export DAFOAM_SHM_SIZE=8g
export N_PROCS="${N_PROCS:-16}"
export MPI_BIND_TO_CORES=1
export MESH_BACKEND="$backend"
export EXPLORATION_MESH_BACKEND=snappy
export VALIDATION_MESH_BACKEND="$backend"
export RECOVERY_VALIDATION_MESH_BACKEND="$backend"
export VALIDATION_BASELINE_ONLY=1
export VALIDATION_REQUIRE_ADJOINT=1
export VALIDATION_STRICT_BLOCKS=2
export VALIDATION_RUN_COLD_DIAGNOSTIC="${VALIDATION_RUN_COLD_DIAGNOSTIC:-0}"
export PROFILE_FAIRNESS_ROOT_DIR=reference/analytic_cad
export AUTO_DASHBOARD=0
# Mesh-refinement study (docs/MIGRATION.md section 11). A seed generated at
# another refinement offset can only be mapped onto the fresh mesh, so that is
# refused unless AUDIT_ALLOW_SEED_MESH_MISMATCH=1, which records it instead.
export MESH_REFINEMENT_LEVEL_OFFSET="${MESH_REFINEMENT_LEVEL_OFFSET:-0}"
[[ "$MESH_REFINEMENT_LEVEL_OFFSET" != "+1" ]] || MESH_REFINEMENT_LEVEL_OFFSET=1
allow_seed_mesh_mismatch="${AUDIT_ALLOW_SEED_MESH_MISMATCH:-0}"
[[ "$MESH_REFINEMENT_LEVEL_OFFSET" =~ ^(-1|0|1)$ && "$allow_seed_mesh_mismatch" =~ ^[01]$ ]] \
    || { echo "MESH_REFINEMENT_LEVEL_OFFSET must be -1, 0 or 1 and AUDIT_ALLOW_SEED_MESH_MISMATCH 0 or 1." >&2; exit 2; }
[[ "$MESH_REFINEMENT_LEVEL_OFFSET" == "0" || "$backend" == "snappy" ]] \
    || { echo "MESH_REFINEMENT_LEVEL_OFFSET applies only to the snappy backend." >&2; exit 2; }
mkdir -p logs
rm -f logs/audit_mesh_refinement.json
python3 - "$case_dir" "$DAFOAM_IMAGE" "$AUDIT_MIN_AVAILABLE_RAM_GIB" "$AUDIT_MEMORY_LIMIT_GIB" <<'PY' > logs/audit_preflight.json
import json
import os
import shutil
import socket
import subprocess
import sys
from pathlib import Path
root = Path(sys.argv[1])
min_ram_gib, cap_gib = int(sys.argv[3]), int(sys.argv[4])
expected = json.loads((root / "handoff/environment.json").read_text())["image"]["Id"]
image = subprocess.check_output(["docker", "image", "inspect", "--format", "{{.Id}}", sys.argv[2]], text=True).strip()
if image != expected:
    raise SystemExit("This audit requires the exact handoff solver image")
memory = dict(line.split(':', 1) for line in Path('/proc/meminfo').read_text().splitlines())
available = int(memory['MemAvailable'].split()[0]) * 1024
disk = shutil.disk_usage(root)
inodes = os.statvfs(root).f_favail
if available < min_ram_gib * 2**30 or disk.free < 32 * 2**30 or inodes < 200000:
    raise SystemExit(f"Audit needs {min_ram_gib} GiB available RAM, 32 GiB free disk and 200000 free inodes; "
                     "use a solver host that meets them or lower AUDIT_* bounds deliberately")
print(json.dumps({"host": socket.gethostname(), "image_id": image, "available_ram_bytes": available,
                  "free_disk_bytes": disk.free, "free_inodes": inodes,
                  "container_memory_cap_gib": cap_gib, "physical_cores": os.cpu_count()}, indent=2))
PY
python3 post/restore_handoff.py --checkpoint latest_snappy --restore --recovery > logs/audit_restore.json
# Optionally start from a later explicitly identified primary checkpoint (for
# example the October 5 control's verified shape_baseline/case_state) instead of
# the bundle's older latest_snappy fields. The seed must match its record's mesh
# digest and field hashes; geometry, FFD and recovery inputs are unchanged.
if [[ -n "${AUDIT_PRIMARY_SEED_STATE:-}" ]]; then
    seed_args=(--state-dir "$AUDIT_PRIMARY_SEED_STATE" --output logs/audit_primary_seed.json
               --mesh-refinement-offset "$MESH_REFINEMENT_LEVEL_OFFSET")
    [[ -z "${AUDIT_PRIMARY_SEED_RECORD:-}" ]] || seed_args+=(--record "$AUDIT_PRIMARY_SEED_RECORD")
    [[ "$allow_seed_mesh_mismatch" != "1" ]] || seed_args+=(--allow-mesh-mismatch)
    PYTHONPATH=post python3 post/seed_primary_state.py "${seed_args[@]}" >/dev/null
elif [[ "$MESH_REFINEMENT_LEVEL_OFFSET" != "0" && "$allow_seed_mesh_mismatch" != "1" ]]; then
    echo "The restored latest_snappy state was meshed at offset 0; set AUDIT_ALLOW_SEED_MESH_MISMATCH=1 to map it." >&2
    exit 7
fi
python3 - "$MESH_REFINEMENT_LEVEL_OFFSET" "$allow_seed_mesh_mismatch" <<'PY' > logs/audit_mesh_refinement.json
import json, sys
from pathlib import Path
offset, allow = int(sys.argv[1]), sys.argv[2] == "1"
seed = Path("logs/audit_primary_seed.json")
compat = json.loads(seed.read_text()).get("mesh_refinement") if seed.is_file() else None
if compat is None:
    compat = {"seed_mesh_refinement_level_offset": 0, "requested_mesh_refinement_level_offset": offset,
              "mesh_family_matches_seed": offset == 0, "mismatch_allowed": allow,
              "status": "match" if offset == 0 else "mismatch_recorded",
              "seed": "restored handoff latest_snappy"}
print(json.dumps({"MESH_REFINEMENT_LEVEL_OFFSET": offset, "AUDIT_ALLOW_SEED_MESH_MISMATCH": allow,
                  "seed_mesh_compatibility": compat}, indent=2))
PY
# Optional pre-launch hook, run after the restore and seed overlay and before
# Docker: "<repo-relative script> [args]" (no spaces inside a word), e.g.
# PRE_LAUNCH_HOOK="migration/apply_ffd_perturbation.py perturbations/<label>".
# It must write logs/pre_launch_hook.json; any failure stops the launch.
rm -f logs/pre_launch_hook.json logs/pre_launch_hook.log
if [[ -n "${PRE_LAUNCH_HOOK:-}" ]]; then
    read -r -a hook <<< "$PRE_LAUNCH_HOOK"
    for word in "${hook[@]}"; do
        [[ "$word" =~ ^[A-Za-z0-9_./=-]+$ && "$word" != /* && "$word" != *..* ]] \
            || { echo "PRE_LAUNCH_HOOK words must be repo-relative: $word" >&2; exit 2; }
    done
    [[ -f "${hook[0]}" ]] || { echo "PRE_LAUNCH_HOOK script is missing: ${hook[0]}" >&2; exit 2; }
    case "${hook[0]}" in
        *.py) hook=(python3 "${hook[@]}") ;;
        *.sh) hook=(bash "${hook[@]}") ;;
    esac
    if ! "${hook[@]}" > logs/pre_launch_hook.log 2>&1; then
        cat logs/pre_launch_hook.log >&2
        echo "Pre-launch hook failed; nothing was launched." >&2
        exit 6
    fi
    [[ -s logs/pre_launch_hook.json ]] \
        || { echo "Pre-launch hook did not write logs/pre_launch_hook.json; nothing was launched." >&2; exit 6; }
    cat logs/pre_launch_hook.log
fi
# Optional recorded iteration cap (refinement study, docs/MIGRATION.md section
# 11): rewrites endTime in this fresh snapshot's system/controlDict before
# Docker. Unset keeps the template's 4000; the change is recorded below.
iteration_cap_change=null
if [[ -n "${PRIMAL_ITERATION_CAP:-}" ]]; then
    iteration_cap_change="$(PYTHONPATH=post python3 -c '
import json, sys
from primal_stopping import set_control_end_time
old, new = set_control_end_time("system/controlDict", sys.argv[1])
print(json.dumps({"from": old, "to": new}))' "$PRIMAL_ITERATION_CAP")"
fi
python3 - "${PRIMAL_STOP_POLICY:-residual_or_cl}" "$iteration_cap_change" <<'PY' > logs/audit_primal_policy.json
import hashlib, json, os, sys
sys.path.insert(0, "post")
from primal_stopping import control_end_time
print(json.dumps({"PRIMAL_STOP_POLICY": sys.argv[1], **{
    name: os.environ.get(name) for name in (
        "PRIMAL_CL_STD_TOL", "PRIMAL_CL_SLOPE_TOL", "PRIMAL_CL_WINDOW_FRACTION", "PRIMAL_CL_MIN_ITERS",
        "PRIMAL_ANGLE_CHANGE_RULE", "PRIMAL_CL_CONTINUITY_MAX", "PRIMAL_CL_FIELD_RESIDUAL_MAX",
        "PRIMAL_ITERATION_CAP")},
    "iteration_cap": control_end_time("system/controlDict"),
    "iteration_cap_change": json.loads(sys.argv[2]),
    "control_dict_sha256": hashlib.sha256(open("system/controlDict", "rb").read()).hexdigest(),
    "note": "unset controls use launch.sh defaults; iteration_cap is system/controlDict endTime"}, indent=2))
PY
./launch.sh joint-validation-recover
container_id="$(<logs/container.id)"
unit="dafoam-baseline-audit-$(date -u +%Y%m%dT%H%M%SZ)"
printf '%s\n' "$unit" > logs/resource_watchdog_unit
if ! systemd-run --user --unit "$unit" \
    --property="ExecStopPost=$(command -v docker) stop --time 30 $container_id" \
    "$(command -v python3)" "$case_dir/migration/watch_run_resources.py" \
    --case-dir "$case_dir" --container-id "$container_id"; then
    echo "Resource monitor failed to launch; stopping this audit container." >&2
    docker stop --time 30 "$container_id" >/dev/null
    exit 5
fi
echo "Baseline-only $backend validation launched with $N_PROCS ranks, ${AUDIT_MEMORY_LIMIT_GIB} GiB RAM/no swap."
echo "Two-hour wall limit; stop below 20 GiB free disk/100000 free inodes or above 20 GiB case size."
echo "Inspect: $case_dir/logs/pipeline.log and logs/resource_watchdog.json"
