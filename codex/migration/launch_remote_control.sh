#!/usr/bin/env bash
# Push a fresh checksummed source snapshot to a solver host and launch one
# bounded baseline-only snappy control there, seeded from the explicitly
# selected primary checkpoint. Returns as soon as the detached container and
# its resource monitor are confirmed; the user resumes analysis afterwards.
#
#   migration/launch_remote_control.sh <label> "<purpose>" [VAR=value ...]
#
# Host choice: REMOTE_HOST=auto (default) asks migration/solver_hosts.py for an
# eligible host (exact image, RAM/disk/cores, seed present, not running this
# case; other projects' containers only with ALLOW_SHARED_HOST=1), preferring
# the timing reference host. REMOTE_HOST=jony4 pins one host, still subject to
# the same checks. The container memory cap is derived from the host's
# available RAM (<=48 GiB). Extra VAR=value pairs are exported into the remote
# launch (for example PRIMAL_STOP_POLICY=residual, or the refinement study's
# MESH_REFINEMENT_LEVEL_OFFSET=1 AUDIT_ALLOW_SEED_MESH_MISMATCH=1).
#
# PRE_LAUNCH_HOOK="<repo-relative script> [args]" (optional) runs on the host
# after the seed overlay and before Docker (see launch_baseline_audit.sh), e.g.
# PRE_LAUNCH_HOOK="migration/apply_ffd_perturbation.py perturbations/<label>"
# validates a controlled perturbed geometry instead of the unchanged seed. Its
# logs/pre_launch_hook.json is fetched into the launch record.
set -euo pipefail
case_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$case_dir"
label="${1:?label such as residual_history_control}"
purpose="${2:?one-line purpose recorded in the snapshot manifest}"
shift 2
requested_host="${REMOTE_HOST:-auto}"
seed_name="${SEED_NAME:-snappy_control_20261005}"
seed_record="${SEED_RECORD:-logs/analysis/snappy_control_20261005/restart_checkpoint.json}"
ranks="${N_PROCS:-16}"
[[ "$label" =~ ^[A-Za-z0-9_-]+$ ]] || { echo "Label must be alphanumeric/underscore/dash." >&2; exit 2; }
[[ -f "$seed_record" ]] || { echo "Seed record is missing: $seed_record" >&2; exit 3; }
[[ ! -e "logs/remote_${label}.json" ]] || { echo "logs/remote_${label}.json exists; choose a new label." >&2; exit 3; }
pre_launch_hook="${PRE_LAUNCH_HOOK:-}"
if [[ -n "$pre_launch_hook" ]]; then
    read -r -a hook_words <<< "$pre_launch_hook"
    for word in "${hook_words[@]}"; do
        [[ "$word" =~ ^[A-Za-z0-9_./=-]+$ && "$word" != /* && "$word" != *..* ]] \
            || { echo "PRE_LAUNCH_HOOK words must be repo-relative without spaces: $word" >&2; exit 2; }
    done
    [[ -f "${hook_words[0]}" ]] || { echo "PRE_LAUNCH_HOOK script is missing: ${hook_words[0]}" >&2; exit 2; }
fi
for pair in "$@"; do
    [[ "$pair" =~ ^[A-Z_][A-Z0-9_]*=[^[:space:]]*$ ]] || { echo "Bad VAR=value: $pair" >&2; exit 2; }
done

# Pick the host. The selection JSON carries ssh arguments, the seed path on
# that host, the derived memory cap and whether timings are comparable.
select_args=(--cores "$ranks" --ram-gib "${REQUIRED_RAM_GIB:-16}" --seed "$seed_name" --json)
[[ "${ALLOW_SHARED_HOST:-0}" != "1" ]] || select_args+=(--allow-shared)
[[ "$requested_host" == "auto" ]] || select_args+=(--host "$requested_host")
[[ -z "${PREFER_HOST:-}" ]] || select_args+=(--prefer "$PREFER_HOST")
if ! selection="$(python3 migration/solver_hosts.py select "${select_args[@]}")"; then
    echo "No eligible solver host for this launch:" >&2
    python3 - "$selection" <<'PY' >&2
import json, sys
for host, v in json.loads(sys.argv[1])["verdicts"].items():
    print(f"  {host}: " + ("eligible" if v["eligible"] else "; ".join(v["reasons"])))
PY
    echo "Fix the blocker (image transfer: migration/transfer_solver_image.sh; seed: see docs/MIGRATION.md) or set ALLOW_SHARED_HOST=1." >&2
    exit 4
fi
host="$(python3 -c 'import json,sys; print(json.loads(sys.argv[1])["choice"]["host"])' "$selection")"
mapfile -t ssh_target < <(python3 migration/solver_hosts.py ssh-args "$host")
SSH=(ssh -o BatchMode=yes "${ssh_target[@]::${#ssh_target[@]}-1}" "${ssh_target[-1]}")
SCP=(scp -q "${ssh_target[@]::${#ssh_target[@]}-1}")
ssh_name="${ssh_target[-1]}"
runs_root="$(python3 -c 'import json,sys; print(json.loads(sys.argv[1])["choice"]["runs_root"])' "$selection")"
seed_state="$(python3 -c 'import json,sys; print(json.loads(sys.argv[1])["choice"]["seed_state"])' "$selection")"
cap_gib="$(python3 -c 'import json,sys; print(json.loads(sys.argv[1])["choice"]["memory_cap_gib"])' "$selection")"
echo "Selected host $host (memory cap ${cap_gib} GiB, seed $seed_state)."

bash migration/check_project.sh >/dev/null

stamp="$(date -u +%Y%m%dT%H%M%SZ)"
remote_dir="$runs_root/multi-element-${label//_/-}-$stamp"
push_args=(--host "$ssh_name" --remote-dir "$remote_dir" --label "$label" --experiment "$purpose" --mesh-backend snappy)
for option in "${ssh_target[@]::${#ssh_target[@]}-1}"; do push_args+=("--ssh-option=$option"); done
python3 migration/push_source_snapshot.py "${push_args[@]}" > "logs/${label}_push.json"
"${SCP[@]}" "$seed_record" "$ssh_name:$remote_dir/logs/seed_checkpoint_record.json"

exports="export AUDIT_PRIMARY_SEED_STATE=$(printf '%q' "$seed_state"); export AUDIT_PRIMARY_SEED_RECORD=$(printf '%q' "$remote_dir/logs/seed_checkpoint_record.json")"
exports+="; export AUDIT_MEMORY_LIMIT_GIB=$cap_gib; export AUDIT_MIN_AVAILABLE_RAM_GIB=$cap_gib; export N_PROCS=$ranks"
for pair in "$@"; do exports+="; export $pair"; done
[[ -z "$pre_launch_hook" ]] || exports+="; export PRE_LAUNCH_HOOK=$(printf '%q' "$pre_launch_hook")"
# launch_baseline_audit.sh verifies the seed against the record and fails
# closed before any Docker launch when the mesh digest or field hashes differ.
# MESH_REFINEMENT_LEVEL_OFFSET=-1|1 (refinement study) additionally needs
# AUDIT_ALLOW_SEED_MESH_MISMATCH=1: the seed (offset 0) is then mapped onto the
# refined/coarsened mesh and the mismatch is recorded, never silently accepted.
"${SSH[@]}" "set -euo pipefail; cd $(printf '%q' "$remote_dir"); $exports; \
    bash migration/launch_baseline_audit.sh snappy 2>&1 | tee logs/audit_launch.log"

local_dir="logs/${label}_launch"
mkdir -p "$local_dir"
"${SCP[@]}" "$ssh_name:$remote_dir/logs/{audit_launch.log,audit_preflight.json,audit_restore.json,audit_primary_seed.json,audit_primal_policy.json,audit_mesh_refinement.json,resource_watchdog.json,resource_watchdog_unit,container.id,source_payload.sha256}" "$local_dir/"
[[ -z "$pre_launch_hook" ]] || "${SCP[@]}" "$ssh_name:$remote_dir/logs/{pre_launch_hook.json,pre_launch_hook.log}" "$local_dir/"
state="$("${SSH[@]}" "docker inspect --format '{{.State.Status}}' \$(cat $remote_dir/logs/container.id)")"
unit_state="$("${SSH[@]}" "systemctl --user is-active \$(cat $remote_dir/logs/resource_watchdog_unit) || true")"
SELECTION_JSON="$selection" PRE_LAUNCH_HOOK="$pre_launch_hook" python3 - "$label" "$purpose" "$host" "$remote_dir" "$state" "$unit_state" "$seed_state" "$@" <<'PY'
import json, os, sys
from datetime import datetime, timezone
from pathlib import Path
label, purpose, host, remote_dir, state, unit_state, seed_state, *pairs = sys.argv[1:]
d = Path(f"logs/{label}_launch")
watch = json.load(open(d / "resource_watchdog.json"))
seed = json.load(open(d / "audit_primary_seed.json"))
choice = json.loads(os.environ["SELECTION_JSON"])["choice"]
record = {
    "recorded_at": datetime.now(timezone.utc).isoformat(), "label": label, "experiment": purpose,
    "status_at_confirmation": state, "resource_unit_state_at_confirmation": unit_state,
    "remote_host": host, "remote_directory": remote_dir,
    "host_selection": {k: choice[k] for k in ("physical_cores", "mem_available_gib", "load1", "memory_cap_gib",
                                               "shared_with", "timing_comparable")},
    "push": json.load(open(f"logs/{label}_push.json")),
    "container_id": watch["container_id"], "started_at": watch["started_at"],
    "resource_unit": (d / "resource_watchdog_unit").read_text().strip(), "resource_limits": watch,
    "launch_overrides": dict(p.split("=", 1) for p in pairs),
    "primal_policy": json.load(open(d / "audit_primal_policy.json")),
    "seed_state": seed_state, "seed_record_verified": seed["record_verified"], "seed_mesh_digest": seed["mesh_digest"],
    "mesh_backend": "snappy", "baseline_only": True,
    "mesh_refinement": json.load(open(d / "audit_mesh_refinement.json")),
    "pre_launch_hook": None, "perturbation": None,
    "shared_host_containers": choice["shared_with"],
    "timing_comparable": choice["timing_comparable"],
    "monitor_commands": [f"ssh {' '.join(choice['ssh_args'])} 'tail -n 40 {remote_dir}/logs/pipeline.log'",
                         f"ssh {' '.join(choice['ssh_args'])} 'cat {remote_dir}/logs/resource_watchdog.json'"],
}
if os.environ.get("PRE_LAUNCH_HOOK"):
    hook = json.load(open(d / "pre_launch_hook.json"))
    record["pre_launch_hook"] = {"command": os.environ["PRE_LAUNCH_HOOK"], "record": f"{d}/pre_launch_hook.json",
                                 "targets": hook.get("targets"), "digests_after": hook.get("digests_after")}
    record["perturbation"] = hook.get("perturbation")
Path(f"logs/remote_{label}.json").write_text(json.dumps(record, indent=2) + "\n")
print(json.dumps({k: record[k] for k in ("remote_host", "remote_directory", "container_id", "status_at_confirmation",
                                          "resource_unit", "resource_unit_state_at_confirmation", "launch_overrides",
                                          "timing_comparable")}, indent=2))
PY
[[ "$state" == "running" || "$state" == "exited" ]] || { echo "Unexpected container state: $state" >&2; exit 5; }
echo "Launched on $host. Record: logs/remote_${label}.json. Stop here and resume analysis when the monitor reports finished."
