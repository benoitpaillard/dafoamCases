#!/usr/bin/env bash
# Quick Mantle comparison: production model (run_model) on the Mantle mesh of
# studies/mesh_study (Oct 5 geometry, reference domain), same settings as the
# snappy cases of run_study.sh. Runs INSIDE the image, study root at /root_study.
set -o pipefail
set +u
source /home/dafoamuser/dafoam/loadDAFoam.sh >/dev/null 2>&1
ROOT=/root_study
CFDV="python3 $ROOT/study/cfdv.py"
NP="${N_PROCS:-8}"
LOG="$ROOT/logs/quick_mantle.log"
say() { printf '%s %s\n' "$(date -u +%FT%TZ)" "$*" | tee -a "$LOG"; }

for aoa in 14.822860841358523 13; do
    tag=$([[ $aoa == 13 ]] && echo a13 || echo aref)
    name="mantle_orig_$tag"; d="$ROOT/cases/$name"
    [[ -f "$d/result.json" ]] && continue
    say "case $name aoa=$aoa"
    rm -rf "$d"; mkdir -p "$d"; cp -a "$ROOT/src/." "$d/"
    rm -rf "$d/constant/polyMesh" "$d/0" "$d/logs"; mkdir -p "$d/logs"
    cp -a "$ROOT/seed/cad/." "$d/cad/"; rm -rf "$d/FFD"; mkdir "$d/FFD"; cp -a "$ROOT/seed/FFD/." "$d/FFD/"
    printf '{"case":"%s","phase":"mantle","solver":"DARhoSimpleFoam run_model","mesh":"mantle_orig (studies/mesh_study)","domain_half_m":"orig","bc":"inletOutlet","refinement_offset":0,"aoa_requested_deg":%s,"compare_reference":1,"stop_policy":"residual","iteration_cap":8000,"n_procs":%s}\n' \
        "$name" "$aoa" "$NP" > "$d/meta.json"
    t0=$SECONDS
    (
        set -e; cd "$d"
        cp -a "$ROOT/meshes/mantle_orig/constant/polyMesh" constant/polyMesh
        cp -a 0.orig 0
        $CFDV setu --file 0/U --aoa "$aoa"
        mapFields "$ROOT/seedcase" -sourceTime 0 -mapMethod cellPointInterpolate -noFunctionObjects > logs/mapFields.log 2>&1
        foamDictionary system/controlDict -entry endTime -set 8000 > /dev/null
        BASELINE_AOA="$aoa" PRIMAL_STOP_POLICY=residual N_PROCS="$NP" MPI_BIND_TO_CORES=0 \
            timeout 7200 ./workflow.sh primal > logs/run_model.log 2>&1
    ); rc=$?
    $CFDV result --case "$d" --meta "$d/meta.json" --output "$d/result.json" > /dev/null 2>&1
    python3 - "$d/result.json" "$rc" "$((SECONDS - t0))" <<'PY'
import json, sys
p, rc, wall = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
r = json.load(open(p)); r["exit_code"] = rc; r["wall_seconds"] = wall
json.dump(r, open(p, "w"), indent=2)
PY
    rm -rf "$d"/processor* "$d"/dRdWColoring_*
    say "case $name exit=$rc $(python3 -c "import json;r=json.load(open('$d/result.json'));print({k:r.get(k) for k in ('status','CL','stall_probe_CL','lift_slope_margin','main_separation','CL_last_iter','mainSeparation_last_iter')})")"
done
say "quick mantle done"
