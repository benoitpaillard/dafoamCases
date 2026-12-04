#!/usr/bin/env bash
# Inside the image: snappy d100_p2 at 8 deg, native SA, 300 iterations, numerics variants round 2 (diagnostic only).
STUDY_LIB_ONLY=1 source /root_study/study/run_study.sh
base="$ROOT/diag/d100_p2"
for v in transonic2 lowrewall pbound; do
    d="$ROOT/diag/d100_p2_$v"; rm -rf "$d"; mkdir -p "$d/logs"
    cp -a "$base/system" "$base/constant" "$d/"; rm -rf "$d/constant/polyMesh/sets"
    for p in "$base"/processor*; do mkdir -p "$d/$(basename $p)"; cp -a "$p/constant" "$p/0" "$d/$(basename $p)/"; done
    cd "$d"
    foamDictionary system/controlDict -entry endTime -set 300 > /dev/null
    foamDictionary system/controlDict -entry writeInterval -set 300 > /dev/null
    case $v in
      transonic2) foamDictionary system/fvSolution -entry SIMPLE.transonic -set yes > /dev/null
                  foamDictionary system/fvSchemes -entry divSchemes.'div(phid,p)' -set 'Gauss upwind' > /dev/null ;;
      lowrewall)  for pd in processor*; do for f in $pd/0/nut $pd/0/nut.gz; do [[ -f $f ]] || continue
                      [[ $f == *.gz ]] && gunzip -f $f && f=${f%.gz}
                      sed -i 's/nutUSpaldingWallFunction/nutLowReWallFunction/' $f; done; done ;;
      pbound)     foamDictionary system/fvSolution -entry SIMPLE.pMinFactor -set 0.5 > /dev/null
                  foamDictionary system/fvSolution -entry SIMPLE.pMaxFactor -set 1.5 > /dev/null ;;
    esac
    mpirun -np "$NP" rhoSimpleFoam -parallel > logs/solver.log 2>&1; rc=$?
    say "sdiag5 $v rc=$rc last=$(grep '^Time = ' logs/solver.log | tail -1) $(grep -c 'Floating point' logs/solver.log) fpe"
done
