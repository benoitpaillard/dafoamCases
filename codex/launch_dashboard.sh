#!/usr/bin/env bash
set -euo pipefail

case_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
requested_port="${DASHBOARD_PORT:-8765}"
interval="${DASHBOARD_INTERVAL:-20}"
dashboard_python="${DASHBOARD_PYTHON:-$(command -v python3)}"
if [[ ! -x "$dashboard_python" ]]; then
    echo "DASHBOARD_PYTHON must identify an executable host Python interpreter." >&2
    exit 3
fi
watcher_unit="dafoam-optimization-dashboard-watcher.service"
server_unit="dafoam-optimization-dashboard-server.service"
mkdir -p "$case_dir/logs"

dashboard_at_port() {
    "$dashboard_python" - "$1" <<'PY' >/dev/null 2>&1
import sys
import urllib.request

with urllib.request.urlopen(
    f"http://127.0.0.1:{int(sys.argv[1])}/optimization_dashboard.html",
    timeout=2,
) as response:
    if b"DAFoam optimization dashboard" not in response.read(512):
        raise SystemExit(1)
PY
}

port_available() {
    "$dashboard_python" - "$1" <<'PY' >/dev/null 2>&1
import socket
import sys

with socket.socket() as stream:
    stream.bind(("127.0.0.1", int(sys.argv[1])))
PY
}

port=""
server_ready=0
port_file="$case_dir/logs/dashboard_port"
if [[ -f "$port_file" ]]; then
    saved_port="$(<"$port_file")"
    if [[ "$saved_port" =~ ^[1-9][0-9]*$ ]] && dashboard_at_port "$saved_port"; then
        port="$saved_port"
        server_ready=1
    fi
fi
if [[ -z "$port" ]]; then
    for (( candidate_port=requested_port; candidate_port<requested_port+20; candidate_port++ )); do
        if dashboard_at_port "$candidate_port"; then
            port="$candidate_port"
            server_ready=1
            break
        fi
        if port_available "$candidate_port"; then
            port="$candidate_port"
            break
        fi
    done
fi
if [[ -z "$port" ]]; then
    echo "No free dashboard port was found from $requested_port through $((requested_port + 19))." >&2
    exit 3
fi
printf '%s\n' "$port" > "$port_file"

if ! "$dashboard_python" "$case_dir/post/plot_optimization.py"; then
    echo "No live or archived optimization evaluations are available yet; the watcher will retry."
fi

watcher_pid_file="$case_dir/logs/dashboard_watcher.pid"
if [[ -f "$watcher_pid_file" ]] && kill -0 "$(<"$watcher_pid_file")" 2>/dev/null; then
    echo "Dashboard watcher is already running (PID $(<"$watcher_pid_file"))."
elif systemctl --user is-active --quiet "$watcher_unit" 2>/dev/null; then
    watcher_pid="$(systemctl --user show "$watcher_unit" --property MainPID --value)"
    printf '%s\n' "$watcher_pid" > "$watcher_pid_file"
    echo "Dashboard watcher service is already running (PID $watcher_pid)."
else
    systemctl --user reset-failed "$watcher_unit" >/dev/null 2>&1 || true
    systemd-run --user --quiet --collect \
        --unit "${watcher_unit%.service}" \
        --setenv "DASHBOARD_INTERVAL=$interval" \
        --setenv "DASHBOARD_PYTHON=$dashboard_python" \
        --property StandardOutput=null --property StandardError=null \
        "$case_dir/post/watch_optimization.sh"
    watcher_pid="$(systemctl --user show "$watcher_unit" --property MainPID --value)"
    printf '%s\n' "$watcher_pid" > "$watcher_pid_file"
    echo "Started dashboard watcher service (PID $watcher_pid)."
fi

server_pid_file="$case_dir/logs/dashboard_server.pid"
if [[ "$server_ready" == "1" ]]; then
    echo "Dashboard server is already available on port $port."
else
    systemctl --user stop "$server_unit" >/dev/null 2>&1 || true
    systemctl --user reset-failed "$server_unit" >/dev/null 2>&1 || true
    systemd-run --user --quiet --collect \
        --unit "${server_unit%.service}" \
        --property "StandardOutput=append:$case_dir/logs/dashboard_server.log" \
        --property "StandardError=append:$case_dir/logs/dashboard_server.log" \
        "$dashboard_python" -m http.server "$port" --bind 127.0.0.1 --directory "$case_dir/logs"
    server_pid="$(systemctl --user show "$server_unit" --property MainPID --value)"
    printf '%s\n' "$server_pid" > "$server_pid_file"
    echo "Started dashboard server service on port $port (PID $server_pid)."
fi

dashboard_url="http://127.0.0.1:${port}/optimization_dashboard.html"
printf '%s\n' "$dashboard_url" > "$case_dir/logs/dashboard_url"
echo "Open $dashboard_url"
