#!/usr/bin/env bash
# Inside the image: snappy d100_p2 at 8 deg, native SA, 300 iterations, numerics variants (diagnostic only).
STUDY_LIB_ONLY=1 source /root_study/study/run_study.sh
base="$ROOT/diag/d100_p2"
for v in lowrelax upwind transonic; do
    d="$ROOT/diag/d100_p2_$v"; rm -rf "$d"; mkdir -p "$d/logs"
    cp -a "$base/system" "$base/constant" "$d/"; rm -rf "$d/constant/polyMesh/sets"
    for p in "$base"/processor*; do mkdir -p "$d/$(basename $p)"; cp -a "$p/constant" "$p/0" "$d/$(basename $p)/"; done
    cd "$d"
    foamDictionary system/controlDict -entry endTime -set 300 > /dev/null
    foamDictionary system/controlDict -entry writeInterval -set 300 > /dev/null
    case $v in
      lowrelax) foamDictionary system/fvSolution -entry relaxationFactors.fields -set '{ "(p|p_rgh|rho)" 0.05; }' > /dev/null
                foamDictionary system/fvSolution -entry relaxationFactors.equations -set '{ U 0.15; "(T|e|h)" 0.1; "(nuTilda|k|epsilon|omega)" 0.15; }' > /dev/null ;;
      upwind)   foamDictionary system/fvSchemes -entry divSchemes.'div(phi,U)' -set 'bounded Gauss upwind' > /dev/null ;;
      transonic) foamDictionary system/fvSolution -entry SIMPLE.transonic -set yes > /dev/null ;;
    esac
    mpirun -np "$NP" rhoSimpleFoam -parallel > logs/solver.log 2>&1; rc=$?
    say "sdiag4 $v rc=$rc last=$(grep '^Time = ' logs/solver.log | tail -1) $(grep -c 'Floating point' logs/solver.log) fpe"
done
