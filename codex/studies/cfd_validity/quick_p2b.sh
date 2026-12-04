#!/usr/bin/env bash
# Inside the image. $1 = mantle: rebuild m_d100_p2 (integral stitch fallback) and run its 8-10 deg list.
#                   $1 = sdiag: native SA on snappy d100_p2 at 8 deg, fields every 10 iterations to 400.
STUDY_LIB_ONLY=1 source /root_study/study/run_study.sh
if [[ "$1" == mantle ]]; then
    rm -rf "$ROOT/meshes/m_d100_p2"
    mesh_m m_d100_p2 100 2 || { say "mesh m_d100_p2 failed"; exit 1; }
    bash /root_study/study/quick_polar.sh /root_study/study/list_p2_mantle.txt
    exit
fi
key=d100_p2; d="$ROOT/diag/$key"; rm -rf "$d"; mkdir -p "$d/constant" "$d/logs"
cp -a "$SRC/system" "$d/system"; cp -a "$SRC/0.orig" "$d/0.orig"
cp -a "$SRC/constant/thermophysicalProperties" "$d/constant/"
sed 's/SpalartAllmarasFv3/SpalartAllmaras/' "$SRC/constant/turbulenceProperties" > "$d/constant/turbulenceProperties"
cd "$d"
cp -a "$ROOT/meshes/$key/constant/polyMesh" constant/polyMesh
cp -a 0.orig 0
$CFDV setu --file 0/U --aoa 8
mapFields "$ROOT/seedcase" -sourceTime 0 -mapMethod cellPointInterpolate -noFunctionObjects > logs/mapFields.log 2>&1
native_dicts "$d" 8 steady 400 10
foamDictionary system/controlDict -entry writeFormat -set ascii > /dev/null
foamDictionary system/controlDict -entry purgeWrite -set 0 > /dev/null
decomposePar -force > logs/decompose.log 2>&1
foamDictionary system/decomposeParDict -entry numberOfSubdomains -set "$NP" > /dev/null
mpirun -np "$NP" rhoSimpleFoam -parallel > logs/solver.log 2>&1
reconstructPar > logs/reconstruct.log 2>&1
postProcess -func writeCellCentres -time 0 > logs/cc.log 2>&1
checkMesh -allGeometry -allTopology -writeSets vtk > logs/checkMesh.log 2>&1
say "sdiag d100_p2 done"
