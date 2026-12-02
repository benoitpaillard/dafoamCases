#!/bin/bash
# Usage: mesh_case.sh NAME R SCALE   -> builds a native simpleFoam case from the iter6 starting geometry
. /usr/lib/openfoam/openfoam2506/etc/bashrc; set -e
SRC=$HOME/dafoamCases/multiProfile_successiveTargets/ratios032026
IT=$SRC/ratio1_BEST/iter6
NAME=$1; R=$2; SCALE=$3
D=/tmp/claude-cfdcheck/$NAME
rm -rf "$D"; mkdir -p "$D/constant" "$D/system"; cd "$D"
cp $IT/mep.stl $IT/profile0.stl $IT/profile1.stl $IT/LEconsProfile1 $IT/TEconsProfile0 $IT/TEconsProfile1 .
cp $IT/constant/transportProperties $IT/constant/turbulenceProperties constant/
cp $IT/system/fvSchemes $IT/system/fvSolution $IT/system/meshDict.org $IT/system/decomposeParDict system/
cp -r $SRC/../0.orig 0.orig
python3 - "$SCALE" <<PY
import re,sys
s=float(sys.argv[1]); t=open("system/meshDict.org").read()
t=re.sub(r"(cellSize\s+)([0-9.]+)(\s*;)", lambda m: m.group(1)+repr(float(m.group(2))*s)+m.group(3), t)
t=re.sub(r"((?:refFine|refNormal)\s+)([0-9.]+)(\s*;)", lambda m: m.group(1)+repr(float(m.group(2))*s)+m.group(3), t)
open("system/meshDict.org","w").write(t)
PY
sed "s/box.stl 10 10 10 10 0 0/box.stl $R $R $R $R 0 0/" $SRC/prePro.py > prePro.py
grep -q "box.stl $R $R $R $R 0 0" prePro.py
cat > system/controlDict <<CD
FoamFile { version 2.0; format ascii; class dictionary; object controlDict; }
application simpleFoam; startFrom latestTime; startTime 0; stopAt endTime; endTime 1; deltaT 1;
writeControl timeStep; writeInterval 1; purgeWrite 1; writeFormat ascii; writePrecision 10; writeCompression on;
timeFormat general; timePrecision 8; runTimeModifiable false;
CD
python3 prePro.py > log.prePro 2>&1
grep -a "cells:" log.prePro | tail -1
grep -a "Overall domain bounding box\|Mesh OK\|Failed" log.prePro | tail -3
