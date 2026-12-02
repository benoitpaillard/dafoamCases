#!/usr/bin/env bash

source /home/dafoamuser/dafoam/loadDAFoam.sh
set -euo pipefail

case_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
validation_dir="${1:?Usage: continue_primal_validation.sh VALIDATION_DIR MPI_RANKS END_TIME WRITE_INTERVAL}"
n_procs="${2:?Usage: continue_primal_validation.sh VALIDATION_DIR MPI_RANKS END_TIME WRITE_INTERVAL}"
end_time="${3:?Usage: continue_primal_validation.sh VALIDATION_DIR MPI_RANKS END_TIME WRITE_INTERVAL}"
write_interval="${4:?Usage: continue_primal_validation.sh VALIDATION_DIR MPI_RANKS END_TIME WRITE_INTERVAL}"
cfd_case="$validation_dir/case"

if [[ "$validation_dir" != "$case_root"/structured_mesh/primal_validations/* ]]; then
    echo "Refusing input outside structured_mesh/primal_validations: $validation_dir" >&2
    exit 2
fi
for value in "$n_procs" "$end_time" "$write_interval"; do
    if [[ ! "$value" =~ ^[1-9][0-9]*$ ]]; then
        echo "MPI ranks, end time, and write interval must be positive integers." >&2
        exit 2
    fi
done
if ! grep -q "did not satisfy the prescribed tolerance" "$validation_dir/primal.log"; then
    echo "Refusing continuation: the previous run was not a clean residual-limit exit." >&2
    exit 2
fi

latest_time="$(python - "$cfd_case" "$n_procs" <<'PY'
import sys
from pathlib import Path

case = Path(sys.argv[1])
n_procs = int(sys.argv[2])


def is_float(value):
    try:
        float(value)
        return True
    except ValueError:
        return False


time_sets = []
for rank in range(n_procs):
    processor = case / f"processor{rank}"
    if not processor.is_dir():
        raise SystemExit(f"missing decomposed directory {processor}")
    times = {
        float(item.name)
        for item in processor.iterdir()
        if item.is_dir() and item.name not in {"constant"} and is_float(item.name)
    }
    time_sets.append(times)

common = set.intersection(*time_sets)
positive = [time for time in common if time > 0.0]
if not positive:
    raise SystemExit("no common positive-time checkpoint exists on all MPI ranks")
latest = max(positive)
print(int(latest) if latest.is_integer() else latest)
PY
)"

if (( end_time <= latest_time )); then
    echo "Requested end time $end_time must be greater than checkpoint $latest_time." >&2
    exit 2
fi

cd "$cfd_case"
foamDictionary system/controlDict -entry startFrom -set latestTime >/dev/null
foamDictionary system/controlDict -entry endTime -set "$end_time" >/dev/null
foamDictionary system/controlDict -entry writeInterval -set "$write_interval" >/dev/null
foamDictionary system/controlDict -entry purgeWrite -set 5 >/dev/null

export OMP_NUM_THREADS=1
export OPENBLAS_NUM_THREADS=1
export MKL_NUM_THREADS=1
export NUMEXPR_NUM_THREADS=1
export ENABLE_STALL_SLOPE_CONSTRAINT=0
export PRIMAL_MODE=strict

resume_log="$validation_dir/primal_resume_from_${latest_time}.log"
echo "Continuing structured primal from time $latest_time to at most $end_time."
mpirun --use-hwthread-cpus --bind-to none -np "$n_procs" \
    python runScript.py -task run_primary \
    2>&1 | tee "$resume_log" | tee -a "$validation_dir/pipeline.log"

python "$case_root/mesh/structured/compare_primal.py" \
    --primary "$cfd_case/logs/primary_state.json" \
    --root "$case_root" \
    --mesh-summary "$cfd_case/mesh_summary.json" \
    --output "$validation_dir/comparison.json" \
    > "$validation_dir/comparison.log" 2>&1

echo "Structured primary continuation completed: $validation_dir"
