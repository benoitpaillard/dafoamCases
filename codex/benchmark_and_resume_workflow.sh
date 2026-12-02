#!/usr/bin/env bash
set -euo pipefail

case_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$case_dir"

if [[ ! -f logs/staged_run_dir ]]; then
    echo "No staged run is available to tune and resume." >&2
    exit 3
fi
run_dir="$(<logs/staged_run_dir)"
benchmark_id="mpi_$(date -u +%Y%m%dT%H%M%SZ)"
benchmark_dir="$run_dir/$benchmark_id"
mkdir -p "$benchmark_dir"
printf '%s\n' "$benchmark_dir" > logs/mpi_benchmark_dir

aoa="$(python -c 'import json; print(json.load(open("cad/geometry.json"))["operating_aoa_deg"])')"
candidates="${MPI_BENCHMARK_CANDIDATES:-4 8 16 24 32 48 64}"

[[ ! -f OptView.hst ]] || cp OptView.hst "$benchmark_dir/interrupted_OptView.hst"
[[ ! -f opt_Uno.txt ]] || cp opt_Uno.txt "$benchmark_dir/interrupted_opt_Uno.txt"

for ranks in $candidates; do
    if [[ ! "$ranks" =~ ^[1-9][0-9]*$ ]] || (( ranks > 64 )); then
        echo "Ignoring invalid MPI benchmark candidate: $ranks" >&2
        continue
    fi
    printf 'benchmarking %s MPI ranks\n' "$ranks" > logs/staged_status.txt
    echo "MPI AUTOTUNE: benchmarking $ranks ranks"
    if N_PROCS="$ranks" \
        OPT_STAGE=shape \
        BASELINE_AOA="$aoa" \
        BENCHMARK_OUTPUT="$benchmark_dir/ranks_${ranks}.json" \
        ./workflow.sh benchmark > "$benchmark_dir/ranks_${ranks}.log" 2>&1; then
        python -c 'import json,sys; r=json.load(open(sys.argv[1])); print("MPI AUTOTUNE RESULT:", r)' \
            "$benchmark_dir/ranks_${ranks}.json"
    else
        echo "MPI AUTOTUNE: $ranks ranks failed; see $benchmark_dir/ranks_${ranks}.log" >&2
    fi
done

python post/select_mpi_ranks.py "$benchmark_dir" | tee "$benchmark_dir/selection.log"
optimal_ranks="$(<"$benchmark_dir/optimal_mpi_ranks")"
cp "$benchmark_dir/optimal_mpi_ranks" logs/optimal_mpi_ranks
printf 'autotune selected %s MPI ranks; resuming shape optimization\n' "$optimal_ranks" \
    > logs/staged_status.txt

echo "MPI AUTOTUNE: resuming staged workflow with $optimal_ranks ranks"
N_PROCS="$optimal_ranks" STAGED_RESUME_STAGE=shape ./staged_workflow.sh
