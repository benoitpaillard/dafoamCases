#!/usr/bin/env bash
# Show the state of the last launched study; --fetch also copies the compact results here.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
rec="$here/launch_record.json"
host=$(python3 -c "import json;print(json.load(open('$rec'))['host'])")
root=$(python3 -c "import json;print(json.load(open('$rec'))['root'])")
name=$(python3 -c "import json;print(json.load(open('$rec'))['container'])")
ssh "$host" "docker ps -a --filter name=$name --format '{{.Names}} {{.Status}}'; cat $root/logs/status.json 2>/dev/null; echo; tail -n 25 $root/logs/driver.log 2>/dev/null; echo; column -s, -t < $root/results.csv 2>/dev/null | cut -c1-220"
if [[ "${1:-}" == "--fetch" ]]; then
    mkdir -p "$here/results"
    rsync -a --include '*/' --include 'result.json' --include 'meta.json' --include 'clwindow.json' \
        --include 'meshinfo.json' --include 'checkMesh.log' --include 'run_model.log' --include 'baseline.json' \
        --include 'cad_regen_diff.txt' --include 'ffd_regen_diff.txt' --include 'blockmesh_layout.json' \
        --include 'snappy_levels.json' --include 'coefficient*.dat' --include 'solver.log' --exclude '*' \
        "$host:$root/cases" "$host:$root/meshes" "$here/results/"
    rsync -a "$host:$root/logs" "$host:$root/results.csv" "$host:$root/results.json" "$here/results/" 2>/dev/null || true
    echo "fetched into $here/results"
fi
