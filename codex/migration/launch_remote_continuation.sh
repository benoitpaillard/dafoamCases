#!/usr/bin/env bash
# Push a fresh checksummed source snapshot to the solver host and launch the
# bounded joint-optimization continuation there (snappy by default;
# CONTINUATION_MESH_BACKEND=mantle with an explicit Mantle SEED_NAME/SEED_RECORD),
# starting from the explicitly recorded primary checkpoint (default: the
# October 5 snappy control).
# Returns as soon as the detached container and its resource monitor are
# confirmed; the user resumes analysis afterwards.
#
#   migration/launch_remote_continuation.sh [--dry-run] <label> "<purpose>" [VAR=value ...]
#
# --dry-run pushes its own snapshot and performs the restore, seed overlay,
# validated_result.json and every preflight check there, without starting
# Docker or systemd; it writes logs/remote_<label>_dry_run.json, never the
# launch record. Extra VAR=value pairs are exported into the remote launch;
# the pinned bounds, backends, stopping policy and fairness reference of
# migration/launch_continuation.sh cannot be overridden.
set -euo pipefail
case_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$case_dir"
dry_run=0
if [[ "${1:-}" == "--dry-run" ]]; then
    dry_run=1
    shift
fi
label="${1:?label such as joint_continuation_c1}"
purpose="${2:?one-line purpose recorded in the snapshot manifest}"
shift 2
requested_host="${REMOTE_HOST:-auto}"
continuation_backend="${CONTINUATION_MESH_BACKEND:-snappy}"
case "$continuation_backend" in
    snappy) ;;
    mantle)
        # The default seed is the snappy October 5 control: a Mantle
        # continuation must name its own Mantle-validated checkpoint.
        [[ -n "${SEED_NAME:-}" && -n "${SEED_RECORD:-}" ]] \
            || { echo "CONTINUATION_MESH_BACKEND=mantle needs SEED_NAME and SEED_RECORD of a Mantle-validated checkpoint." >&2; exit 2; }
        python3 -c 'import json,sys; sys.exit(json.load(open(sys.argv[1])).get("mesh_backend") != "mantle")' "$SEED_RECORD" \
            || { echo "SEED_RECORD does not record mesh_backend mantle." >&2; exit 3; }
        ;;
    *) echo "CONTINUATION_MESH_BACKEND must be snappy or mantle." >&2; exit 2 ;;
esac
seed_name="${SEED_NAME:-snappy_control_20261005}"
seed_record="${SEED_RECORD:-logs/analysis/snappy_control_20261005/restart_checkpoint.json}"
# The optimizer/adjoint peak is unmeasured (baseline-only runs reached 8 GiB),
# so the continuation requires more headroom than a control.
required_ram_gib="${REQUIRED_RAM_GIB:-32}"
[[ "$label" =~ ^[A-Za-z0-9_-]+$ ]] || { echo "Label must be alphanumeric/underscore/dash." >&2; exit 2; }
[[ -f "$seed_record" ]] || { echo "Seed record is missing: $seed_record" >&2; exit 3; }
pinned=" DAFOAM_IMAGE DAFOAM_CONTAINER_NAME DAFOAM_MEMORY_LIMIT DAFOAM_MEMORY_SWAP_LIMIT DAFOAM_SHM_SIZE N_PROCS MPI_BIND_TO_CORES MESH_BACKEND EXPLORATION_MESH_BACKEND VALIDATION_MESH_BACKEND RECOVERY_VALIDATION_MESH_BACKEND AUDIT_MESH_BACKEND MESH_REFINEMENT_LEVEL_OFFSET MANTLE_REFINEMENT_OFFSET MESH_DOMAIN_HALF MANTLE_GRADE CONTINUATION_MESH_BACKEND REMESH_MAX_MAJOR JOINT_START_MODE VALIDATION_BASELINE_ONLY PROFILE_FAIRNESS_ROOT_DIR AUTO_DASHBOARD PRIMAL_STOP_POLICY PRIMAL_CL_STD_TOL PRIMAL_CL_SLOPE_TOL PRIMAL_CL_WINDOW_FRACTION PRIMAL_CL_MIN_ITERS PRIMAL_ANGLE_CHANGE_RULE PRIMAL_CL_CONTINUITY_MAX PRIMAL_CL_FIELD_RESIDUAL_MAX CONTINUATION_LABEL CONTINUATION_SEED_RECORD "
for pair in "$@"; do
    [[ "$pair" =~ ^[A-Z_][A-Z0-9_]*=[^[:space:]]*$ ]] || { echo "Bad VAR=value: $pair" >&2; exit 2; }
    [[ "$pinned" != *" ${pair%%=*} "* ]] || { echo "${pair%%=*} is pinned for the continuation." >&2; exit 2; }
done
# The immutable analytic fairness reference and handoff bundle must be the
# committed bytes; the snapshot carries the working-tree copy.
if [[ -n "$(git status --porcelain -- reference/analytic_cad handoff)" ]]; then
    echo "reference/analytic_cad or handoff/ differs from the commit; refusing." >&2
    exit 3
fi
record_label="$label"
(( dry_run == 0 )) || record_label="${label}_dry_run"
if (( dry_run == 0 )) && [[ -e "logs/remote_${label}.json" ]]; then
    echo "logs/remote_${label}.json already exists; choose a new label." >&2
    exit 3
fi

# Host choice through migration/solver_hosts.py: exact image, RAM/disk/cores,
# seed present, no running job of this case (one job at a time across hosts);
# other projects' containers only with ALLOW_SHARED_HOST=1, and then timings
# are not comparable. A dry run only needs the host to be reachable with the
# image and seed, so it tolerates sharing.
select_args=(--cores 16 --ram-gib "$required_ram_gib" --seed "$seed_name" --json)
[[ "${ALLOW_SHARED_HOST:-0}" != "1" && "$dry_run" == "0" ]] || select_args+=(--allow-shared)
[[ "$requested_host" == "auto" ]] || select_args+=(--host "$requested_host")
[[ -z "${PREFER_HOST:-}" ]] || select_args+=(--prefer "$PREFER_HOST")
if ! selection="$(python3 migration/solver_hosts.py select "${select_args[@]}")"; then
    echo "No eligible solver host for the continuation:" >&2
    python3 - "$selection" <<'PY' >&2
import json, sys
for host, v in json.loads(sys.argv[1])["verdicts"].items():
    print(f"  {host}: " + ("eligible" if v["eligible"] else "; ".join(v["reasons"])))
PY
    exit 4
fi
choice_field() { python3 -c 'import json,sys; print(json.loads(sys.argv[1])["choice"][sys.argv[2]])' "$selection" "$1"; }
host="$(choice_field host)"
runs_root="$(choice_field runs_root)"
cap_gib="$(choice_field memory_cap_gib)"
mapfile -t ssh_target < <(python3 migration/solver_hosts.py ssh-args "$host")
ssh_opts=("${ssh_target[@]::${#ssh_target[@]}-1}")
ssh_name="${ssh_target[-1]}"
SSH=(ssh -o BatchMode=yes "${ssh_opts[@]}" "$ssh_name")
SCP=(scp -q "${ssh_opts[@]}")
running="$(python3 -c 'import json,sys; print(",".join(json.loads(sys.argv[1])["choice"]["shared_with"]))' "$selection")"
echo "Selected host $host (memory cap ${cap_gib} GiB${running:+, shared with $running})."
bash migration/check_project.sh >/dev/null

stamp="$(date -u +%Y%m%dT%H%M%SZ)"
remote_dir="$runs_root/multi-element-${record_label//_/-}-$stamp"
push_args=(--host "$ssh_name" --remote-dir "$remote_dir" --label "$record_label" --experiment "$purpose" --mesh-backend "$continuation_backend")
for option in "${ssh_opts[@]}"; do push_args+=("--ssh-option=$option"); done
python3 migration/push_source_snapshot.py "${push_args[@]}" > "logs/${record_label}_push.json"
"${SCP[@]}" "$seed_record" "$ssh_name:$remote_dir/logs/seed_checkpoint_record.json"

exports="export CONTINUATION_LABEL=$(printf '%q' "$label"); export CONTINUATION_MESH_BACKEND=$continuation_backend"
for name in CONTINUATION_MANTLE_REFINEMENT_OFFSET CONTINUATION_MESH_DOMAIN_HALF; do
    [[ -z "${!name:-}" ]] || exports+="; export $name=$(printf '%q' "${!name}")"
done
exports+="; export CONTINUATION_MEMORY_LIMIT_GIB=$cap_gib; export CONTINUATION_MIN_AVAILABLE_RAM_GIB=$cap_gib"
for pair in "$@"; do exports+="; export $pair"; done
flag=""
(( dry_run == 0 )) || flag="--dry-run"
set +e
"${SSH[@]}" "set -euo pipefail; cd $(printf '%q' "$remote_dir"); $exports; \
    bash migration/launch_continuation.sh $flag 2>&1 | tee logs/continuation_launch.log"
remote_status="$?"
set -e

local_dir="logs/${record_label}_launch"
mkdir -p "$local_dir"
fetch=(continuation_launch.log continuation_host_preflight.json continuation_restore.json
       continuation_primary_seed.json continuation_seed_check.json continuation_launch_env.json
       validated_result.json seed_checkpoint_record.json source_payload.sha256)
(( dry_run )) || fetch+=(resource_watchdog.json resource_watchdog_unit container.id)
for name in "${fetch[@]}"; do
    "${SCP[@]}" "$ssh_name:$remote_dir/logs/$name" "$local_dir/" 2>/dev/null || echo "Not produced remotely: logs/$name" >&2
done
if (( remote_status != 0 )); then
    echo "Remote continuation step failed with status $remote_status; evidence in $local_dir and $host:$remote_dir." >&2
    exit "$remote_status"
fi

state="not_started"
unit_state="not_started"
if (( dry_run )); then
    # Prove that nothing was started for this label.
    leftovers="$("${SSH[@]}" "docker ps -a --filter name=dafoam-two-element-continuation-${label//_/-} --format '{{.Names}}'; \
        systemctl --user list-units --all --no-legend 'dafoam-continuation-${label//_/-}-*' | cat; test ! -e $remote_dir/logs/container.id || echo container.id")"
    [[ -z "$leftovers" ]] || { echo "Dry run left Docker/systemd state behind: $leftovers" >&2; exit 5; }
else
    state="$("${SSH[@]}" "docker inspect --format '{{.State.Status}}' \$(cat $remote_dir/logs/container.id)")"
    unit_state="$("${SSH[@]}" "systemctl --user is-active \$(cat $remote_dir/logs/resource_watchdog_unit) || true")"
fi
SHARED_HOST_CONTAINERS="$running" SELECTION_JSON="$selection" CONTINUATION_BACKEND="$continuation_backend" \
python3 - "$label" "$record_label" "$purpose" "$host" "$remote_dir" "$state" "$unit_state" "$dry_run" "$@" <<'PY'
import json, os, sys
from datetime import datetime, timezone
from pathlib import Path
label, record_label, purpose, host, remote_dir, state, unit_state, dry_run, *pairs = sys.argv[1:]
dry_run = dry_run == "1"
d = Path(f"logs/{record_label}_launch")
load = lambda name: json.loads((d / name).read_text())
seed, check, host_check = load("continuation_primary_seed.json"), load("continuation_seed_check.json"), \
    load("continuation_host_preflight.json")
shared = [c for c in os.environ.get("SHARED_HOST_CONTAINERS", "").split(",") if c]
choice = json.loads(os.environ["SELECTION_JSON"])["choice"]
record = {
    "recorded_at": datetime.now(timezone.utc).isoformat(), "label": label, "experiment": purpose,
    "dry_run": dry_run, "docker_started": not dry_run,
    "status_at_confirmation": state, "resource_unit_state_at_confirmation": unit_state,
    "remote_host": host, "remote_directory": remote_dir,
    "host_selection": {k: choice[k] for k in ("physical_cores", "mem_available_gib", "load1", "memory_cap_gib",
                                               "shared_with", "timing_comparable")},
    "push": json.loads(Path(f"logs/{record_label}_push.json").read_text()),
    "stage": "joint-remesh-continue", "launch_environment": load("continuation_launch_env.json"),
    "launch_overrides": dict(p.split("=", 1) for p in pairs),
    "seed_state": seed["state_dir"], "seed_record_verified": seed["record_verified"],
    "seed_mesh_digest": seed["mesh_digest"], "seed_validated_cl": seed.get("record_validated_cl"),
    "seed_consistent": check["consistent"], "seed_failed_checks": check["failed_checks"],
    "fairness_reference": check["checks"]["fairness_reference"]["resolved"],
    "host_preflight_passed": host_check["passed"],
    "host_preflight_failed_checks": sorted(k for k, v in host_check["checks"].items() if not v["passed"]),
    "mesh_backend": os.environ["CONTINUATION_BACKEND"], "baseline_only": False,
    "shared_host_containers": shared, "timing_comparable": choice["timing_comparable"],
    "launch_evidence": str(d),
}
if dry_run:
    record["launch_ready"] = bool(check["consistent"] and host_check["passed"])
    out = Path(f"logs/remote_{record_label}.json")
else:
    watch = load("resource_watchdog.json")
    record.update(container_id=watch["container_id"], started_at=watch["started_at"],
                  resource_unit=(d / "resource_watchdog_unit").read_text().strip(), resource_limits=watch,
                  monitor_commands=[f"ssh {' '.join(choice['ssh_args'])} 'tail -n 40 {remote_dir}/logs/pipeline.log'",
                                    f"ssh {' '.join(choice['ssh_args'])} 'cat {remote_dir}/logs/resource_watchdog.json'",
                                    f"ssh {' '.join(choice['ssh_args'])} 'cat {remote_dir}/logs/staged_status.txt'"])
    out = Path(f"logs/remote_{label}.json")
out.write_text(json.dumps(record, indent=2) + "\n")
keys = ("remote_directory", "dry_run", "seed_consistent", "host_preflight_passed", "host_preflight_failed_checks",
        "container_id", "status_at_confirmation", "resource_unit", "resource_unit_state_at_confirmation")
print(json.dumps({k: record[k] for k in keys if k in record}, indent=2))
print(f"Record: {out}")
PY
if (( dry_run )); then
    echo "Dry run finished; no container or monitor was started."
    exit 0
fi
[[ "$state" == "running" || "$state" == "exited" ]] || { echo "Unexpected container state: $state" >&2; exit 5; }
echo "Launched. Record: logs/remote_${label}.json. Stop here and resume analysis when the monitor reports finished."
