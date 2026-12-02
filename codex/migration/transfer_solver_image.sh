#!/usr/bin/env bash
# Copy the exact saved solver image between registry hosts without a registry
# server: `docker save | zstd | ssh | docker load`, run as a detached
# user-systemd unit on the source host so it survives this session. The
# destination image ID is verified against handoff/environment.json when the
# unit finishes. One unit per destination.
#
#   migration/transfer_solver_image.sh <source_host> <dest_host>   # registry names
#   migration/transfer_solver_image.sh --status <source_host> <dest_host>
#
# The source host reaches the destination by the destination's ssh_target
# (Tailscale MagicDNS resolves the jony* names between the hosts); set
# DEST_FROM_SOURCE=user@addr to override.
set -euo pipefail
case_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$case_dir"
image="$(python3 -c 'import json; print(json.load(open("migration/hosts.json"))["image"])')"
expected_id="$(python3 -c 'import json; print(json.load(open("handoff/environment.json"))["image"]["Id"])')"

host_ssh() {  # host_ssh <registry name> -> prints ssh argv words (options + target), one per line
    python3 migration/solver_hosts.py ssh-args "$1"
}

mode=transfer
if [[ "${1:-}" == "--status" ]]; then mode=status; shift; fi
source_host="${1:?source host (registry name)}"
dest_host="${2:?destination host (registry name)}"
mapfile -t src < <(host_ssh "$source_host")
mapfile -t dst < <(host_ssh "$dest_host")
SRC=(ssh -o BatchMode=yes "${src[@]}")
DST=(ssh -o BatchMode=yes "${dst[@]}")
# Between the hosts the plain registry name resolves through Tailscale
# MagicDNS; the ssh_target may be a workstation-only alias (jony4-anywhere).
dest_from_source="${DEST_FROM_SOURCE:-$dest_host}"
unit="dafoam-image-transfer-$dest_host"
status_file="~/dafoam-image-transfer-$dest_host.status"
log_file="~/dafoam-image-transfer-$dest_host.log"

if [[ "$mode" == "status" ]]; then
    "${SRC[@]}" "systemctl --user is-active $unit 2>/dev/null || true; cat $status_file 2>/dev/null || echo 'no status file yet'; tail -n 3 $log_file 2>/dev/null"
    echo "destination image: $("${DST[@]}" "docker image inspect --format '{{.Id}}' $image 2>/dev/null || echo absent")"
    exit 0
fi

if "${DST[@]}" "docker image inspect --format '{{.Id}}' $image 2>/dev/null" | grep -qx "$expected_id"; then
    echo "$dest_host already has the exact image; nothing to transfer."
    exit 0
fi
source_id="$("${SRC[@]}" "docker image inspect --format '{{.Id}}' $image")"
[[ "$source_id" == "$expected_id" ]] || { echo "Source image ID $source_id differs from the handoff record." >&2; exit 3; }
"${SRC[@]}" "ssh -o BatchMode=yes -o ConnectTimeout=15 $dest_from_source 'docker version --format {{.Server.Version}}' >/dev/null" \
    || { echo "$source_host cannot reach Docker on $dest_from_source over ssh." >&2; exit 3; }
if "${SRC[@]}" "systemctl --user is-active --quiet $unit"; then
    echo "Transfer unit $unit is already running on $source_host; use --status." >&2
    exit 4
fi
free_gib="$("${DST[@]}" "df -k ~ | awk 'NR==2{printf \"%d\", \$4/1048576}'")"
(( free_gib >= 20 )) || { echo "$dest_host has only ${free_gib} GiB free; the image needs ~9 GiB to load plus run space." >&2; exit 3; }

compress="gzip -1"; decompress="gzip -d"
if "${SRC[@]}" "command -v zstd >/dev/null && ssh -o BatchMode=yes $dest_from_source 'command -v zstd' >/dev/null"; then
    compress="zstd -T4 -3 -q"; decompress="zstd -d -q"
fi
"${SRC[@]}" "cat > ~/dafoam-image-transfer-$dest_host.sh" <<EOF
#!/usr/bin/env bash
set -o pipefail
status=$status_file; log=$log_file
start=\$(date -u +%FT%TZ)
printf '{"status":"transferring","image":"$image","destination":"$dest_from_source","started_at":"%s","compression":"$compress"}\n' "\$start" > \$status
docker image save "$image" | $compress | ssh -o BatchMode=yes "$dest_from_source" "$decompress | docker load" >>\$log 2>&1
rc=\$?
dest_id=\$(ssh -o BatchMode=yes "$dest_from_source" "docker image inspect --format '{{.Id}}' $image" 2>/dev/null)
if [[ \$rc -eq 0 && "\$dest_id" == "$expected_id" ]]; then state=finished; else state=failed; fi
printf '{"status":"%s","exit":%d,"destination_image_id":"%s","expected_image_id":"$expected_id","started_at":"%s","finished_at":"%s"}\n' "\$state" "\$rc" "\$dest_id" "\$start" "\$(date -u +%FT%TZ)" > \$status
EOF
"${SRC[@]}" "chmod +x ~/dafoam-image-transfer-$dest_host.sh; : > $log_file; systemd-run --user --unit $unit --collect ~/dafoam-image-transfer-$dest_host.sh"
echo "Image transfer $source_host -> $dest_host started as user unit '$unit' (8.3 GB uncompressed; duration depends on the link)."
echo "Check: migration/transfer_solver_image.sh --status $source_host $dest_host"
