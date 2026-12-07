#!/usr/bin/env bash
# codex CFD-validity study driver. Runs INSIDE the exact solver image, with the
# study root mounted at /root_study (see launch_jony3.sh). Sequential cases,
# each failure is recorded and the driver continues, except the phase-0 gate.
set -uo pipefail

ROOT="${STUDY_ROOT:-/root_study}"
NP="${N_PROCS:-16}"
CAP="${PRIMAL_CAP:-8000}"
CASE_TIMEOUT="${CASE_TIMEOUT:-14400}"
AOA_REF="14.822860841358523"
MIN_FREE_GIB="${MIN_FREE_GIB:-10}"
SRC="$ROOT/src"
SEED="$ROOT/seed"
STUDY="$ROOT/study"
CFDV="python3 $STUDY/cfdv.py"
LOG="$ROOT/logs/driver.log"
mkdir -p "$ROOT/logs" "$ROOT/cases" "$ROOT/meshes"

# loadDAFoam.sh references unset variables: load it without -u.
set +u
# shellcheck disable=SC1091
source /home/dafoamuser/dafoam/loadDAFoam.sh >/dev/null 2>&1
set -u
command -v mapFields >/dev/null || { echo "OpenFOAM/DAFoam environment not loaded" >&2; exit 3; }

say() { printf '%s %s\n' "$(date -u +%FT%TZ)" "$*" | tee -a "$LOG"; }
status() { printf '{"time":"%s","phase":"%s","case":"%s","state":"%s"}\n' \
    "$(date -u +%FT%TZ)" "$1" "$2" "$3" > "$ROOT/logs/status.json"; }
summarize() { $CFDV summarize --root "$ROOT" >> "$LOG" 2>&1 || true; }
disk_ok() {
    local free; free=$(df -Pk "$ROOT" | awk 'NR==2{print int($4/1048576)}')
    (( free >= MIN_FREE_GIB )) || { say "STOP: only ${free} GiB free (< ${MIN_FREE_GIB})"; return 1; }
}

copy_src() {  # $1 destination: codex sources + Oct 5 CAD/FFD
    mkdir -p "$1"
    cp -a "$SRC/." "$1/"
    rm -rf "$1/constant/polyMesh" "$1/0" "$1/processor"* "$1/logs"
    mkdir -p "$1/logs" "$1/FFD"
    cp -a "$SEED/cad/." "$1/cad/"
    cp -a "$SEED/FFD/." "$1/FFD/"
}

# Seed source case for mapFields: Oct 5 polyMesh and converged high-lift fields.
make_seedcase() {
    local d="$ROOT/seedcase"
    [[ -f "$d/.ready" ]] && return 0
    rm -rf "$d"; mkdir -p "$d/constant" "$d/0"
    cp -a "$SRC/system" "$d/system"
    cp -a "$SRC/constant/thermophysicalProperties" "$SRC/constant/turbulenceProperties" "$d/constant/"
    cp -a "$SEED/case_state/polyMesh" "$d/constant/polyMesh"
    cp -a "$SEED/case_state/0/." "$d/0/"
    touch "$d/.ready"
}

# mesh KEY HALF OFFSET  (HALF=orig keeps the reference blockMeshDict)
mesh() {
    local key="$1" half="$2" off="$3" d="$ROOT/meshes/$1"
    [[ -f "$d/.ok" ]] && return 0
    [[ -f "$d/.failed" ]] && return 1
    disk_ok || return 1
    say "mesh $key (half=$half offset=$off)"
    status mesh "$key" running
    rm -rf "$d"; copy_src "$d"
    (
        set -e
        cd "$d"
        python cad/generate_geometry.py --preserve-profiles > logs/cad.log 2>&1
        # keep the exact Oct 5 CAD/FFD inputs; record whether regeneration changed them
        diff -rq cad "$SEED/cad" > logs/cad_regen_diff.txt 2>&1 || true
        diff -rq FFD "$SEED/FFD" > logs/ffd_regen_diff.txt 2>&1 || true
        cp -a "$SEED/cad/." cad/; rm -rf FFD; mkdir FFD; cp -a "$SEED/FFD/." FFD/
        if [[ "$half" != "orig" ]]; then
            $CFDV blockmesh --half "$half" --output system/blockMeshDict > logs/blockmesh_layout.json
        fi
        args=(-overwrite)
        if [[ "$off" != "0" ]]; then
            extra=(); [[ "$off" -ge 2 ]] && extra=(--max-global-cells 40000000)
            $CFDV snappydict --case . --offset "$off" --output system/snappyHexMeshDict.study "${extra[@]}" \
                > logs/snappy_levels.json
            args+=(-dict system/snappyHexMeshDict.study)
            # optional overrides "entry=value@entry=value" (key "sed" = sed expression) (study variants only), recorded in logs
            if [[ -n "${SNAPPY_SETS:-}" ]]; then
                echo "$SNAPPY_SETS" > logs/snappy_overrides.txt
                while IFS='=' read -r k v; do
                    if [[ "$k" == sed ]]; then sed -i "$v" system/snappyHexMeshDict.study
                    elif [[ -n "$k" ]]; then foamDictionary system/snappyHexMeshDict.study -entry "$k" -set "$v" > /dev/null; fi
                done <<< "${SNAPPY_SETS//@/$'\n'}"
            fi
        fi
        rm -rf constant/polyMesh constant/extendedFeatureEdgeMesh 0
        {
            blockMesh
            surfaceFeatureExtract
            snappyHexMesh "${args[@]}"
            extrudeMesh
            transformPoints -scale '(1 1 0.1)'
            createPatch -overwrite
            renumberMesh -overwrite
        } > logs/mesh.log 2>&1
        checkMesh -allGeometry -allTopology > logs/checkMesh.log 2>&1 || true
        $CFDV meshinfo --case . > logs/meshinfo.json
    )
    local rc=$?
    if [[ $rc -eq 0 ]] && [[ -f "$d/constant/polyMesh/owner" || -f "$d/constant/polyMesh/owner.gz" ]]; then
        touch "$d/.ok"; say "mesh $key ok: $(cat "$d/logs/meshinfo.json" 2>/dev/null | head -c 200)"
        return 0
    fi
    touch "$d/.failed"; say "mesh $key FAILED (see $d/logs/mesh.log)"; return 1
}

# dafoam NAME PHASE MESHKEY|bundle AOA HALF OFFSET [compare_reference=0|1]
# Production model: runScript.py -task run_model (CL, CL at AOA-1, margin,
# separation), residual stopping, cap $CAP, Oct 5 fields mapped as seed.
dafoam() {
    local name="$1" phase="$2" meshkey="$3" aoa="$4" half="$5" off="$6" cmp="${7:-0}"
    local d="$ROOT/cases/$name"
    [[ -f "$d/result.json" ]] && { say "skip $name (done)"; return 0; }
    disk_ok || return 1
    say "case $name: $phase mesh=$meshkey aoa=$aoa"
    status "$phase" "$name" running
    rm -rf "$d"; copy_src "$d"
    printf '{"case":"%s","phase":"%s","solver":"DARhoSimpleFoam run_model","mesh":"%s","domain_half_m":"%s","bc":"inletOutlet","refinement_offset":%s,"aoa_requested_deg":%s,"compare_reference":%s,"stop_policy":"residual","iteration_cap":%s}\n' \
        "$name" "$phase" "$meshkey" "$half" "$off" "$aoa" "$cmp" "$CAP" > "$d/meta.json"
    local t0=$SECONDS rc=0
    (
        set -e
        cd "$d"
        if [[ "$meshkey" == "bundle" ]]; then
            cp -a "$SEED/case_state/polyMesh" constant/polyMesh
            mkdir 0; cp -a "$SEED/case_state/0/." 0/
        else
            cp -a "$ROOT/meshes/$meshkey/constant/polyMesh" constant/polyMesh
            cp -a 0.orig 0
            $CFDV setu --file 0/U --aoa "$aoa"
            # DAFOAM_SEED=none: cold start from 0.orig (incompressible chain; the Oct 5 seed is compressible)
            if [[ "${DAFOAM_SEED:-oct5}" != none ]]; then
                mapFields "$ROOT/seedcase" -sourceTime 0 -mapMethod cellPointInterpolate \
                    -noFunctionObjects > logs/mapFields.log 2>&1
            fi
        fi
        foamDictionary system/controlDict -entry endTime -set "$CAP" > /dev/null
        # optional study-only case edits (recorded), e.g. relaxation variants
        if [[ -n "${DAFOAM_HOOK:-}" ]]; then echo "$DAFOAM_HOOK" > logs/dafoam_hook.txt; eval "$DAFOAM_HOOK"; fi
        touch twoElement.foam
        BASELINE_AOA="$aoa" PRIMAL_STOP_POLICY=residual N_PROCS="$NP" MPI_BIND_TO_CORES="${DAFOAM_BIND:-1}" \
            timeout "$CASE_TIMEOUT" ./workflow.sh primal > logs/run_model.log 2>&1
    ) || rc=$?
    $CFDV result --case "$d" --meta "$d/meta.json" --output "$d/result.json" > /dev/null 2>&1
    python3 - "$d/result.json" "$rc" "$((SECONDS - t0))" <<'PY'
import json, sys
p, rc, wall = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
r = json.load(open(p)); r["exit_code"] = rc; r["wall_seconds"] = wall
json.dump(r, open(p, "w"), indent=2)
PY
    rm -rf "$d"/processor* "$d"/dRdWColoring_*
    say "case $name exit=$rc CL=$(python3 -c "import json;print(json.load(open('$d/result.json')).get('CL'))")"
    summarize
    return $rc
}

# ------------------------------------------------------------ native solver
rho_inf="1.2252254"
native_dicts() {  # $1 case dir, $2 aoa, $3 mode steady|unsteady, $4 end, $5 writeInterval
    local d="$1" aoa="$2" mode="$3" end="$4" wi="$5"
    local ld dd
    ld=$(python3 -c "import math;a=math.radians($aoa);print(f'({-math.sin(a):.12g} {math.cos(a):.12g} 0)')")
    dd=$(python3 -c "import math;a=math.radians($aoa);print(f'({math.cos(a):.12g} {math.sin(a):.12g} 0)')")
    local app="rhoSimpleFoam" timing="deltaT 1; writeControl timeStep; adjustTimeStep no;"
    if [[ "$mode" == "unsteady" ]]; then
        app="rhoPimpleFoam"
        timing="deltaT 1e-6; writeControl adjustableRunTime; adjustTimeStep yes; maxCo 2; maxDeltaT 1e-4;"
    fi
    cat > "$d/system/controlDict" <<EOF
FoamFile { version 2.0; format ascii; class dictionary; object controlDict; }
application $app;
startFrom latestTime;
startTime 0;
stopAt endTime;
endTime $end;
$timing
writeInterval $wi;
purgeWrite 2;
writeFormat binary;
writePrecision 12;
writeCompression off;
timeFormat general;
timePrecision 12;
runTimeModifiable true;
functions
{
    forceCoeffs
    {
        type forceCoeffs; libs (forces);
        writeControl timeStep; writeInterval 1;
        patches (main flap);
        rho rho; rhoInf $rho_inf;
        magUInf 50; lRef 1; Aref 0.1;
        CofR (0.25 0 0); liftDir $ld; dragDir $dd; pitchAxis (0 0 1);
    }
    yPlus { type yPlus; libs (fieldFunctionObjects); writeControl writeTime; }
    wallShearStress { type wallShearStress; libs (fieldFunctionObjects); patches (main flap); writeControl writeTime; }
}
EOF
    sed -i 's/meshWaveFrozen/meshWave/' "$d/system/fvSchemes"
    if [[ "$mode" == "unsteady" ]]; then
        sed -i 's/default steadyState;/default backward;/' "$d/system/fvSchemes"
        grep -q 'div(phiv,p)' "$d/system/fvSchemes" || sed -i '/default none;/a\    div(phiv,p) Gauss upwind;' "$d/system/fvSchemes"
        cat > "$d/system/fvSolution" <<'EOF'
FoamFile { version 2.0; format ascii; class dictionary; object fvSolution; }
solvers
{
    "rho.*" { solver diagonal; }
    p { solver GAMG; smoother GaussSeidel; tolerance 1e-9; relTol 0.01; maxIter 100; }
    pFinal { solver GAMG; smoother GaussSeidel; tolerance 1e-9; relTol 0; maxIter 100; }
    "(U|e|nuTilda)" { solver smoothSolver; smoother GaussSeidel; tolerance 1e-10; relTol 0.1; nSweeps 1; }
    "(U|e|nuTilda)Final" { solver smoothSolver; smoother GaussSeidel; tolerance 1e-10; relTol 0; nSweeps 1; }
}
PIMPLE { nOuterCorrectors 3; nCorrectors 2; nNonOrthogonalCorrectors 0; momentumPredictor yes; transonic no; }
relaxationFactors { equations { ".*" 1; } }
EOF
    fi
    foamDictionary "$d/system/decomposeParDict" -entry numberOfSubdomains -set "$NP" > /dev/null
}

# native_steady NAME MESHKEY|bundle AOA HALF OFFSET BC(inletOutlet|freestream)
native_steady() {
    local name="$1" meshkey="$2" aoa="$3" half="$4" off="$5" bc="$6"
    local d="$ROOT/cases/$name"
    [[ -f "$d/result.json" ]] && { say "skip $name (done)"; return 0; }
    disk_ok || return 1
    say "case $name: native steady mesh=$meshkey bc=$bc aoa=$aoa"
    status native "$name" running
    rm -rf "$d"; mkdir -p "$d/constant" "$d/logs"
    cp -a "$SRC/system" "$d/system"; cp -a "$SRC/0.orig" "$d/0.orig"
    cp -a "$SRC/constant/thermophysicalProperties" "$d/constant/"
    sed 's/SpalartAllmarasFv3/SpalartAllmaras/' "$SRC/constant/turbulenceProperties" > "$d/constant/turbulenceProperties"
    printf '{"case":"%s","phase":"native","solver":"rhoSimpleFoam (OpenFOAM v2506, standard SpalartAllmaras)","mesh":"%s","domain_half_m":"%s","bc":"%s","refinement_offset":%s,"aoa_deg":%s}\n' \
        "$name" "$meshkey" "$half" "$bc" "$off" "$aoa" > "$d/meta.json"
    local t0=$SECONDS rc=0
    (
        set -e
        cd "$d"
        if [[ "$meshkey" == "bundle" ]]; then cp -a "$SEED/case_state/polyMesh" constant/polyMesh
        else cp -a "$ROOT/meshes/$meshkey/constant/polyMesh" constant/polyMesh; fi
        cp -a 0.orig 0
        if [[ "$bc" == "freestream" ]]; then
            $CFDV setu --file 0/U --aoa "$aoa" --freestream
            sed -i -E 's/inout \{ type fixedValue; value \$internalField; \}/inout { type freestreamPressure; freestreamValue $internalField; value $internalField; }/' 0/p
            grep -q freestreamPressure 0/p
        else
            $CFDV setu --file 0/U --aoa "$aoa"
        fi
        mapFields "$ROOT/seedcase" -sourceTime 0 -mapMethod cellPointInterpolate -noFunctionObjects \
            > logs/mapFields.log 2>&1
        native_dicts "$d" "$aoa" steady 2000 2000
        decomposePar -force > logs/decomposePar.log 2>&1
        local end=0
        while (( end < 16000 )); do
            end=$((end + 2000))
            foamDictionary system/controlDict -entry endTime -set "$end" > /dev/null
            timeout "$CASE_TIMEOUT" mpirun --bind-to core --map-by core -np "$NP" rhoSimpleFoam -parallel \
                >> logs/solver.log 2>&1
            if $CFDV clwindow --case . --window 500 --output clwindow.json > /dev/null; then break; fi
        done
        reconstructPar -latestTime > logs/reconstructPar.log 2>&1
    ) || rc=$?
    $CFDV clwindow --case "$d" --window 500 --output "$d/clwindow.json" > /dev/null 2>&1
    python3 - "$d" "$rc" "$((SECONDS - t0))" <<'PY'
import json, sys
from pathlib import Path
d, rc, wall = Path(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
r = json.load(open(d / "meta.json"))
w = json.load(open(d / "clwindow.json")) if (d / "clwindow.json").is_file() else {}
r.update({k: w.get(k) for k in ("label", "CL_mean", "CL_min", "CL_max", "CD_mean", "CD_min", "CD_max", "last_time")})
r["CL"], r["CD"] = w.get("CL_last"), w.get("CD_last")
r["status"] = "ok" if w.get("label") == "converged" else ("not_converged" if w else "failed")
r["exit_code"], r["wall_seconds"] = rc, wall
json.dump(r, open(d / "result.json", "w"), indent=2)
PY
    rm -rf "$d"/processor*
    say "case $name exit=$rc $(head -c 300 "$d/clwindow.json" 2>/dev/null)"
    summarize
    return $rc
}

# native_unsteady NAME FROM_STEADY_CASE AOA DURATION_S
native_unsteady() {
    local name="$1" from="$ROOT/cases/$2" aoa="$3" dur="$4"
    local d="$ROOT/cases/$name"
    [[ -f "$d/result.json" ]] && { say "skip $name (done)"; return 0; }
    disk_ok || return 1
    local last; last=$(ls -1d "$from"/[0-9]* 2>/dev/null | xargs -n1 basename | sort -g | tail -1)
    [[ -n "$last" && "$last" != "0" ]] || { say "unsteady $name: no steady solution in $from"; return 1; }
    say "case $name: native unsteady from $2/$last, ${dur}s"
    status native "$name" running
    rm -rf "$d"; mkdir -p "$d/logs"
    cp -a "$from/system" "$from/constant" "$d/"
    cp -a "$from/$last" "$d/0"; rm -rf "$d/0/uniform"
    jq_meta=$(python3 -c "import json;m=json.load(open('$from/meta.json'));m.update(case='$name',solver='rhoPimpleFoam (OpenFOAM v2506, standard SpalartAllmaras, backward, maxCo 2)',initial_state='$2/$last',duration_s=$dur);print(json.dumps(m))")
    echo "$jq_meta" > "$d/meta.json"
    local t0=$SECONDS rc=0
    (
        set -e
        cd "$d"
        native_dicts "$d" "$aoa" unsteady "$dur" 0.05
        decomposePar -force > logs/decomposePar.log 2>&1
        timeout 43200 mpirun --bind-to core --map-by core -np "$NP" rhoPimpleFoam -parallel > logs/solver.log 2>&1
        reconstructPar -latestTime > logs/reconstructPar.log 2>&1
    ) || rc=$?
    $CFDV clwindow --case "$d" --unsteady --fraction 0.5 --output "$d/clwindow.json" > /dev/null 2>&1
    python3 - "$d" "$rc" "$((SECONDS - t0))" <<'PY'
import json, sys
from pathlib import Path
d, rc, wall = Path(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
r = json.load(open(d / "meta.json"))
w = json.load(open(d / "clwindow.json")) if (d / "clwindow.json").is_file() else {}
r.update({k: w.get(k) for k in ("label", "CL_mean", "CL_min", "CL_max", "CD_mean", "CD_min", "CD_max", "CL_std", "last_time")})
r["phase"] = "unsteady"
r["CL"], r["CD"] = w.get("CL_mean"), w.get("CD_mean")
r["status"] = "ok" if rc == 0 else "failed"
r["exit_code"], r["wall_seconds"] = rc, wall
json.dump(r, open(d / "result.json", "w"), indent=2)
PY
    rm -rf "$d"/processor*
    say "case $name exit=$rc $(head -c 300 "$d/clwindow.json" 2>/dev/null)"
    summarize
    return $rc
}


# mesh_m KEY HALF OFFSET : Mantle mesh (studies/mesh_study + mantle_family.py),
# optionally surrounded by the graded ring of cfdv blockmesh --ring and stitched.
mesh_m() {
    local key="$1" half="$2" off="$3" d="$ROOT/meshes/$1"
    [[ -f "$d/.ok" ]] && return 0
    [[ -f "$d/.failed" ]] && return 1
    disk_ok || return 1
    say "mesh(mantle) $key (half=$half offset=$off)"
    status mesh "$key" running
    rm -rf "$d"; copy_src "$d"
    (
        set -e
        cd "$d"
        HOME="$ROOT/home" PYTHONDONTWRITEBYTECODE=1 python3 "$STUDY/mantle_family.py" "$d/mantle" --offset "$off" ${MANTLE_GRADE:+--grade "$MANTLE_GRADE"} \
            --mesh-study "${MESH_STUDY:-$ROOT/mesh_study}" > logs/mantle.log 2>&1
        rm -rf constant/polyMesh; cp -a mantle/constant/polyMesh constant/polyMesh
        if [[ "$half" != "orig" ]]; then
            mkdir -p ring/system ring/constant
            cp "$SRC/system/controlDict" "$SRC/system/fvSchemes" "$SRC/system/fvSolution" ring/system/
            $CFDV blockmesh --half "$half" --ring --z 0.1 --output ring/system/blockMeshDict > logs/blockmesh_layout.json
            blockMesh -case ring > logs/ring_blockMesh.log 2>&1
            sed -i 's/^    inout {/    mantleOuter {/' constant/polyMesh/boundary
            grep -q mantleOuter constant/polyMesh/boundary
            {
                mergeMeshes . ring -overwrite
                # perfect match unless the Mantle outer edge kept refined faces (+2: slow grade); then integral
                if python3 -c "import re,sys;t=open('constant/polyMesh/boundary').read();n=lambda p:int(re.search(p+r'\s*\{[^}]*?nFaces\s+(\d+)',t).group(1));sys.exit(n('mantleOuter')!=n('ringInner'))"; then
                    stitchMesh -perfect -overwrite mantleOuter ringInner
                else
                    echo "stitch: face counts differ -> integral"; stitchMesh -integral -overwrite mantleOuter ringInner
                fi
            } > logs/stitch.log 2>&1
            cat > system/createPatchDict.ring <<'EOF2'
FoamFile { version 2.0; format ascii; class dictionary; object createPatchDict; }
pointSync false;
patches
(
    { name sym; patchInfo { type symmetry; } constructFrom patches; patches (sym front back); }
    { name inout; patchInfo { type patch; } constructFrom patches; patches (inlet outlet bottom top); }
);
EOF2
            createPatch -overwrite -dict system/createPatchDict.ring > logs/createPatch.log 2>&1
            rm -rf 0   # stitchMesh leaves 0/meshPhi with the old patch names (breaks renumberMesh/checkMesh)
        fi
        renumberMesh -overwrite > logs/renumberMesh.log 2>&1
        checkMesh -allGeometry -allTopology > logs/checkMesh.log 2>&1 || true
        $CFDV meshinfo --case . > logs/meshinfo.json
        python3 - constant/polyMesh/boundary <<'PY'
import re, sys
names = re.findall(r"\n\s*(\w+)\s*\{", open(sys.argv[1]).read())
names = [n for n in names if n != "FoamFile"]
assert sorted(names) == ["flap", "inout", "main", "sym"], names
PY
    )
    local rc=$?
    if [[ $rc -eq 0 ]]; then
        touch "$d/.ok"; say "mesh $key ok: $(head -c 200 "$d/logs/meshinfo.json")"; return 0
    fi
    touch "$d/.failed"; say "mesh $key FAILED (see $d/logs)"; return 1
}

[[ "${STUDY_LIB_ONLY:-0}" == 1 ]] && return 0

# =================================================================== plan
say "=== codex CFD-validity study start (NP=$NP cap=$CAP)"
make_seedcase

# Phase 0 - gate: production model on the exact Oct 5 state must reproduce it.
dafoam g0_bundle gate bundle "$AOA_REF" orig 0 1
gate=$(python3 - "$ROOT/cases/g0_bundle/result.json" <<'PY'
import json, sys
r = json.load(open(sys.argv[1]))
ok = r.get("CL") is not None and abs(r["dCL_vs_oct5"]) <= 1e-4 and abs(r.get("dmargin_vs_oct5", 1)) <= 2e-3
print("pass" if ok else "fail")
PY
)
say "gate g0_bundle: $gate"
if [[ "$gate" != "pass" ]]; then
    status gate g0_bundle failed; say "=== STOP: the production model did not reproduce the Oct 5 reference"; exit 2
fi

# Phase 0b - meshing pipeline reproduces the reference mesh.
mesh orig_o0 orig 0 && {
    $CFDV samemesh "$ROOT/meshes/orig_o0/constant/polyMesh" "$SEED/case_state/polyMesh" \
        > "$ROOT/logs/orig_o0_vs_bundle.json" 2>&1
    say "orig_o0 vs bundle mesh: $(cat "$ROOT/logs/orig_o0_vs_bundle.json")"
    dafoam g1_orig_remesh gate orig_o0 "$AOA_REF" orig 0 1
}

# Phase 1 - domain size (same inner lattice, same near-body mesh expected).
for L in 25 50 100 200; do
    mesh "d${L}_o0" "$L" 0 && dafoam "dom_d${L}" domain "d${L}_o0" "$AOA_REF" "$L" 0 1
done
# reference domain row for the domain table
[[ -f "$ROOT/cases/dom_orig/result.json" ]] || {
    mkdir -p "$ROOT/cases/dom_orig"
    python3 - "$ROOT/cases/g1_orig_remesh/result.json" "$ROOT/cases/dom_orig/result.json" <<'PY'
import json, sys
try:
    r = json.load(open(sys.argv[1]))
    r.update(case="dom_orig", phase="domain", domain_half_m=6.0, note="copy of g1_orig_remesh; reference box -8..12 x -6..6, nearest boundary 6 m")
    json.dump(r, open(sys.argv[2], "w"), indent=2)
except Exception:
    pass
PY
}

# Phase 2 - snappy refinement offsets -1/+1, reference domain and 100 m domain.
for off in -1 1; do
    tag=$([[ $off -lt 0 ]] && echo m1 || echo p1)
    mesh "orig_${tag}" orig "$off" && dafoam "ref_orig_${tag}" refinement "orig_${tag}" "$AOA_REF" orig "$off" 1
    mesh "d100_${tag}" 100 "$off" && dafoam "ref_d100_${tag}" refinement "d100_${tag}" "$AOA_REF" 100 "$off" 1
done

# Phase 3 - polar near stall (each run also solves AOA-1).
for a in 11 13 17 19; do
    dafoam "pol_orig_a${a}" polar orig_o0 "$a" orig 0 0
    [[ -f "$ROOT/meshes/d100_o0/.ok" ]] && dafoam "pol_d100_a${a}" polar d100_o0 "$a" 100 0 0
done

# Phase 4 - native solver: boundary-condition variant, then unsteady check.
native_steady nat_orig_io bundle "$AOA_REF" orig 0 inletOutlet
native_steady nat_orig_fs bundle "$AOA_REF" orig 0 freestream
[[ -f "$ROOT/meshes/d100_o0/.ok" ]] && native_steady nat_d100_io d100_o0 "$AOA_REF" 100 0 inletOutlet
umesh=d100_p1; [[ -f "$ROOT/meshes/d100_p1/.ok" ]] || umesh=d100_o0
if [[ -f "$ROOT/meshes/$umesh/.ok" ]]; then
    uoff=$([[ $umesh == d100_p1 ]] && echo 1 || echo 0)
    native_steady "nat_${umesh}_io" "$umesh" "$AOA_REF" 100 "$uoff" inletOutlet
    native_unsteady "uns_${umesh}" "nat_${umesh}_io" "$AOA_REF" 0.4
fi

# Phase 5 - best effort: offset +2 in the 100 m domain (very large 3-D snappy stage).
mesh d100_p2 100 2 && dafoam ref_d100_p2 refinement d100_p2 "$AOA_REF" 100 2 1

summarize
status done all finished
say "=== study finished"
