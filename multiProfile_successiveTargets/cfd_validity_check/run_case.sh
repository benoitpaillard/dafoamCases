#!/bin/bash
# Usage: run_case.sh NAME NITER NP   -> native simpleFoam at AoA 0.1 deg, same schemes/BCs as the DAFoam primal
. /usr/lib/openfoam/openfoam2506/etc/bashrc; set -e
NAME=$1; NITER=$2; NP=$3
cd /tmp/claude-cfdcheck/$NAME
rm -rf 0 processor* postProcessing [1-9]*
cp -r 0.orig 0
read CA SA <<<$(python3 -c "import math;a=math.radians(0.0999999);print(math.cos(a),math.sin(a))")
UX=$(python3 -c "print(5*$CA)"); UY=$(python3 -c "print(5*$SA)")
sed -i "s/internalField uniform (5 0 0);/internalField uniform ($UX $UY 0);/" 0/U
grep -q "uniform ($UX $UY 0)" 0/U
sed -i "s/meshWaveFrozen/meshWave/" system/fvSchemes
sed -i "/residualControl/,/}/ s/1e-[0-9]*/1e-15/" system/fvSolution
sed -i "s/numberOfSubdomains .*/numberOfSubdomains $NP;/" system/decomposeParDict
cat > system/controlDict <<CD
FoamFile { version 2.0; format ascii; class dictionary; object controlDict; }
application simpleFoam; startFrom startTime; startTime 0; stopAt endTime; endTime $NITER; deltaT 1;
writeControl timeStep; writeInterval $NITER; purgeWrite 1; writeFormat ascii; writePrecision 10; writeCompression on;
timeFormat general; timePrecision 8; runTimeModifiable false;
functions
{
    coeffs { type forceCoeffs; libs (forces); patches ("profile.*"); rho rhoInf; rhoInf 1; CofR (0 0 0);
             liftDir (-$SA $CA 0); dragDir ($CA $SA 0); pitchAxis (0 0 1); magUInf 5; lRef 2; Aref 0.2;
             writeControl timeStep; writeInterval 1; }
    forces0 { type forces; libs (forces); patches (profile0); rho rhoInf; rhoInf 1; CofR (0 0 0); writeControl timeStep; writeInterval 20; }
    forces1 { type forces; libs (forces); patches (profile1); rho rhoInf; rhoInf 1; CofR (0 0 0); writeControl timeStep; writeInterval 20; }
    yPlus { type yPlus; libs (fieldFunctionObjects); writeControl writeTime; }
    wallShearStress { type wallShearStress; libs (fieldFunctionObjects); writeControl writeTime; }
}
CD
decomposePar > log.decomposePar 2>&1
mpirun -np $NP simpleFoam -parallel > log.simpleFoam 2>&1
reconstructPar -latestTime > log.reconstructPar 2>&1
echo "$NAME done"
