#!/usr/bin/env bash
# C02: evaluate DAFoam functions on frozen saved states with one image.
# No primal solution, no adjoint: runScript.py -task function_values only.
# Run inside the old (ROLE=old) or the new (ROLE=new) image by the host
# driver written by launch_function_equivalence.py.
set -o pipefail
# The vendor environment script returns nonzero probes: source before errexit.
source /home/dafoamuser/dafoam/loadDAFoam.sh >/dev/null 2>&1
set -eu
command -v mpirun >/dev/null
ROLE=${ROLE:?}
LIMIT_WIDTH=${LIMIT_WIDTH:?}
root=/campaign
mkdir -p "$root/results/$ROLE" "$root/logs/$ROLE"
status() { printf '{"stage":"%s","role":"%s","time":"%s"}\n' "$1" "$ROLE" "$(date -u +%FT%TZ)" > "$root/status_$ROLE.json"; }
trap 'status failed' ERR
set -E

run() {  # state aoa label ranks [VAR=VALUE ...]
    local state=$1 aoa=$2 label=$3 ranks=$4
    shift 4
    local tag="${state}__${label}__r${ranks}"
    local out="$root/results/$ROLE/$tag.json"
    [[ -f "$out" ]] && return 0
    local work="$root/work/$ROLE/$tag"
    rm -rf "$work"
    mkdir -p "$(dirname "$work")"
    cp -a "$root/templates/$state" "$work"
    status "$tag"
    (
        cd "$work"
        env BASELINE_AOA="$aoa" FUNCTION_VALUES_OUTPUT=function_values.json "$@" \
            timeout --signal=TERM --kill-after=30 1800 \
            mpirun --use-hwthread-cpus --bind-to none -np "$ranks" python3 runScript.py -task function_values \
            > "$root/logs/$ROLE/$tag.log" 2>&1 </dev/null
        cp function_values.json "$out.tmp"
        mv "$out.tmp" "$out"
    )
    rm -rf "$work"
}

cf="ENABLE_CF_MARGIN_RESPONSE=1"
for entry in "a10 10" "a10p5 10.5"; do
    set -- $entry
    state=$1
    aoa=$2
    # Historical options only: identical inputs for both images.
    run "$state" "$aoa" legacy 1
    run "$state" "$aoa" legacy 8
    if [[ "$ROLE" == new ]]; then
        run "$state" "$aoa" pilot 1 $cf CF_MARGIN_THRESHOLD=0.001 CF_MARGIN_WIDTH=0.0003
        run "$state" "$aoa" pilot 8 $cf CF_MARGIN_THRESHOLD=0.001 CF_MARGIN_WIDTH=0.0003
        run "$state" "$aoa" freestream 8 $cf CF_MARGIN_THRESHOLD=0.001 CF_MARGIN_WIDTH=0.0003 \
            CF_MARGIN_DIRECTION=parallelToFlow
        run "$state" "$aoa" window 8 $cf CF_MARGIN_THRESHOLD=0.001 CF_MARGIN_WIDTH=0.0003 \
            CF_MARGIN_CHORDWISE_MASK=smoothWindow CF_MARGIN_WINDOW_START=0.10 CF_MARGIN_WINDOW_WIDTH=0.02
        run "$state" "$aoa" windowend 8 $cf CF_MARGIN_THRESHOLD=0.001 CF_MARGIN_WIDTH=0.0003 \
            CF_MARGIN_CHORDWISE_MASK=smoothWindow CF_MARGIN_WINDOW_START=0.10 CF_MARGIN_WINDOW_WIDTH=0.02 \
            CF_MARGIN_WINDOW_END=0.97
        # Zero threshold with the legacy smoothing: must reproduce the witness.
        run "$state" "$aoa" limit 8 $cf CF_MARGIN_THRESHOLD=0 CF_MARGIN_WIDTH="$LIMIT_WIDTH" \
            CF_MARGIN_DIRECTION=parallelToFlow
    fi
done
status completed
