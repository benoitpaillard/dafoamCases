#!/usr/bin/env bash
# Mesh-only dry check of the snappy refinement study (docs/MIGRATION.md
# section 11). Generates the MESH_REFINEMENT_LEVEL_OFFSET=-1/0/+1 meshes of the
# October 5 geometry inside the exact solver image on a selected solver host
# (jony3 preferred), then collects checkMesh statistics and previews locally.
# No primal, adjoint or optimizer is run.
#
#   migration/refinement_mesh_check.sh launch     # push snapshot, start detached host job, return
#   migration/refinement_mesh_check.sh status     # host job state
#   migration/refinement_mesh_check.sh collect    # fetch evidence, analyze into logs/analysis/
#
# Host choice goes through migration/solver_hosts.py select (REMOTE_HOST pins,
# PREFER_HOST orders ties, ALLOW_SHARED_HOST=1 permits other projects'
# containers). The launch record is logs/refinement_meshes_launch.json.
set -euo pipefail
case_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$case_dir"
action="${1:-launch}"
record=logs/refinement_meshes_launch.json
seed_name=snappy_control_20261005

host_ssh() {  # host -> sets SSH/SCP/ssh_name
    mapfile -t ssh_target < <(python3 migration/solver_hosts.py ssh-args "$1")
    SSH=(ssh -o BatchMode=yes "${ssh_target[@]::${#ssh_target[@]}-1}" "${ssh_target[-1]}")
    SCP=(scp -q "${ssh_target[@]::${#ssh_target[@]}-1}")
    ssh_name="${ssh_target[-1]}"
}
field() { python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))[sys.argv[2]])' "$record" "$1"; }

case "$action" in
launch)
    [[ ! -e "$record" ]] || { echo "$record exists; move it aside to start another check." >&2; exit 3; }
    select_args=(--cores 1 --ram-gib 8 --seed "$seed_name" --prefer "${PREFER_HOST:-jony3}" --json)
    [[ "${ALLOW_SHARED_HOST:-0}" != "1" ]] || select_args+=(--allow-shared)
    [[ "${REMOTE_HOST:-auto}" == "auto" ]] || select_args+=(--host "$REMOTE_HOST")
    selection="$(python3 migration/solver_hosts.py select "${select_args[@]}")" \
        || { echo "No eligible solver host:" >&2; echo "$selection" >&2; exit 4; }
    host="$(python3 -c 'import json,sys; print(json.loads(sys.argv[1])["choice"]["host"])' "$selection")"
    host_ssh "$host"
    runs_root="$(python3 -c 'import json,sys; print(json.loads(sys.argv[1])["choice"]["runs_root"])' "$selection")"
    seed_state="$(python3 -c 'import json,sys; print(json.loads(sys.argv[1])["choice"]["seed_state"])' "$selection")"
    image="$(python3 -c 'import json; print(json.load(open("migration/hosts.json"))["image"])')"
    bash migration/check_project.sh >/dev/null
    stamp="$(date -u +%Y%m%dT%H%M%SZ)"
    label="refinement_meshes_$stamp"
    remote_dir="$runs_root/multi-element-refinement-meshes-$stamp"
    push_args=(--host "$ssh_name" --remote-dir "$remote_dir" --label "$label" --mesh-backend snappy
               --experiment "Mesh-only refinement check: MESH_REFINEMENT_LEVEL_OFFSET -1/0/+1 at the October 5 geometry; no solve")
    for option in "${ssh_target[@]::${#ssh_target[@]}-1}"; do push_args+=("--ssh-option=$option"); done
    python3 migration/push_source_snapshot.py "${push_args[@]}" > "logs/${label}_push.json"
    unit="dafoam-refinement-meshes-$stamp"
    "${SSH[@]}" "set -euo pipefail; cd $(printf '%q' "$remote_dir"); \
        systemd-run --user --unit $unit --working-directory=$(printf '%q' "$remote_dir") \
            --setenv=DAFOAM_IMAGE=$(printf '%q' "$image") \
            --property=ExecStopPost='-/usr/bin/docker stop --time 10 dafoam-two-element-refinement-mesh' \
            /bin/bash migration/refinement_mesh_host.sh $(printf '%q' "$seed_state") -1 0 1 >/dev/null; \
        sleep 3; systemctl --user is-active $unit || true"
    python3 - "$record" "$host" "$remote_dir" "$unit" "$seed_state" "$image" "$label" "$selection" <<'PY'
import json, sys
from datetime import datetime, timezone
path, host, remote_dir, unit, seed_state, image, label, selection = sys.argv[1:]
choice = json.loads(selection)["choice"]
json.dump({"recorded_at": datetime.now(timezone.utc).isoformat(), "host": host, "ssh_args": choice["ssh_args"],
           "remote_directory": remote_dir, "unit": unit, "seed_state": seed_state, "image": image,
           "snapshot_label": label, "offsets": [-1, 0, 1], "solves_run": False,
           "shared_with": choice["shared_with"],
           "status_command": "migration/refinement_mesh_check.sh status"}, open(path, "w"), indent=2)
PY
    echo "Mesh-only check started on $host ($unit). Follow: migration/refinement_mesh_check.sh status"
    ;;
status)
    host_ssh "$(field host)"
    remote_dir="$(field remote_directory)"
    "${SSH[@]}" "cat $remote_dir/logs/refinement_meshes/status.json 2>/dev/null || echo '{\"state\": \"not started\"}'; \
        systemctl --user is-active $(field unit) || true"
    ;;
collect)
    host_ssh "$(field host)"
    remote_dir="$(field remote_directory)"
    state="$("${SSH[@]}" "python3 -c 'import json; print(json.load(open(\"$remote_dir/logs/refinement_meshes/status.json\"))[\"state\"])'")"
    [[ "$state" == "finished" ]] || { echo "Host job state is '$state'; collect after it finishes." >&2; exit 75; }
    out="logs/analysis/refinement_meshes_${2:-$(date -u +%Y%m%d)}"
    mkdir -p "$out/evidence"
    "${SCP[@]}" "$ssh_name:$remote_dir/logs/refinement_meshes_evidence.tar.gz{,.sha256}" "$out/"
    (cd "$out" && sha256sum -c --quiet <(sed 's#  .*/#  #' refinement_meshes_evidence.tar.gz.sha256))
    tar -C "$out/evidence" -xzf "$out/refinement_meshes_evidence.tar.gz" --strip-components=1
    cp "$record" "$out/launch_record.json"
    cp "logs/$(field snapshot_label)_source_snapshot.json" "$out/source_snapshot.json" 2>/dev/null || true
    python3 post/analyze_refinement_meshes.py --evidence "$out/evidence" --output "$out"
    (cd "$out" && find . -type f ! -name SHA256SUMS ! -path './evidence/*/polyMesh/*' -print0 | sort -z \
        | xargs -0 sha256sum > SHA256SUMS)
    echo "Analysis: $out/analysis.json, $out/stats_table.md, $out/mesh_preview_offset_*.png"
    ;;
*)
    echo "Usage: $0 launch|status|collect [date]" >&2
    exit 2
    ;;
esac
