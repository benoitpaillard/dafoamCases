#!/usr/bin/env bash
set -u

case_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
interval="${DASHBOARD_INTERVAL:-20}"
dashboard_python="${DASHBOARD_PYTHON:-python3}"

while true; do
    "$dashboard_python" "$case_dir/post/render_u_fields.py" >> "$case_dir/logs/dashboard.log" 2>&1 || true
    "$dashboard_python" "$case_dir/post/render_structured_mesh_steps.py" >> "$case_dir/logs/dashboard.log" 2>&1 || true
    "$dashboard_python" "$case_dir/post/plot_optimization.py" >> "$case_dir/logs/dashboard.log" 2>&1 || true
    optimization_state="$(docker inspect --format '{{.State.Status}}' dafoam-two-element-maxlift 2>/dev/null || true)"
    mesh_state="$(docker inspect --format '{{.State.Status}}' dafoam-structured-mesh-trial 2>/dev/null || true)"
    primal_state="$(docker inspect --format '{{.State.Status}}' dafoam-structured-primal 2>/dev/null || true)"
    if [[ "$optimization_state" != "running" && "$mesh_state" != "running" && "$primal_state" != "running" ]]; then
        "$dashboard_python" "$case_dir/post/render_u_fields.py" >> "$case_dir/logs/dashboard.log" 2>&1 || true
        "$dashboard_python" "$case_dir/post/render_structured_mesh_steps.py" >> "$case_dir/logs/dashboard.log" 2>&1 || true
        "$dashboard_python" "$case_dir/post/plot_optimization.py" >> "$case_dir/logs/dashboard.log" 2>&1 || true
        exit 0
    fi
    sleep "$interval"
done
