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

## Repository and scientific boundaries

- SnappyHexMesh is the active reference for both exploration and validation.
  Previous alternative-mesher experiments are historical evidence; do not
  resume them unless the user explicitly changes this decision. See section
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
