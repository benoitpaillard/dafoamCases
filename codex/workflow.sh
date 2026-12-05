#!/usr/bin/env bash
set -euo pipefail

case_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$case_dir"

stage="${1:-all}"
n_procs="${N_PROCS:-$(getconf _NPROCESSORS_ONLN)}"
# The DAFoam image deliberately sets OMP_NUM_THREADS=1. GNU nproc honors
# that variable and reports one, so use the online CPUs visible to the
# container when validating the MPI rank count.
available_procs="$(getconf _NPROCESSORS_ONLN)"
mpi_bind_to_cores="${MPI_BIND_TO_CORES:-0}"

if [[ ! "$n_procs" =~ ^[1-9][0-9]*$ ]] || (( n_procs > available_procs )); then
    echo "N_PROCS=$n_procs must be an integer between 1 and $available_procs." >&2
    exit 2
fi
if [[ ! "$mpi_bind_to_cores" =~ ^[01]$ ]]; then
    echo "MPI_BIND_TO_CORES must be 0 or 1; got $mpi_bind_to_cores." >&2
    exit 2
fi

# Flow model (post/flow_model.py): incompressible DASimpleFoam by default,
# FLOW_MODEL=compressible for DARhoSimpleFoam. The model's static case files
# (0.orig, constant, fvSchemes, fvSolution) are materialized from
# flow_models/<model>/ before every stage; 0/ and checkpoints are never
# changed here (runScript.py refuses solution fields of the other model).
# FLOW_MODEL_PREPARE=0 keeps deliberate local dictionary edits (study hooks);
# they are then recorded as modified_from_template in logs/flow_model.json.
export FLOW_MODEL="${FLOW_MODEL:-incompressible}"
if [[ "${FLOW_MODEL_PREPARE:-1}" == "1" ]]; then
    python3 post/flow_model.py prepare --case "$case_dir" --model "$FLOW_MODEL"
else
    python3 post/flow_model.py verify --case "$case_dir" --model "$FLOW_MODEL" --static-only
fi

clean_processors() {
    for processor_dir in "$case_dir"/processor[0-9]*; do
        [[ -d "$processor_dir" ]] || continue
        processor_name="$(basename "$processor_dir")"
        [[ "$processor_name" =~ ^processor[0-9]+$ ]] || continue
        rm -rf -- "$processor_dir"
    done
}

clean_derivative_cache() {
    for cache_file in "$case_dir"/dRdWColoring_*.bin "$case_dir"/dRdWColoring_*.bin.info; do
        [[ -f "$cache_file" ]] || continue
        rm -f -- "$cache_file"
    done
}

run_mpi() {
    # DAFoam performs its own decomposition. Reusing partitions after mesh or
    # geometry changes is unsafe and OpenFOAM v2506 rejects the duplicate case.
    clean_processors
    clean_derivative_cache
    foamDictionary system/decomposeParDict -entry numberOfSubdomains -set "$n_procs" >/dev/null
    if [[ "$mpi_bind_to_cores" == "1" ]]; then
        mpirun --bind-to core --map-by core -np "$n_procs" python runScript.py "$@"
    else
        mpirun --use-hwthread-cpus --bind-to none -np "$n_procs" python runScript.py "$@"
    fi
}

require_mesh() {
    if [[ ! -f constant/polyMesh/boundary ]] || [[ ! -f FFD/twoElementFFD.xyz ]]; then
        echo "Mesh/FFD not found. Run the mesh stage first." >&2
        exit 3
    fi
}

run_iterative_joint() {
    # Execute an immutable copy. Editing the source while a multi-hour run is
    # active previously changed bytes underneath Bash and produced a false
    # exit 127 after the final validated result had already been selected.
    workflow_snapshot="$(mktemp "$case_dir/.iterative_joint_workflow.run.XXXXXX")"
    cp "$case_dir/iterative_joint_workflow.sh" "$workflow_snapshot"
    chmod +x "$workflow_snapshot"
    set +e
    "$workflow_snapshot"
    workflow_status="$?"
    set -e
    rm -f -- "$workflow_snapshot"
    return "$workflow_status"
}

case "$stage" in
    mesh)
        ./mesh/generate_mesh.sh
        ;;
    primal)
        require_mesh
        run_mpi -task run_model
        ;;
    setup)
        require_mesh
        run_mpi -task setup_only
        ;;
    geometry)
        require_mesh
        run_mpi -task geometry_only
        ;;
    totals)
        require_mesh
        run_mpi -task compute_totals
        ;;
    check)
        require_mesh
        run_mpi -task check_totals
        ;;
    benchmark)
        require_mesh
        run_mpi -task benchmark_iteration
        ;;
    derivative-point)
        # Fixed-connectivity derivative evaluation (adaptive-topology T07);
        # inputs come from DERIVATIVE_POINT_FILE/DERIVATIVE_OUTPUT.
        require_mesh
        run_mpi -task derivative_point
        ;;
    derivative-totals)
        require_mesh
        run_mpi -task derivative_totals
        ;;
    optimize)
        require_mesh
        run_mpi -task run_driver -optimizer Uno
        ;;
    validate-best)
        ./robust_validation_workflow.sh
        ;;
    staged|staged-fresh|joint-remesh-fresh|joint-remesh-continue|staged-resume)
        # All staged entry points now use simultaneous shape/position design
        # variables and repeated remeshing. The old shape-then-position path is
        # retained only as an archived script; it is no longer launched here.
        run_iterative_joint
        ;;
    joint-validation-recover)
        ./resume_interrupted_validation.sh
        ;;
    joint-remesh-recover)
        ./resume_interrupted_validation.sh
        JOINT_START_MODE=current run_iterative_joint
        ;;
    tune-resume)
        ./benchmark_and_resume_workflow.sh
        ;;
    all)
        ./mesh/generate_mesh.sh
        run_mpi -task run_model
        run_mpi -task run_driver -optimizer Uno
        ;;
    *)
        echo "Unknown stage '$stage'. Use mesh, setup, geometry, primal, totals, check, benchmark, derivative-point, derivative-totals, optimize, validate-best, staged, staged-fresh, joint-remesh-fresh, joint-remesh-continue, joint-remesh-recover, joint-validation-recover, staged-resume, tune-resume, or all." >&2
        exit 2
        ;;
esac
