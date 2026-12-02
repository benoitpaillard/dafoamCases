# Legacy scripts

These scripts launch, monitor or build for the **closed** Gmsh, structured-mesh,
body-fitted, hybrid and decoupled experiments, and for the one-off image builds
that supported them. They are retained history for sections 6 and 10-11 of
`docs/FINDINGS_AND_DECISIONS.md`. They are **not** part of the snappy plan
(snappy is the reference; see sections 14-19) and must not be resumed unless the
user explicitly reverses that decision.

Each script resolves the case root as its parent directory, so run it from the
case root, e.g. `./legacy/launch_hybrid_optimization.sh`. They are syntax-checked
(`bash -n`) by `migration/check_project.sh` but are otherwise unmaintained.

Two candidates stayed in the case root because active scripts call them:

- `cross_mesh_audit.sh` - called by `iterative_joint_workflow.sh`.
- `benchmark_and_resume_workflow.sh` - called by `workflow.sh` (`tune-resume`).
