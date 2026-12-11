#!/usr/bin/env bash
# Rebuild DAFoam (original and ADR) with the updated wall-shear function inside
# an explicitly resource-limited container started from the pinned parent
# image. Run by studies/cfd_validity/launch_cf_margin_build.py; the host-side
# finalizer commits the stopped container to a new tag only if this succeeds.
set -o pipefail
BUILD=/build
status() { printf '{"stage":"%s","time":"%s"}\n' "$1" "$(date -u +%FT%TZ)" > "$BUILD/status.json"; }
trap 'status failed' ERR
set -eE
status prepare
jobs="${DAFOAM_BUILD_JOBS:?DAFOAM_BUILD_JOBS must be set explicitly}"
[[ "$jobs" =~ ^[1-9][0-9]*$ && "$jobs" -le 8 ]] || { echo "refusing DAFOAM_BUILD_JOBS=$jobs" >&2; exit 2; }
(cd "$BUILD/src" && sha256sum -c "$BUILD/source.sha256")
# The vendor environment script contains probes that return nonzero and reads
# unset variables: source it without errexit/ERR trap/nounset, then verify.
trap - ERR
set +eE
source /home/dafoamuser/dafoam/loadDAFoam.sh >/dev/null 2>&1
set -eE
trap 'status failed' ERR
[[ -n "${DAFOAM_ROOT_PATH:-}" ]] && command -v wmake >/dev/null
set -u
repo="$DAFOAM_ROOT_PATH/repos/dafoam"
function_dir="$repo/src/adjoint/DAFunction"
# The parent must already carry the previous version of this function.
sha256sum "$function_dir"/DAFunctionWallShearStressSoftplus.{C,H} > "$BUILD/parent_function.sha256"
touch "$BUILD/build.marker"
sleep 1
status compile
set +u
bash "$BUILD/src/install_wall_shear_constraint.sh"
set -u
status verify
cmp "$BUILD/src/DAFunctionWallShearStressSoftplus.C" "$function_dir/DAFunctionWallShearStressSoftplus.C"
cmp "$BUILD/src/DAFunctionWallShearStressSoftplus.H" "$function_dir/DAFunctionWallShearStressSoftplus.H"
# Every rebuilt shared library that contains the new option names, in the
# original and in the AD (ADR) build trees.
find "$DAFOAM_ROOT_PATH" -type f -name '*.so' -newer "$BUILD/build.marker" 2>/dev/null \
    | sort > "$BUILD/rebuilt_libraries.txt"
: > "$BUILD/libraries_with_cfmargin.txt"
while read -r lib; do
    if grep -q 'cfMargin' "$lib" && grep -q 'geometricTangent' "$lib"; then
        printf '%s  %s\n' "$(sha256sum "$lib" | cut -d' ' -f1)" "$lib" >> "$BUILD/libraries_with_cfmargin.txt"
    fi
done < "$BUILD/rebuilt_libraries.txt"
original=$(grep -vc 'ADR' "$BUILD/libraries_with_cfmargin.txt" || true)
adr=$(grep -c 'ADR' "$BUILD/libraries_with_cfmargin.txt" || true)
echo "libraries with the new mode: original=$original ADR=$adr"
[[ "$original" -ge 1 && "$adr" -ge 1 ]] || { echo 'new mode missing from an original or ADR library' >&2; exit 3; }
# Both solver flavours must import in a fresh interpreter.
python3 - <<'EOF'
import importlib
from dafoam import PYDAFOAM  # noqa: F401
for name in ("dafoam.libs.pyDASolvers", "dafoam.libs.ADR.pyDASolvers"):
    importlib.import_module(name)
    print("imported", name)
EOF
status completed
echo "build completed"
