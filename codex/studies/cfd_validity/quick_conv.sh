#!/usr/bin/env bash
# Inside the image. Mantle +1 slow-convergence study (d100, 8 deg, production DAFoam model, cap 20000).
# $1 = variant: v0 (current) | v1 (nuTilda relax 0.7) | v2 (nuTilda solver relTol 0.01, nSweeps 2) | v3 (v1+v2)
#      | hot (native SA, nuTilda residual field written every 500 iterations to 3000)
STUDY_LIB_ONLY=1 source /root_study/study/run_study.sh
H1='sed -i "s/\"(nuTilda|k|epsilon|omega)\" 0.35;/\"(nuTilda|k|epsilon|omega)\" 0.7;/" system/fvSolution; grep -q "omega)\" 0.7;" system/fvSolution'
H2='sed -i "/^solvers/{n;a\\    nuTilda { solver smoothSolver; smoother GaussSeidel; relTol 0.01; tolerance 1e-12; maxIter 100; nSweeps 2; }
}" system/fvSolution; grep -q "relTol 0.01; tolerance 1e-12; maxIter 100; nSweeps 2" system/fvSolution'
case "$1" in
  v0) DAFOAM_HOOK= ;;
  v1) DAFOAM_HOOK="$H1" ;;
  v2) DAFOAM_HOOK="$H2" ;;
  v3) DAFOAM_HOOK="$H1; $H2" ;;
  hot)
    d="$ROOT/diag/conv_hot"; rm -rf "$d"; mkdir -p "$d/constant" "$d/logs"
    cp -a "$SRC/system" "$d/system"; cp -a "$SRC/0.orig" "$d/0.orig"
    cp -a "$SRC/constant/thermophysicalProperties" "$d/constant/"
    sed 's/SpalartAllmarasFv3/SpalartAllmaras/' "$SRC/constant/turbulenceProperties" > "$d/constant/turbulenceProperties"
    cd "$d"; cp -a "$ROOT/meshes/m_d100_p1/constant/polyMesh" constant/polyMesh; cp -a 0.orig 0
    $CFDV setu --file 0/U --aoa 8
    mapFields "$ROOT/seedcase" -sourceTime 0 -mapMethod cellPointInterpolate -noFunctionObjects > logs/mapFields.log 2>&1
    native_dicts "$d" 8 steady 3000 500
    foamDictionary system/controlDict -entry purgeWrite -set 0 > /dev/null
    foamDictionary system/controlDict -entry writeFormat -set ascii > /dev/null
    foamDictionary system/controlDict -entry functions.residuals -set \
      '{ type solverInfo; libs (utilityFunctionObjects); fields (U p nuTilda h); writeResidualFields yes; writeControl writeTime; }' > /dev/null
    foamDictionary system/decomposeParDict -entry numberOfSubdomains -set "$NP" > /dev/null
    decomposePar -force > logs/decompose.log 2>&1
    mpirun -np "$NP" rhoSimpleFoam -parallel > logs/solver.log 2>&1
    reconstructPar > logs/reconstruct.log 2>&1
    postProcess -func writeCellCentres -time 0 > logs/cc.log 2>&1
    postProcess -func writeCellVolumes -time 0 > logs/cv.log 2>&1
    say "conv hot done"; exit 0 ;;
esac
export DAFOAM_HOOK
dafoam "conv_m_d100_p1_a8_$1" conv_study m_d100_p1 8 100 1 0 </dev/null
