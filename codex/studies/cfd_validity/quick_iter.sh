#!/usr/bin/env bash
# Inside the image. Why ~4000 iterations? Native simpleFoam (standard SA, nu 1.4605e-5), true 2-D:
# the z faces (patch sym) are made 'empty' so Uz is not solved and residualControl 1e-7 (p, U, nuTilda) works.
# $1 = experiment:
#   e_c    m_d100_p1, 8 deg, SIMPLE p 0.3 / U 0.7 / nuTilda 0.7, cold start (Oct 5 seed)
#   e_b9   same, SIMPLEC (consistent) p 1 / U 0.9 / nuTilda 0.9
#   e_csw  e_c + nuTilda smoothSolver relTol 0.01, nSweeps 4
#   e_warm9 restart at 9 deg from the converged e_c fields (inlet direction changed only)
#   e_csym  e_c with the symmetry z faces kept (4000 iterations, timing comparison); e_c2 = rerun of e_c
#   np_<m1|m2|s2>_a<deg>  native polar point (true 2-D, variant c); +2 capped at 12000 (CL converged, residual plateau)
#   e_d25 / e_d100  e_c on the base Mantle meshes m_d25_o0 / m_d100_o0 (domain effect on the count)
STUDY_LIB_ONLY=1 source /root_study/study/run_study.sh
e="$1" aoa=8 mesh=m_d100_p1 var=c sweeps=1 warm= sym=empty endt=20000
case $e in
  e_c) ;; e_csym) sym=keep; endt=4000;; e_c2) ;; e_b9) var=b9;; e_csw) sweeps=4;; e_warm9) aoa=9 warm="$ROOT/diag/iter_e_c";;
  e_d25) mesh=m_d25_o0;; e_d100) mesh=m_d100_o0;;
  np_*) t=${e#np_}; t=${t%_a*}; aoa=${e##*_a}
        case $t in m1) mesh=m_d100_p1; endt=20000;; m2) mesh=m_d100_p2_g0.20; endt=12000;; s2) mesh=d100_p2; endt=12000;; *) echo bad; exit 2;; esac ;;
  *) echo bad; exit 2;;
esac
d="$ROOT/diag/iter_$e"; rm -rf "$d"; mkdir -p "$d/constant" "$d/logs" "$d/0"
cp -a "$SRC/system" "$d/system"
sed 's/SpalartAllmarasFv3/SpalartAllmaras/' "$SRC/constant/turbulenceProperties" > "$d/constant/turbulenceProperties"
printf 'FoamFile { version 2.0; format ascii; class dictionary; object transportProperties; }\ntransportModel Newtonian;\nnu 1.4605e-05;\n' > "$d/constant/transportProperties"
cd "$d"
cp -a "$ROOT/meshes/$mesh/constant/polyMesh" constant/polyMesh
[[ $sym == keep ]] || sed -i '/^ *sym$/,/}/ s/type *symmetry;/type empty;/' constant/polyMesh/boundary
[[ $sym == keep ]] || sed -i '/^ *sym$/,/}/ s/inGroups.*;//' constant/polyMesh/boundary
grep -A3 '^ *sym$' constant/polyMesh/boundary > logs/sym_patch.txt
if [[ -n "$warm" ]]; then
    last=$(ls -d "$warm"/[0-9]* | xargs -n1 basename | sort -g | tail -1)
    for f in U nut nuTilda p; do cp "$warm/$last/$f" 0/; done
    vec=$(python3 -c "import math;a=math.radians($aoa);print(f'(50*{math.cos(a):.12g} 50*{math.sin(a):.12g} 0)')" )
    vec=$(python3 -c "import math;a=math.radians($aoa);print(f'uniform ({50*math.cos(a):.12g} {50*math.sin(a):.12g} 0)')")
    foamDictionary 0/U -entry boundaryField.inout.inletValue -set "$vec" > /dev/null
    echo "warm from $warm/$last, inletValue $vec" > logs/warm.txt
else
    for f in U nut nuTilda; do cp "$SRC/0.orig/$f" 0/; done
    sed -e 's/^dimensions .*/dimensions [0 2 -2 0 0 0 0];/' -e 's/^internalField .*/internalField uniform 0;/' "$SRC/0.orig/p" > 0/p
    $CFDV setu --file 0/U --aoa "$aoa"
    mapFields "$ROOT/seedcase" -sourceTime 0 -mapMethod cellPointInterpolate -fields '(U nut nuTilda)' -noFunctionObjects > logs/mapFields.log 2>&1
fi
[[ $sym == keep ]] || python3 - 0/U 0/nut 0/nuTilda 0/p <<'PY'
import re, sys
for f in sys.argv[1:]:
    t = open(f).read()
    t2, n = re.subn(r"(\bsym\s*\{[^{}]*?type\s+)symmetry(\s*;)", r"\1empty\2", t)
    assert n == 1, (f, n)
    open(f, "w").write(t2)
PY
grep -h -A1 'sym' 0/U | head -2 >> logs/sym_patch.txt
native_dicts "$d" "$aoa" steady "$endt" "$endt"
sed -i -e 's/^application .*/application simpleFoam;/' -e 's/rho rho; rhoInf/rho rhoInf; rhoInf/' system/controlDict
foamDictionary system/controlDict -entry functions.residuals -set \
  '{ type solverInfo; libs (utilityFunctionObjects); fields (U p nuTilda); writeResidualFields yes; writeControl writeTime; }' > /dev/null
grep -q 'div((nuEff\*dev2' system/fvSchemes || sed -i '/default none;/a\    div((nuEff*dev2(T(grad(U))))) Gauss linear;' system/fvSchemes
case $var in
  c)  relax='fields { p 0.3; } equations { U 0.7; nuTilda 0.7; }'; simple='nNonOrthogonalCorrectors 0;' ;;
  b9) relax='fields { p 1; } equations { U 0.9; nuTilda 0.9; }'; simple='nNonOrthogonalCorrectors 0; consistent yes;' ;;
esac
foamDictionary system/fvSolution -entry relaxationFactors -set "{ $relax }" > /dev/null
foamDictionary system/fvSolution -entry SIMPLE -set "{ $simple residualControl { p 1e-7; U 1e-7; nuTilda 1e-7; } }" > /dev/null
if [[ $sweeps != 1 ]]; then
    sed -i "/^solvers/{n;a\\    nuTilda { solver smoothSolver; smoother GaussSeidel; relTol 0.01; tolerance 1e-12; maxIter 100; nSweeps $sweeps; }
}" system/fvSolution
fi
foamDictionary system/decomposeParDict -entry numberOfSubdomains -set "$NP" > /dev/null
decomposePar -force > logs/decompose.log 2>&1
mpirun -np "$NP" simpleFoam -parallel > logs/solver.log 2>&1; rc=$?
reconstructPar -latestTime > logs/reconstruct.log 2>&1
postProcess -func writeCellCentres -latestTime > logs/cc.log 2>&1
it=$(grep '^Time = ' logs/solver.log | tail -1 | awk '{print $3}')
wall=$(grep ExecutionTime logs/solver.log | tail -1 | awk '{print $3}')
conv=$(grep -c 'SIMPLE solution converged' logs/solver.log)
cl=$(grep -v '^#' postProcessing/forceCoeffs/0/coefficient.dat | tail -n 1 | awk '{print $5}')
say "iter $e mesh=$mesh aoa=$aoa var=$var sweeps=$sweeps rc=$rc iterations=$it wall_s=$wall converged=$conv CL=$cl"
