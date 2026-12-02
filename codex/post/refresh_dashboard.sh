#!/usr/bin/env bash
set -euo pipefail

case_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$case_dir"

# Rendering is incremental: existing images whose U field and mesh have not
# changed are skipped.  This makes the same command suitable during and after
# a long remeshing workflow.
python3 post/render_u_fields.py "$@"
python3 post/render_structured_mesh_steps.py
python3 post/plot_optimization.py
