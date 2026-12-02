#!/usr/bin/env bash
# OpenFOAM's environment script probes variables before defining them, so it
# must be sourced before nounset is enabled.
source /home/dafoamuser/dafoam/loadDAFoam.sh
set -euo pipefail

patch_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
dafoam_repo="$DAFOAM_ROOT_PATH/repos/dafoam"
function_dir="$dafoam_repo/src/adjoint/DAFunction"
make_files="$dafoam_repo/src/adjoint/Make/files"
build_jobs="${DAFOAM_BUILD_JOBS:-16}"

if [[ ! "$build_jobs" =~ ^[1-9][0-9]*$ ]]; then
    echo "DAFOAM_BUILD_JOBS must be a positive integer, got: $build_jobs" >&2
    exit 2
fi

install -m 0644 "$patch_dir/DAFunctionWallShearStressSoftplus.H" "$function_dir/"
install -m 0644 "$patch_dir/DAFunctionWallShearStressSoftplus.C" "$function_dir/"

if ! grep -q '^DAFunction/DAFunctionWallShearStressSoftplus.C$' "$make_files"; then
    sed -i \
        '/^DAFunction\/DAFunctionForce.C$/a DAFunction/DAFunctionWallShearStressSoftplus.C' \
        "$make_files"
fi

cd "$dafoam_repo"
# DAFoam v5.1's Allmake invokes `wmake -j`, which expands to every visible
# logical CPU (64 on this host).  Constrain only this image build: a full
# original+ADR rebuild can otherwise exhaust memory or be killed abruptly.
sed -i \
    's/cd src\/adjoint && wmake -j && cd -/cd src\/adjoint \&\& wmake -j"${DAFOAM_BUILD_JOBS:-16}" \&\& cd -/' \
    Allmake
export DAFOAM_BUILD_JOBS="$build_jobs"
echo "Compiling DAFoam original and ADR modes with $build_jobs parallel jobs."
./Allmake

grep -q '^DAFunction/DAFunctionWallShearStressSoftplus.C$' "$make_files"
test -f "$function_dir/DAFunctionWallShearStressSoftplus.H"
echo "DAFoam wallShearStressSoftplus function build completed."
