#!/usr/bin/env bash
# Inside the image: snappy d100_p2 at 8 deg, native SA, 200 iterations, diagnostic numerics variants only.
STUDY_LIB_ONLY=1 source /root_study/study/run_study.sh
base="$ROOT/diag/d100_p2"
for v in nonorth1 celllim both; do
    d="$ROOT/diag/d100_p2_$v"; rm -rf "$d"; mkdir -p "$d/logs"
    cp -a "$base/system" "$base/constant" "$d/"; rm -rf "$d/constant/polyMesh/sets"
    for p in "$base"/processor*; do mkdir -p "$d/$(basename $p)"; cp -a "$p/constant" "$p/0" "$d/$(basename $p)/"; done
    cd "$d"
    foamDictionary system/controlDict -entry endTime -set 200 > /dev/null
    foamDictionary system/controlDict -entry writeInterval -set 200 > /dev/null
    case $v in
      nonorth1) foamDictionary system/fvSolution -entry SIMPLE.nNonOrthogonalCorrectors -set 1 > /dev/null ;;
      celllim)  foamDictionary system/fvSchemes -entry gradSchemes.default -set "cellLimited Gauss linear 1" > /dev/null ;;
      both)     foamDictionary system/fvSolution -entry SIMPLE.nNonOrthogonalCorrectors -set 1 > /dev/null
                foamDictionary system/fvSchemes -entry gradSchemes.default -set "cellLimited Gauss linear 1" > /dev/null ;;
    esac
    mpirun -np "$NP" rhoSimpleFoam -parallel > logs/solver.log 2>&1; rc=$?
    say "sdiag2 $v rc=$rc last=$(grep '^Time = ' logs/solver.log | tail -1) $(grep -c 'Floating point' logs/solver.log) fpe"
done
