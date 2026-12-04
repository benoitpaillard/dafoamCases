#!/usr/bin/env bash
# Inside the image: snappy d100_p2 at 8 deg, native SA, uniform start (no mapFields), 300 iterations.
STUDY_LIB_ONLY=1 source /root_study/study/run_study.sh
base="$ROOT/diag/d100_p2"; d="$ROOT/diag/d100_p2_uniform"; rm -rf "$d"; mkdir -p "$d/logs"
cp -a "$base/system" "$base/constant" "$base/0.orig" "$d/"; rm -rf "$d/constant/polyMesh/sets"
cd "$d"; cp -a 0.orig 0; $CFDV setu --file 0/U --aoa 8
foamDictionary system/controlDict -entry endTime -set 300 > /dev/null
foamDictionary system/controlDict -entry writeInterval -set 100 > /dev/null
decomposePar -force > logs/decompose.log 2>&1
mpirun -np "$NP" rhoSimpleFoam -parallel > logs/solver.log 2>&1; rc=$?
say "sdiag3 uniform rc=$rc last=$(grep '^Time = ' logs/solver.log | tail -1) $(grep -c 'Floating point' logs/solver.log) fpe"
