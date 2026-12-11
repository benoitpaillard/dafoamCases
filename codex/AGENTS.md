# Instructions for the next session

Read `HANDOFF.md`, then `docs/FINDINGS_AND_DECISIONS.md` and
`docs/MIGRATION.md` before changing or launching this case. Verify the
checksummed `handoff/manifest.json`; do not confuse archived evidence with
active working-case state.

## User operating rules

- If a tool is relevant to solve the problem and not installed or not
  functional, stop your process and explain how the user can make it
  available to you.
- When you need long simulation processes, downloads or installs, create
  running scripts, launch them and stop your process. The user will relaunch
  you when it is done.
- When designing an optimization, create running scripts, launch them and
  stop your process. The user will relaunch you when it is done.
- Every optimization run must stop itself on lift convergence: it must not
  keep running for six evaluations without improvement of the best feasible
  lift (user rule, December 9, 2026). Use `post/watch_lift_convergence.py
  --stagnation-evaluations 6`, as `studies/cfd_validity/cf_opt_job.sh` does.

## Repository and scientific boundaries

- **Working mesh (user decision, December 8, 2026): Mantle with fixed
  connectivity** for the stall-limited lift optimization tool; Mantle +2 is
  the mesh check and snappy is used for one final cross-check only. The goal
  is a functioning tool: a stall constraint with an efficient adjoint for
  multi-element high-lift optimization near maximum lift. Keep the plan
  finite (see the December 8 entry of `HANDOFF.md`): do not add qualification
  campaigns before the optimization result has been judged by its polars.
  Historical snappy results keep their original scope. See section
  16 of `docs/FINDINGS_AND_DECISIONS.md` for native CL stopping and reporting.
  Residual, continuity and adjoint status must be explicit; they do
  not veto the CL-only label. Full validation/restart eligibility is separate.
- This project is the `codex/` subdirectory of the `dafoamCases` repository.
  Preserve unrelated changes in sibling cases; stage and commit only scoped
  project files.
- Do not claim a global/absolute physical maximum from a local steady-RANS
  optimization. Keep mesh, initialization branch and validation policy with
  every lift result.
- Keep the immutable analytic fairness reference. Do not silently reset
  cumulative thickness, volume or curvature at rebases.
- Do not launch from the generated root CAD/flow fields after a failed
  validation. Restore an explicitly identified checkpoint first.
- Do not package caches, decomposition directories, Docker credentials,
  machine-specific PIDs, or multi-gigabyte image archives in Git.
- Mesher names must be accurate: the Gmsh implementation has two structured
  O-grid zones and an unstructured quad core, not a globally structured
  multi-block mesh.
