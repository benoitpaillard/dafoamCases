#!/usr/bin/env bash
# Wait for a detached solver-image transfer to finish, then run one command.
# Meant for `systemd-run --user` on the workstation so the launch happens
# without a session, e.g.:
#   systemd-run --user --unit codex-when-image-ready-jony4 \
#     "$PWD/tasks/when_image_ready.sh" jony3 jony4 env REMOTE_HOST=auto PREFER_HOST=jony4 "$PWD/tasks/run_task.sh" run 1.6
#
#   tasks/when_image_ready.sh <source_host> <dest_host> <command...>
set -euo pipefail
case_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$case_dir"
source_host="${1:?source host}"; dest_host="${2:?destination host}"; shift 2
(($#)) || { echo "A command to run after the transfer is required." >&2; exit 2; }
max_minutes="${MAX_WAIT_MINUTES:-240}"
log="logs/tasks/when_image_ready_${dest_host}.log"
mkdir -p logs/tasks
for ((minute = 0; minute < max_minutes; minute++)); do
    status="$(migration/transfer_solver_image.sh --status "$source_host" "$dest_host" 2>&1 || true)"
    if grep -q '"status":"finished"' <<<"$status"; then
        printf '%s transfer finished; running: %s\n' "$(date -u +%FT%TZ)" "$*" | tee -a "$log"
        exec "$@" 2>&1 | tee -a "$log"
    fi
    if grep -q '"status":"failed"' <<<"$status"; then
        printf '%s transfer FAILED; not launching.\n%s\n' "$(date -u +%FT%TZ)" "$status" | tee -a "$log"
        exit 1
    fi
    sleep 60
done
printf '%s gave up after %s minutes; transfer still not finished.\n' "$(date -u +%FT%TZ)" "$max_minutes" | tee -a "$log"
exit 3
