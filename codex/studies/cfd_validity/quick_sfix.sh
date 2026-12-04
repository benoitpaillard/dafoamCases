#!/usr/bin/env bash
# Inside the image. Repair attempt for snappy +2 (d100): three dict variants meshed in parallel,
# each screened by 300 native-SA iterations at 8 deg (mapped Oct 5 seed). The first stable variant in
# preference order (quality < layers5 < both) runs the production list 8/9/10 deg at N_PROCS, cap 16000.
STUDY_LIB_ONLY=1 source /root_study/study/run_study.sh
declare -A SETS=(
  [quality]="meshQualityControls.maxConcave=50@meshQualityControls.maxNonOrtho=55@meshQualityControls.relaxed.maxNonOrtho=60@snapControls.nSmoothPatch=10"
  [layers5]="sed=s/nSurfaceLayers[[:space:]]\+3;/nSurfaceLayers 5;/"
  [both]="meshQualityControls.maxConcave=50@meshQualityControls.maxNonOrtho=55@meshQualityControls.relaxed.maxNonOrtho=60@snapControls.nSmoothPatch=10@sed=s/nSurfaceLayers[[:space:]]\+3;/nSurfaceLayers 5;/"
)
ORDER=(quality layers5 both)
screen() {  # $1 variant
    local key="d100_p2_$1" d="$ROOT/diag/sfix_$1"
    SNAPPY_SETS="${SETS[$1]}" mesh "$key" 100 2 || { echo fail > "$ROOT/diag/sfix_$1.verdict"; return; }
    rm -rf "$d"; mkdir -p "$d/constant" "$d/logs"
    cp -a "$SRC/system" "$d/system"; cp -a "$SRC/0.orig" "$d/0.orig"
    cp -a "$SRC/constant/thermophysicalProperties" "$d/constant/"
    sed 's/SpalartAllmarasFv3/SpalartAllmaras/' "$SRC/constant/turbulenceProperties" > "$d/constant/turbulenceProperties"
    (
        cd "$d"; cp -a "$ROOT/meshes/$key/constant/polyMesh" constant/polyMesh; cp -a 0.orig 0
        $CFDV setu --file 0/U --aoa 8
        mapFields "$ROOT/seedcase" -sourceTime 0 -mapMethod cellPointInterpolate -noFunctionObjects > logs/mapFields.log 2>&1
        native_dicts "$d" 8 steady 300 300
        foamDictionary system/decomposeParDict -entry numberOfSubdomains -set 8 > /dev/null
        decomposePar -force > logs/decompose.log 2>&1
        mpirun -np 8 rhoSimpleFoam -parallel > logs/solver.log 2>&1
    ); local rc=$?
    local last; last=$(grep '^Time = ' "$d/logs/solver.log" | tail -1 | awk '{print $3}')
    if [[ $rc -eq 0 && "$last" == 300 ]]; then echo pass > "$ROOT/diag/sfix_$1.verdict"; else echo "fail rc=$rc last=$last" > "$ROOT/diag/sfix_$1.verdict"; fi
    say "sfix screen $1: $(cat "$ROOT/diag/sfix_$1.verdict") cells=$(head -c 120 "$ROOT/meshes/$key/logs/meshinfo.json")"
}
for v in "${ORDER[@]}"; do screen "$v" & done; wait
for v in "${ORDER[@]}"; do
    if [[ "$(cat "$ROOT/diag/sfix_$v.verdict")" == pass ]]; then
        say "sfix: production with variant $v"
        for a in 8 9 10; do dafoam "pol_d100_p2${v}_a$a" polar_p2fix "d100_p2_$v" "$a" 100 2 0 </dev/null; done
        say "=== sfix finished ($v)"; exit 0
    fi
done
say "=== sfix: no stable variant"
