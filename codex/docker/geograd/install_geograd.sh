#!/usr/bin/env bash
source /home/dafoamuser/dafoam/loadDAFoam.sh
set -euo pipefail

geograd_commit="${GEOGRAD_COMMIT:-aad2cf59b469efc7079eb973b1ee1c86febba511}"
repo_dir="$DAFOAM_ROOT_PATH/repos/geograd"

if [[ -e "$repo_dir" ]]; then
    echo "Refusing to overwrite existing path: $repo_dir" >&2
    exit 2
fi

git clone https://github.com/mdolab/geograd.git "$repo_dir"
cd "$repo_dir"
git checkout --detach "$geograd_commit"
cp config/defaults/config.LINUX_GFORTRAN.mk config/config.mk

make
python -m pip install .

python - <<'PY'
from importlib.metadata import version
from geograd import geograd_parallel, geograd_parallel_complex
from pygeo.constraints import areaConstraint

assert geograd_parallel is not None
assert geograd_parallel_complex is not None
assert areaConstraint.geograd_parallel is not None
print("GeoGrad version:", version("geograd"))
print("pyGeo triangulated-surface backend: available")
PY

if ldd geograd/*.so | grep -q "not found"; then
    echo "GeoGrad has unresolved shared-library dependencies:" >&2
    ldd geograd/*.so >&2
    exit 3
fi

mpirun --bind-to none -np 2 python -c \
    'from geograd import geograd_parallel; from mpi4py import MPI; print("GeoGrad MPI import rank", MPI.COMM_WORLD.rank)'

echo "GeoGrad build and smoke tests completed successfully."
