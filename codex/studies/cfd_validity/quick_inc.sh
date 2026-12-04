#!/usr/bin/env bash
# Inside the image. Incompressible check (native simpleFoam, standard SA, same Re: nu = mu/rho = 1.4605e-5).
# $1 = <meshtag>_<variant>; meshtag m1 = m_d100_p1, s2 = d100_p2, m2 = m_d100_p2_g0.20; 8 deg, seed U/nut/nuTilda
# mapped from the Oct 5 fields, p = 0 (kinematic). Variants (relaxation/algorithm):
#   a = production factors (p 0.15, U 0.4, nuTilda 0.35, SIMPLE)   c = classic SIMPLE (p 0.3, U 0.7, nuTilda 0.7)
#   b = SIMPLEC (consistent yes, U 0.7, nuTilda 0.7, p 1)
# Stops on residualControl 1e-7 (p, U, nuTilda) or END (default 20000).
STUDY_LIB_ONLY=1 source /root_study/study/run_study.sh
tag="${1%_*}" var="${1##*_}" end="${END:-20000}"
case $tag in m1) mesh=m_d100_p1;; s2) mesh=d100_p2;; m2) mesh=m_d100_p2_g0.20;; *) echo "bad tag"; exit 2;; esac
d="$ROOT/diag/inc_$1"; rm -rf "$d"; mkdir -p "$d/constant" "$d/logs" "$d/0"
cp -a "$SRC/system" "$d/system"
sed 's/SpalartAllmarasFv3/SpalartAllmaras/' "$SRC/constant/turbulenceProperties" > "$d/constant/turbulenceProperties"
cat > "$d/constant/transportProperties" <<'EOT'
FoamFile { version 2.0; format ascii; class dictionary; object transportProperties; }
transportModel Newtonian;
nu 1.4605e-05;
EOT
cd "$d"
cp -a "$ROOT/meshes/$mesh/constant/polyMesh" constant/polyMesh
for f in U nut nuTilda; do cp "$SRC/0.orig/$f" 0/; done
sed -e 's/^dimensions .*/dimensions [0 2 -2 0 0 0 0];/' -e 's/^internalField .*/internalField uniform 0;/' "$SRC/0.orig/p" > 0/p
$CFDV setu --file 0/U --aoa 8
mapFields "$ROOT/seedcase" -sourceTime 0 -mapMethod cellPointInterpolate -fields '(U nut nuTilda)' -noFunctionObjects > logs/mapFields.log 2>&1
native_dicts "$d" 8 steady "$end" "$end"
sed -i -e 's/^application .*/application simpleFoam;/' -e 's/rho rho; rhoInf/rho rhoInf; rhoInf/' system/controlDict
grep -q 'div((nuEff\*dev2' system/fvSchemes || sed -i '/default none;/a\    div((nuEff*dev2(T(grad(U))))) Gauss linear;' system/fvSchemes
case $var in
  a) relax='fields { p 0.15; } equations { U 0.4; nuTilda 0.35; }'; simple='nNonOrthogonalCorrectors 0;' ;;
  c) relax='fields { p 0.3; } equations { U 0.7; nuTilda 0.7; }'; simple='nNonOrthogonalCorrectors 0;' ;;
  b) relax='fields { p 1; } equations { U 0.7; nuTilda 0.7; }'; simple='nNonOrthogonalCorrectors 0; consistent yes;' ;;
esac
foamDictionary system/fvSolution -entry relaxationFactors -set "{ $relax }" > /dev/null
foamDictionary system/fvSolution -entry SIMPLE -set "{ $simple residualControl { p 1e-7; U 1e-7; nuTilda 1e-7; } }" > /dev/null
foamDictionary system/decomposeParDict -entry numberOfSubdomains -set "$NP" > /dev/null
decomposePar -force > logs/decompose.log 2>&1
mpirun -np "$NP" simpleFoam -parallel > logs/solver.log 2>&1; rc=$?
it=$(grep '^Time = ' logs/solver.log | tail -1 | awk '{print $3}')
wall=$(grep ExecutionTime logs/solver.log | tail -1 | awk '{print $3}')
conv=$(grep -c 'SIMPLE solution converged' logs/solver.log)
cl=$(tail -n 1 postProcessing/forceCoeffs/0/coefficient.dat 2>/dev/null | awk '{print $5}')
hdr=$(grep -m1 '^# Time' postProcessing/forceCoeffs/0/coefficient.dat 2>/dev/null)
say "inc $1 mesh=$mesh rc=$rc iterations=$it wall_s=$wall converged=$conv CL_col5=$cl header=[$hdr]"
