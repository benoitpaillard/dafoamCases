#!/usr/bin/env bash
# Locate the Mantle +1 divergence: serial native rhoSimpleFoam on m_orig_p1 (and on m_orig_o0 for
# comparison), fields written every 50 iterations up to 800, cell centres. Inside the image.
STUDY_LIB_ONLY=1 source /root_study/study/run_study.sh
for key in m_orig_p1 m_orig_o0; do
    d="$ROOT/diag/$key"; rm -rf "$d"; mkdir -p "$d/constant" "$d/logs"
    cp -a "$SRC/system" "$d/system"; cp -a "$SRC/0.orig" "$d/0.orig"
    cp -a "$SRC/constant/thermophysicalProperties" "$d/constant/"
    sed 's/SpalartAllmarasFv3/SpalartAllmaras/' "$SRC/constant/turbulenceProperties" > "$d/constant/turbulenceProperties"
    (
        cd "$d"
        cp -a "$ROOT/meshes/$key/constant/polyMesh" constant/polyMesh
        cp -a 0.orig 0
        $CFDV setu --file 0/U --aoa "$AOA_REF"
        mapFields "$ROOT/seedcase" -sourceTime 0 -mapMethod cellPointInterpolate -noFunctionObjects > logs/mapFields.log 2>&1
        native_dicts "$d" "$AOA_REF" steady 800 50
        foamDictionary system/controlDict -entry writeFormat -set ascii > /dev/null
        foamDictionary system/controlDict -entry purgeWrite -set 0 > /dev/null
        rhoSimpleFoam > logs/solver.log 2>&1
        postProcess -func writeCellCentres -time 0 > logs/cc.log 2>&1
        postProcess -func writeCellVolumes -time 0 > logs/cv.log 2>&1
    )
    say "diag $key done"
done
