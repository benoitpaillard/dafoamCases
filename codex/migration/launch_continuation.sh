#!/usr/bin/env bash
# Host side of migration/launch_remote_continuation.sh. Run this only in a
# fresh source snapshot on the solver host, never in the working case.
#
#   CONTINUATION_LABEL=<label> bash migration/launch_continuation.sh [--dry-run]
#
# Restores latest_snappy with its recovery inputs, overlays the explicitly
# recorded primary checkpoint (logs/seed_checkpoint_record.json, by default the
# October 5 snappy control), copies that checkpoint's selected validation stage
# and makes its report logs/validated_result.json, then proves that root
# mesh/fields, CAD/FFD and the report are one state. Without --dry-run it
# starts the bounded `joint-remesh-continue` container and a user systemd
# resource monitor. --dry-run does everything except start Docker/systemd.
#
# CONTINUATION_MESH_BACKEND=mantle (default snappy) continues on Mantle meshes
# (MANTLE_REFINEMENT_OFFSET from CONTINUATION_MANTLE_REFINEMENT_OFFSET, default
# 0; MESH_DOMAIN_HALF from CONTINUATION_MESH_DOMAIN_HALF, default 100). It
# needs a seed record whose validation is itself Mantle (mesh_backend mantle);
# the seed checks then require mantle for the record, report and active mesh.
set -euo pipefail
case_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$case_dir"
dry_run=0
case "${1:-}" in
    --dry-run) dry_run=1 ;;
    "") ;;
    *) echo "Usage: CONTINUATION_LABEL=<label> $0 [--dry-run]" >&2; exit 2 ;;
esac
label="${CONTINUATION_LABEL:?CONTINUATION_LABEL is required}"
[[ "$label" =~ ^[A-Za-z0-9_-]+$ ]] || { echo "Label must be alphanumeric/underscore/dash." >&2; exit 2; }
seed_record="${CONTINUATION_SEED_RECORD:-logs/seed_checkpoint_record.json}"
[[ -f "$seed_record" ]] || { echo "Seed record is missing: $seed_record" >&2; exit 3; }
for program in docker python3 systemd-run du; do
    command -v "$program" >/dev/null || { echo "Required command is missing: $program" >&2; exit 3; }
done
systemctl --user show-environment >/dev/null

# Pinned launch environment (the local launcher rejects overrides of these).
export DAFOAM_IMAGE=dafoam/opt-packages:v5.1.0-geograd-stallguard-gmsh
export DAFOAM_CONTAINER_NAME="dafoam-two-element-continuation-${label//_/-}"
# Memory cap: 48 GiB on the reference host; the local launcher derives a
# smaller cap from the selected host's available RAM (never below 16 GiB).
cap_gib="${CONTINUATION_MEMORY_LIMIT_GIB:-48}"
[[ "$cap_gib" =~ ^[1-9][0-9]*$ ]] && (( cap_gib >= 16 && cap_gib <= 48 )) \
    || { echo "CONTINUATION_MEMORY_LIMIT_GIB must be an integer in 16..48." >&2; exit 2; }
export DAFOAM_MEMORY_LIMIT="${cap_gib}g"
export DAFOAM_MEMORY_SWAP_LIMIT="${cap_gib}g"
export DAFOAM_SHM_SIZE=8g
export N_PROCS=16
export MPI_BIND_TO_CORES=1
continuation_backend="${CONTINUATION_MESH_BACKEND:-snappy}"
case "$continuation_backend" in
    snappy|mantle) ;;
    *) echo "CONTINUATION_MESH_BACKEND must be snappy or mantle." >&2; exit 2 ;;
esac
export MESH_BACKEND="$continuation_backend"
export EXPLORATION_MESH_BACKEND="$continuation_backend"
export VALIDATION_MESH_BACKEND="$continuation_backend"
export RECOVERY_VALIDATION_MESH_BACKEND="$continuation_backend"
export AUDIT_MESH_BACKEND=
# Continuations stay in the reference mesh family (refinement study: section 11).
export MESH_REFINEMENT_LEVEL_OFFSET=0
export MANTLE_REFINEMENT_OFFSET="${CONTINUATION_MANTLE_REFINEMENT_OFFSET:-0}"
export MESH_DOMAIN_HALF="${CONTINUATION_MESH_DOMAIN_HALF:-100}"
export MANTLE_GRADE=
if [[ "$continuation_backend" == "mantle" ]]; then
    python3 mesh/mantle/recipe.py --offset "$MANTLE_REFINEMENT_OFFSET" --domain-half "$MESH_DOMAIN_HALF" >/dev/null \
        || { echo "Invalid Mantle continuation settings." >&2; exit 2; }
fi
export REMESH_MAX_MAJOR=3
export JOINT_START_MODE=current
export VALIDATION_BASELINE_ONLY=0
export PROFILE_FAIRNESS_ROOT_DIR=reference/analytic_cad
export AUTO_DASHBOARD=0
# Production native stopping, task 1.4 rule (a)+(c), confirmed in findings
# section 19. Optional continuity/field floors stay off.
export PRIMAL_STOP_POLICY=residual_or_cl
export PRIMAL_CL_STD_TOL=1e-4
export PRIMAL_CL_SLOPE_TOL=1e-7
export PRIMAL_CL_WINDOW_FRACTION=0.25
export PRIMAL_CL_MIN_ITERS=100
export PRIMAL_ANGLE_CHANGE_RULE=residual
export PRIMAL_CL_CONTINUITY_MAX=
export PRIMAL_CL_FIELD_RESIDUAL_MAX=
# One remesh cycle (REMESH_MAX_MAJOR optimizer majors + fresh-mesh validation)
# unless explicitly overridden; the wall cap must not cut a cycle in half.
export JOINT_MAX_REMESH_CYCLES="${JOINT_MAX_REMESH_CYCLES:-1}"
min_ram_gib="${CONTINUATION_MIN_AVAILABLE_RAM_GIB:-64}"
max_seconds=43200
min_free_gib=20
min_free_inodes=100000
max_case_gib=20
[[ "$min_ram_gib" =~ ^[1-9][0-9]*$ ]] && (( min_ram_gib >= cap_gib )) \
    || { echo "CONTINUATION_MIN_AVAILABLE_RAM_GIB must be an integer >= the ${cap_gib} GiB cap." >&2; exit 2; }
mkdir -p logs

# Host checks: reported in a dry run, fatal for a real launch.
python3 - "$case_dir" "$DAFOAM_IMAGE" "$DAFOAM_CONTAINER_NAME" "$min_ram_gib" "$N_PROCS" <<'PY' > logs/continuation_host_preflight.json
import json, os, shutil, socket, subprocess, sys
from pathlib import Path
root, image_name, container, min_ram_gib, n_procs = Path(sys.argv[1]), sys.argv[2], sys.argv[3], int(sys.argv[4]), int(sys.argv[5])
expected = json.loads((root / "handoff/environment.json").read_text())["image"]["Id"]
image = subprocess.run(["docker", "image", "inspect", "--format", "{{.Id}}", image_name],
                       capture_output=True, text=True).stdout.strip()
names = subprocess.run(["docker", "ps", "-a", "--format", "{{.Names}} {{.State}}"],
                       capture_output=True, text=True, check=True).stdout.split("\n")
names = [line.split() for line in names if line.strip()]
running_case = [n for n, s in names if n.startswith("dafoam-two-element") and s == "running"]
running_other = [n for n, s in names if not n.startswith("dafoam-two-element") and s == "running"]
memory = dict(line.split(":", 1) for line in Path("/proc/meminfo").read_text().splitlines())
available = int(memory["MemAvailable"].split()[0]) * 1024
disk, inodes = shutil.disk_usage(root), os.statvfs(root).f_favail
cores = int(subprocess.run(["bash", "-c", "lscpu -p=Core,Socket | grep -v '^#' | sort -u | wc -l"],
                           capture_output=True, text=True).stdout.strip() or 0)
checks = {
    "exact_handoff_image": {"passed": image == expected, "image_id": image, "expected": expected},
    "container_name_unused": {"passed": container not in [n for n, _ in names], "name": container},
    "no_case_container_running": {"passed": not running_case, "running": running_case},
    "available_ram": {"passed": available >= min_ram_gib * 2**30, "available_gib": available / 2**30,
                      "required_gib": min_ram_gib},
    "free_disk": {"passed": disk.free >= 32 * 2**30, "free_gib": disk.free / 2**30, "required_gib": 32},
    "free_inodes": {"passed": inodes >= 200000, "free_inodes": inodes, "required": 200000},
    "physical_cores": {"passed": cores >= n_procs, "physical_cores": cores, "ranks": n_procs},
}
print(json.dumps({"host": socket.gethostname(), "passed": all(c["passed"] for c in checks.values()),
                  "checks": checks, "other_running_containers": running_other,
                  "timing_comparable": not running_other}, indent=2))
PY
host_ok="$(python3 -c 'import json; print(int(json.load(open("logs/continuation_host_preflight.json"))["passed"]))')"
if [[ "$host_ok" != "1" ]]; then
    echo "Host preflight failed (see logs/continuation_host_preflight.json)." >&2
    (( dry_run )) || exit 4
    echo "Dry run: continuing with restore and state checks; a real launch would stop here." >&2
fi

# Seed locations come only from the checkpoint record.
mapfile -t seed_paths < <(python3 - "$seed_record" <<'PY'
import json, sys
from pathlib import PurePosixPath
r = json.load(open(sys.argv[1]))
for key in ("candidate_directory", "selected_validation_report"):
    p = PurePosixPath(r[key])
    if p.is_absolute() or ".." in p.parts:
        raise SystemExit(f"Unsafe recorded path: {p}")
print(r["remote_directory"])
print(r["candidate_directory"])
print(str(PurePosixPath(r["selected_validation_report"]).parent))
PY
)
seed_root="${seed_paths[0]}"
seed_candidate="${seed_paths[1]}"
seed_stage="${seed_paths[2]}"
[[ -d "$seed_root/$seed_candidate/case_state" && -f "$seed_root/$seed_stage/validation.json" ]] \
    || { echo "Recorded seed checkpoint is missing under $seed_root." >&2; exit 3; }

python3 post/restore_handoff.py --checkpoint latest_snappy --restore --recovery > logs/continuation_restore.json
PYTHONPATH=post python3 post/seed_primary_state.py --state-dir "$seed_root/$seed_candidate/case_state" \
    --record "$seed_record" --output logs/continuation_primary_seed.json >/dev/null
# Restore the checkpoint's selected validation stage at its recorded relative
# path, so its report (selected_candidate_dir included) is valid unchanged.
[[ ! -e "$seed_stage" ]] || { echo "Refusing to overwrite existing $seed_stage." >&2; exit 3; }
mkdir -p "$(dirname "$seed_stage")"
cp -a "$seed_root/$seed_stage" "$seed_stage"
cp "$seed_stage/validation.json" logs/validated_result.json
# restore_handoff.py marks the restored latest_snappy mesh; the seed overlay
# replaced it, so a Mantle seed (record mesh_backend mantle) is the active mesh.
if [[ "$continuation_backend" == "mantle" ]] && python3 -c 'import json,sys; sys.exit(json.load(open(sys.argv[1])).get("mesh_backend") != "mantle")' "$seed_record"; then
    printf 'mantle\n' > logs/active_mesh_backend.txt
fi
lineage_reference="$(sed -n 1p logs/staged_run_dir)/00_initial/fairness_reference/cad"
PYTHONPATH=post python3 post/check_continuation_seed.py --record "$seed_record" \
    --seed-source-root "$seed_root" --fairness-root "$PROFILE_FAIRNESS_ROOT_DIR" \
    --lineage-reference "$lineage_reference" --mesh-backend "$continuation_backend" \
    --output logs/continuation_seed_check.json >/dev/null \
    || { echo "Seed consistency check failed (see logs/continuation_seed_check.json)." >&2; exit 5; }

python3 - "$max_seconds" "$min_free_gib" "$min_free_inodes" "$max_case_gib" <<'PY' > logs/continuation_launch_env.json
import json, os, sys
names = ("DAFOAM_IMAGE", "DAFOAM_CONTAINER_NAME", "DAFOAM_MEMORY_LIMIT", "DAFOAM_MEMORY_SWAP_LIMIT",
         "DAFOAM_SHM_SIZE", "N_PROCS", "MPI_BIND_TO_CORES", "MESH_BACKEND", "EXPLORATION_MESH_BACKEND",
         "VALIDATION_MESH_BACKEND", "RECOVERY_VALIDATION_MESH_BACKEND", "AUDIT_MESH_BACKEND", "MESH_REFINEMENT_LEVEL_OFFSET",
         "MANTLE_REFINEMENT_OFFSET", "MESH_DOMAIN_HALF", "MANTLE_GRADE",
         "REMESH_MAX_MAJOR", "JOINT_MAX_REMESH_CYCLES", "JOINT_START_MODE", "VALIDATION_BASELINE_ONLY",
         "PROFILE_FAIRNESS_ROOT_DIR", "AUTO_DASHBOARD", "PRIMAL_STOP_POLICY", "PRIMAL_CL_STD_TOL",
         "PRIMAL_CL_SLOPE_TOL", "PRIMAL_CL_WINDOW_FRACTION", "PRIMAL_CL_MIN_ITERS",
         "PRIMAL_ANGLE_CHANGE_RULE", "PRIMAL_CL_CONTINUITY_MAX", "PRIMAL_CL_FIELD_RESIDUAL_MAX",
         "PRIMAL_HISTORY_INTERVAL")
max_seconds, min_free_gib, min_free_inodes, max_case_gib = sys.argv[1:]
print(json.dumps({"stage": "joint-remesh-continue", "environment": {n: os.environ.get(n) for n in names},
                  "monitor": {"max_seconds": int(max_seconds), "min_free_gib": float(min_free_gib),
                              "min_free_inodes": int(min_free_inodes), "max_case_gib": float(max_case_gib)},
                  "note": "unset names use launch.sh defaults"}, indent=2))
PY

if (( dry_run )); then
    echo "Dry run complete: restore, seed overlay and state checks passed; Docker and systemd were not started."
    echo "Host preflight passed: $([[ "$host_ok" == "1" ]] && echo yes || echo NO, see logs/continuation_host_preflight.json)"
    exit 0
fi

./launch.sh joint-remesh-continue
container_id="$(<logs/container.id)"
unit="dafoam-continuation-${label//_/-}-$(date -u +%Y%m%dT%H%M%SZ)"
printf '%s\n' "$unit" > logs/resource_watchdog_unit
if ! systemd-run --user --unit "$unit" \
    --property="ExecStopPost=$(command -v docker) stop --time 30 $container_id" \
    "$(command -v python3)" "$case_dir/migration/watch_run_resources.py" \
    --case-dir "$case_dir" --container-id "$container_id" --max-seconds "$max_seconds" \
    --min-free-gib "$min_free_gib" --min-free-inodes "$min_free_inodes" --max-case-gib "$max_case_gib"; then
    echo "Resource monitor failed to launch; stopping this continuation container." >&2
    docker stop --time 30 "$container_id" >/dev/null
    exit 5
fi
echo "$continuation_backend joint continuation launched: $N_PROCS ranks, ${cap_gib} GiB RAM/no swap, 8 GiB shm."
echo "Twelve-hour wall limit; stop below ${min_free_gib} GiB free disk/${min_free_inodes} free inodes or above ${max_case_gib} GiB case size."
echo "Inspect: $case_dir/logs/pipeline.log and logs/resource_watchdog.json"
