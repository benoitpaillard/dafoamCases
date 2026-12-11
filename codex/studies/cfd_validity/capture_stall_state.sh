#!/usr/bin/env bash
# One cold incompressible primal; then stress extraction on a separate copy.
# Run inside the pinned image by launch_stall_capture.py. No adjoint/optimization.
# The vendor environment script contains probes returning nonzero; source it
# before enabling errexit/nounset, then explicitly verify required tools.
set -o pipefail
source /home/dafoamuser/dafoam/loadDAFoam.sh >/dev/null 2>&1
set -eu
command -v simpleFoam >/dev/null
command -v mpirun >/dev/null
cd /campaign/case
mkdir -p logs
status() { printf '{"stage":"%s","time":"%s"}\n' "$1" "$(date -u +%FT%TZ)" > /campaign/status.json; }
trap 'status failed' ERR
if [[ ! -f /campaign/primal.ok ]]; then
    # A failed primal is retained. A fresh launch uses a new directory/initialization.
    [[ ! -f /campaign/primal.started ]] || { echo 'Partial primal: use a new attempt'; exit 2; }
    status prepare
    python3 post/flow_model.py verify --model incompressible > logs/flow_verify.log
    foamDictionary system/controlDict -entry endTime -set 24000 > /dev/null
    foamDictionary system/controlDict -entry writeInterval -set 24000 > /dev/null
    foamDictionary system/decomposeParDict -entry numberOfSubdomains -set 8 > /dev/null
    python3 /campaign/capture_stall_support.py inputs
    touch /campaign/primal.started
    status primal
    timeout --signal=TERM --kill-after=60 14400 \
        mpirun --use-hwthread-cpus --bind-to none -np 8 python3 runScript.py -task run_primary \
        > logs/run_primary.log 2>&1 </dev/null
    python3 /campaign/capture_stall_support.py qualify
    touch /campaign/primal.ok
fi
if [[ ! -f /campaign/reconstruct.ok ]]; then
    status reconstruct
    reconstructPar -latestTime > logs/reconstruct.log 2>&1
    python3 /campaign/capture_stall_support.py copy
    touch /campaign/reconstruct.ok
fi
if [[ ! -f /campaign/stress.ok ]]; then
    status wall_stress
    cd /campaign/native
    # Native SA provides the stored-state stress; its equivalence is tested,
    # never assumed. These dictionary edits touch only the postprocessing copy.
    sed -i 's/SpalartAllmarasFv3/SpalartAllmaras/g' constant/turbulenceProperties
    sed -i 's/meshWaveFrozen/meshWave/g' system/fvSchemes
    simpleFoam -postProcess -func wallShearStress -time "$(cat /campaign/solution_time.txt)" > logs/wallShearStress.log 2>&1
    touch /campaign/stress.ok
fi
status compare
cd /campaign
python3 capture_stall_support.py compare
status completed
