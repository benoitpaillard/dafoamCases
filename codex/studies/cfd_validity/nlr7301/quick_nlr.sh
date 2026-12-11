#!/usr/bin/env bash
# Inside the image: NLR7301 native incompressible steady RANS (simpleFoam, standard SA, OpenFOAM v2506),
# cold uniform start, codex incompressible dictionaries; only the convection scheme of U changes.
# Usage: quick_nlr.sh MESHKEY AOA SCHEME   SCHEME = luv (bounded Gauss linearUpwindV grad(U), codex reference)
#        | lust (bounded Gauss LUST grad(U)) | cubic (linearUpwind with cellLimited<cubic> 1.5 limitedGradU)
# Re 2.51e6 on chord 1 at U 50 m/s (nu 1.99203e-5); incompressible (experiment Mach 0.185).
# Stops when cfdv clwindow (500 it) labels the CL converged, else at END (default 20000).
STUDY_LIB_ONLY=1 source /root_study/study/run_study.sh
mesh="$1" aoa="$2" scheme="$3" end="${END:-20000}"
name="nlr_${mesh}_a${aoa}_${scheme}"; d="$ROOT/cases_nlr/$name"
[[ -f "$d/user_stop.json" ]] && { say "skip $name: stopped by user; preserve checkpoint"; exit 0; }
[[ -f "$d/result.json" ]] && { say "skip $name"; exit 0; }
rm -rf "$d"; mkdir -p "$d/constant" "$d/logs" "$d/0"
M="$SRC/flow_models/incompressible"
cp -a "$SRC/system" "$d/system"; cp "$M/system/fvSchemes" "$M/system/fvSolution" "$d/system/"
sed 's/SpalartAllmarasFv3/SpalartAllmaras/' "$SRC/constant/turbulenceProperties" > "$d/constant/turbulenceProperties"
printf 'FoamFile { version 2.0; format ascii; class dictionary; object transportProperties; }\ntransportModel Newtonian;\nnu 1.99203187251e-05;\n' > "$d/constant/transportProperties"
t0=$SECONDS; rc=0
(
    set -e
    cd "$d"
    cp -a "$ROOT/meshes/$mesh/constant/polyMesh" constant/polyMesh
    cp "$SRC/0.orig/U" "$SRC/0.orig/nut" "$SRC/0.orig/nuTilda" 0/; cp "$M/0.orig/p" 0/p
    sed -i 's/^internalField .*/internalField uniform 5.97609561753e-05;/' 0/nuTilda   # 3 nu
    $CFDV setu --file 0/U --aoa "$aoa"
    native_dicts "$d" "$aoa" steady 2000 2000
    sed -i -e 's/^application .*/application simpleFoam;/' -e 's/rho rho; rhoInf [^;]*;/rho rhoInf; rhoInf 1;/' \
        -e 's/^writeFormat .*/writeFormat ascii;/' system/controlDict
    grep -q 'div((nuEff\*dev2' system/fvSchemes || sed -i '/default none;/a\    div((nuEff*dev2(T(grad(U))))) Gauss linear;' system/fvSchemes
    case $scheme in
        luv) grep -q 'div(phi,U) bounded Gauss linearUpwindV grad(U);' system/fvSchemes ;;
        lust) sed -i 's/bounded Gauss linearUpwindV grad(U)/bounded Gauss LUST grad(U)/' system/fvSchemes
              grep -q 'bounded Gauss LUST grad(U)' system/fvSchemes ;;
        cubic) sed -i -e 's/bounded Gauss linearUpwindV grad(U)/bounded Gauss linearUpwind limitedGradU/' \
                      -e 's/gradSchemes { default Gauss linear; }/gradSchemes { default Gauss linear; limitedGradU cellLimited<cubic> 1.5 Gauss linear 1; }/' system/fvSchemes
               grep -q 'limitedGradU cellLimited<cubic>' system/fvSchemes ;;
        *) echo "bad scheme $scheme"; exit 2 ;;
    esac
    printf '{"case":"%s","solver":"simpleFoam (OpenFOAM v2506, standard SpalartAllmaras), incompressible","geometry":"NLR7301 ECARP 2.6%% gap, 20 deg flap","mesh":"%s","aoa_deg":%s,"scheme":"%s","reynolds":2.51e6,"start":"cold uniform","end_cap":%s}\n' \
        "$name" "$mesh" "$aoa" "$scheme" "$end" > meta.json
    decomposePar -force > logs/decomposePar.log 2>&1
    e=0
    while (( e < end )); do
        e=$((e + 2000)); foamDictionary system/controlDict -entry endTime -set "$e" > /dev/null
        mpirun --bind-to none -np "$NP" simpleFoam -parallel >> logs/solver.log 2>&1
        if $CFDV clwindow --case . --window 500 --output clwindow.json > /dev/null; then break; fi
    done
    reconstructPar -latestTime > logs/reconstructPar.log 2>&1
    # wall Cp: patch sampling (zeroGradient walls store no value; the sampled boundary value is the
    # evaluated one), raw x y z p per face, p kinematic with p_inf = 0
    cat > system/cpSample <<'EOD'
FoamFile { version 2.0; format ascii; class dictionary; object cpSample; }
functions
{
    cp
    {
        type surfaces; libs (sampling); surfaceFormat raw; fields (p); interpolationScheme cell;
        surfaces { main { type patch; patches (main); interpolate false; } flap { type patch; patches (flap); interpolate false; } }
    }
}
EOD
    postProcess -dict system/cpSample -latestTime -fields '(p)' > logs/cpSample.log 2>&1
    python3 - <<'PY'
import glob, json
out = {}
for name in ("main", "flap"):
    f = sorted(glob.glob(f"postProcessing/cp/*/p_{name}.raw") + glob.glob(f"postProcessing/cp/*/{name}/p.raw")
               + glob.glob(f"postProcessing/cp/*/{name}.raw"))[-1]
    rows = [list(map(float, l.split())) for l in open(f) if l.strip() and not l.startswith("#")]
    out[name] = [{"x": r[0], "y": r[1], "Cp": r[3] / (0.5 * 50.0 ** 2)} for r in rows]
    out[name + "_file"] = f
json.dump(out, open("cp.json", "w"))
PY
) || rc=$?
$CFDV clwindow --case "$d" --window 500 --output "$d/clwindow.json" > /dev/null 2>&1
python3 - "$d" "$rc" "$((SECONDS - t0))" <<'PY'
import json, sys
from pathlib import Path
d, rc, wall = Path(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
r = json.load(open(d / "meta.json")) if (d / "meta.json").is_file() else {}
w = json.load(open(d / "clwindow.json")) if (d / "clwindow.json").is_file() else {}
r.update({k: w.get(k) for k in ("label", "CL_last", "CL_mean", "CL_std", "CL_min", "CL_max", "CD_last", "CD_mean", "last_time")})
r["status"] = "converged" if w.get("label") == "converged" else ("not_converged" if w else "failed")
r["exit_code"], r["wall_seconds"] = rc, wall
json.dump(r, open(d / "result.json", "w"), indent=2)
PY
rm -rf "$d"/processor*
say "nlr $name rc=$rc $(python3 -c "import json;r=json.load(open('$d/result.json'));print(r['status'],r.get('CL_mean'),r.get('last_time'))")"
