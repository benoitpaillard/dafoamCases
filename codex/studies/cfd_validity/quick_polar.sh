#!/usr/bin/env bash
# Run a list of production-model cases: each line "name phase meshkey aoa half offset".
# Usage (inside the image): quick_polar.sh LISTFILE
STUDY_LIB_ONLY=1 source /root_study/study/run_study.sh
export DAFOAM_BIND=0
# fd 3: mpirun inherits stdin and would swallow the list otherwise
while read -r -u 3 name phase mesh aoa half off; do
    [[ -z "$name" || "$name" == \#* ]] && continue
    [[ -f "$ROOT/cases/$name/result.json" ]] && { say "skip $name: already done"; continue; }
    [[ -f "$ROOT/meshes/$mesh/.ok" ]] || { say "skip $name: mesh $mesh missing"; continue; }
    dafoam "$name" "$phase" "$mesh" "$aoa" "$half" "$off" 0 </dev/null
done 3< "$1"
say "=== list $1 finished"
