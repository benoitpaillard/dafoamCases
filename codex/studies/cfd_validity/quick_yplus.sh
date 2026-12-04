#!/usr/bin/env bash
# Wall y+ of the DAFoam high-lift solution for snappy/Mantle meshes.
# run_primary (objective scenario only, writes fields), then native
# postProcess yPlus + face centres; exports yplus_<case>.csv. Inside the image.
set -o pipefail
set +u
source /home/dafoamuser/dafoam/loadDAFoam.sh >/dev/null 2>&1
ROOT=/root_study
CFDV="python3 $ROOT/study/cfdv.py"
NP="${N_PROCS:-12}"
LOG="$ROOT/logs/quick_yplus.log"
OUT="$ROOT/yplus"; mkdir -p "$OUT"
say() { printf '%s %s\n' "$(date -u +%FT%TZ)" "$*" | tee -a "$LOG"; }
AREF=14.822860841358523

export_yplus() {  # $1 case dir, $2 time, $3 name
    local d="$1" t="$2" n="$3"
    (
        set -e; cd "$d"
        sed -i 's/SpalartAllmarasFv3/SpalartAllmaras/' constant/turbulenceProperties
        sed -i 's/meshWaveFrozen/meshWave/' system/fvSchemes
        foamDictionary system/controlDict -entry writeCompression -set off > /dev/null
        rhoSimpleFoam -postProcess -func yPlus -time "$t" > logs/yplus.log 2>&1
        postProcess -func writeCellCentres -time "$t" > logs/cellcentres.log 2>&1
        python3 - "$t" "$OUT/yplus_$n.csv" <<'PY'
import gzip, re, sys
from pathlib import Path
t, out = sys.argv[1], sys.argv[2]
def read(p):
    p = Path(p)
    if p.is_file(): return p.read_text()
    return gzip.open(str(p) + ".gz", "rt").read()
def patch_values(text, patch, vector):
    m = re.search(rf"\n\s*{patch}\s*\{{(.*?)\n\s*\}}", text.split("boundaryField", 1)[1], re.S)
    body = m.group(1)
    v = re.search(r"value\s+nonuniform\s+List<\w+>\s*(\d+)\s*\((.*?)\)\s*;", body, re.S)
    if vector:
        return [tuple(map(float, a.split())) for a in re.findall(r"\(([^()]*)\)", v.group(2))]
    return [float(a) for a in v.group(2).split()]
yp = read(f"{t}/yPlus"); cc = read(f"{t}/C")
with open(out, "w") as fh:
    fh.write("patch,x,y,yplus\n")
    for patch in ("main", "flap"):
        y = patch_values(yp, patch, False); c = patch_values(cc, patch, True)
        assert len(y) == len(c), (patch, len(y), len(c))
        for (x, yy, _), v in zip(c, y):
            fh.write(f"{patch},{x:.6g},{yy:.6g},{v:.6g}\n")
print(out)
PY
    )
}

run_case() {  # name meshkey|bundle aoa
    local name="$1" meshkey="$2" aoa="$3" d="$ROOT/cases/yp_$1"
    [[ -f "$OUT/yplus_$name.csv" ]] && return 0
    say "yplus $name ($meshkey, aoa $aoa)"
    rm -rf "$d"; mkdir -p "$d"; cp -a "$ROOT/src/." "$d/"
    rm -rf "$d/constant/polyMesh" "$d/0" "$d/logs"; mkdir -p "$d/logs"
    cp -a "$ROOT/seed/cad/." "$d/cad/"; rm -rf "$d/FFD"; mkdir "$d/FFD"; cp -a "$ROOT/seed/FFD/." "$d/FFD/"
    if [[ "$meshkey" == "bundle" ]]; then
        cp -a "$ROOT/seed/case_state/polyMesh" "$d/constant/polyMesh"
        mkdir "$d/0"; cp -a "$ROOT/seed/case_state/0/." "$d/0/"
        export_yplus "$d" 0 "$name"; say "yplus $name exit=$?"; return
    fi
    (
        set -e; cd "$d"
        cp -a "$ROOT/meshes/$meshkey/constant/polyMesh" constant/polyMesh
        cp -a 0.orig 0
        $CFDV setu --file 0/U --aoa "$aoa"
        mapFields "$ROOT/seedcase" -sourceTime 0 -mapMethod cellPointInterpolate -noFunctionObjects > logs/mapFields.log 2>&1
        foamDictionary system/controlDict -entry endTime -set 8000 > /dev/null
        foamDictionary system/decomposeParDict -entry numberOfSubdomains -set "$NP" > /dev/null
        BASELINE_AOA="$aoa" PRIMAL_STOP_POLICY=residual timeout 7200 \
            mpirun --use-hwthread-cpus --bind-to none -np "$NP" python runScript.py -task run_primary > logs/run_primary.log 2>&1
        t=$(find processor0 -mindepth 1 -maxdepth 1 -type d -printf '%f\n' | awk '/^[0-9.]+$/ && $1 > 0' | sort -g | tail -1)
        reconstructPar -time "$t" > logs/reconstructPar.log 2>&1
        echo "$t" > logs/solution_time.txt
        rm -rf processor* dRdWColoring_*
    ) || { say "yplus $name: run_primary failed"; return 1; }
    cp "$d/logs/primary_state.json" "$OUT/primary_$name.json" 2>/dev/null
    export_yplus "$d" "$(cat "$d/logs/solution_time.txt")" "$name"; say "yplus $name exit=$?"
}

run_case snappy_o0_aref bundle "$AREF"
run_case mantle_aref mantle_orig "$AREF"
run_case snappy_p1_aref orig_p1 "$AREF"
run_case mantle_a13 mantle_orig 13
run_case snappy_o0_a13 orig_o0 13
say "quick yplus done"
