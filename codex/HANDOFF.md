# Start here: two-element maximum-lift tool

## December 16, 2026 — lift-offset round (attempt 2) FINISHED: outcome rule FAILS on both criteria

Read-only analysis; nothing launched. Compact evidence:
`studies/cfd_validity/results/cf_margin_20261208/liftoffset/results_20261216.json`
(remote root `jony3:/home/jony/dafoamRuns/codex_cf_liftoffset_20261215T112819Z`).
Chain `finished` 2026-12-15 22:46 UTC.

- **Optimization converged by itself:** Uno Success / Feasible KKT point,
  9 iterations, 12 evaluations (feasibility 1.6e-15, stationarity 7.3e-3,
  complementarity 3.0e-8), 5.9 h wall. Watcher active, not triggered (best at
  evaluation 8, three evaluations since). 10 of 12 evaluations feasible.
- **Best (evaluation 8):** objective CL(α+1°) 3.29375, design incidence
  11.154°. **Only the flap cap binds** (0.024166 / 0.024162); main margin
  0.1117 is below its cap 0.11836. The objective falls with incidence, so the
  optimizer lowers α until the flap cap (a lower bound on α) stops it: the
  design incidence is set by the mesh-dependent flap sensor alone.
- **Geometry:** flap rotation +3° and translation x +3 mm unchanged; flap
  translation y moved from −3 mm to **+3 mm** (opposite box bound); flap shape
  identical to the flap-fix design; main shape differs in its aft variables
  (indices 5, 7–11, 13). The flap is still decided by the window.
- **Validation polars, Mantle +1:** 9 of 9 converged (residual 1e-8).
  CL at design 3.30020 = largest CL; parabolic peak 11.120°, i.e. **0.03° below
  the design incidence** (flap-fix: 0.31° below). Largest CL 3.30020 against
  3.30727 for flap-fix (−0.0071) and 3.1516 for the baseline (+0.149).
- **Mantle +2 sweep:** 7 of 8 converged (residual 1e-7). Point 14.154° has no
  residual stop (ran to the iteration cap): do not use. Largest CL 3.42523 at
  12.654°; parabolic peak 12.774°, **margin 1.62°** (flap-fix 1.31°, baseline
  1.84°, same method). Largest CL −0.0006 against flap-fix.
- **Outcome rule (fixed December 14):** +1 peak ≥ 0.5° above design: **no**
  (−0.03°). +2 margin ≥ baseline 1.84°: **no** (1.62°). By the rule: do not
  adopt the formulation; keep the single-point formulation and choose the
  operating incidence from the polar (the December 14 addendum gives flap-fix
  at 10.73°: CL 3.3071 with the baseline's margin). The offset moved the peak
  relative to the design point by about +0.3° on both meshes, short of the
  required 0.5°.

Scope: Mantle +1 fixed connectivity, local steady-RANS optimum; no snappy
cross-check, no global or physical maximum claim. No relaunch armed.

## Flow model switch — December 2026: incompressible `DASimpleFoam` is the default

User decision: the chain now runs incompressible steady RANS (`FLOW_MODEL=incompressible`, same Re,
`nu = 1.4605e-5`). `FLOW_MODEL=compressible` restores `DARhoSimpleFoam` with the original dictionaries.
Findings section 27 has the verified DAFoam unit facts and the smoke test.
- Model files: `flow_models/<model>/`; `workflow.sh` runs `post/flow_model.py prepare` before every stage;
  `runScript.py` refuses a case whose files or `0/` fields belong to the other model. Results carry a
  `flow_model` record (`logs/flow_model.json`).
- **All archived checkpoints, including the October 5 reference, are compressible.** They restart only
  with `FLOW_MODEL=compressible`. Incompressible CLs are a separate result family.
- Smoke test (jony1, 6 ranks, Mantle +1 ±100 m mesh, AOA 8°, cold start): `run_model` converged to
  1e-7 in 3,984 + 2,107 iterations, 582 s; CL 3.10979 (compressible on the same mesh: 3.12638), margin
  0.0518; the CL adjoint converged (GMRES 505, reason 2).
- DAFoam refuses an `empty` (true 2-D) `sym` patch in its mesh check; the symmetry mesh stays.

## Cross-machine audit — November 30, 2026

See [the DAFoam audit](docs/AUDIT_DAFOAM_20261130.md) for the local, jony1,
jony3 and jony4 inventory. `~/dafoamRuns` is absent on all three servers;
the local October 5 portable bundle verifies successfully. The jony3 checkout
does not contain the November 11 derivative repairs. T09 remains blocked and
no new CFD ran. Both local bundles and all project checks passed during the audit.

## No-CFD derivative-chain diagnostic — November 11, 2026: three chain defects located; decisions pending

This was a user-authorized scope change outside the adaptive-topology plan. Runner state is unchanged:
T09 is still `blocked`, awaiting validation. Do not run `advance`. Findings section 26 has the details;
evidence is in `logs/analysis/adaptive_topology/chain_check/` (gitignored), tooling is
`post/topology/chain_check.py`. No primal or adjoint solve ran. The October 5 reference and the T08 study
directory are unchanged. On 16 ranks the diagnostic reproduces the T08 values bit for bit.
- **IDWarp rotations break every CFD gradient.**
  - With the production `useRotations=True`, IDWarp's warp derivative is self-consistent but disagrees
    with FD of its own warp by 150–1400%. With `useRotations=False` it matches to 1e-11.
  - This alone explains the 27% nonOrtho gap (−50.905 against −69.794). It touches every CFD gradient
    the optimizer has used.
  - The rotation term also causes the farfield motion. **The T09 farfield recommendation ("keep warp,
    amend gate") assumed the adjoint differentiates the production warp; it does not. Revisit that
    decision.**
- **Slot GeoGrad KS.** This is a pyGeo bug: the surface-2 sensitivity overwrites the surface-1 one.
  - Fixed, uncommitted: `post/geograd_sensitivity.py`, installed at import by `runScript.py`, with tests.
  - With the fix, all 11 nonzero `mainShape` rows match FD.
- **FFD embedding depends on the decomposition.** On 16 ranks, one main trailing-edge-region surface node
  embeds in the flap FFD, because it lies inside both boxes and pyBlock embeds by point order. It moves
  rigidly with the flap.
- **Skewness KS is not differentiable at x0.** Its one-sided slopes differ, and the AD gives an arbitrary
  subgradient. It is far from its limit (1.0086 against 7.5).
- **The flow angle (patchV) leaks between scenarios.** Each CL adjoint right-hand side was computed in the
  other scenario's flow angle. Expected effect: about 1% on CL and about 10% on the stall-margin slope.
- **Verified.** The DVGeo surface derivative, the DAFoam nonOrtho partial, and the thickness, volume,
  fairness and second-difference rows.
- **User decisions (November 11), all recommended:**
  1. `useRotations=False` after a no-CFD mesh-quality audit.
  2. Regenerate the FFD boxes without surface overlap, with a membership audit.
  3. Skewness becomes monitor-only.
  4. Fix the scenario context now.

  Then repeat the chain check. Only after that: the main10 pilot and re-preparation of the study.
- **Repairs done and verified (uncommitted).**
  - GeoGrad sum and the scenario-context wrapper, installed by `runScript.py`.
  - Skewness monitor-only, gated in validation.
  - `IDWARP_USE_ROTATIONS` defaults to 0, after the no-CFD audit passed: 44/44 trust-window and 18
    stress designs.
  - Separated FFD generator, plus the seed FFD in `studies/adaptive_topology/ffd/`.
  - 570 tests pass.
- **Verification of the repaired configuration** (no solve, 16 and 1 ranks):
  - IDWarp and the full chain match FD to 1e-9 to 1e-13;
  - FFD membership is clean;
  - 1-rank and 16-rank meshes are identical;
  - the context fix is exact.
  Findings section 26 has the tables.
- **Next, needs your go-ahead:** a CFD main10 pilot on the repaired configuration (CL adjoint against FD
  at a 1e-8 diagnostic residual). Then re-prepare the derivative study (new FFD, rotations off, skewness
  monitored, `u_CL_path` bump) and invalidate T07/T08 through the runner.

## T09 result — November 10, 2026: derivative gate NO-GO (blocked); repair before any rerun

T09 (attempt `20261110T214226Z_39da63`) assessed T08 independently. It used the full raw logs, fetched
read-only from jony3 (103 files, remote SHA-256 verified), and direct measurements of the deformed meshes.
Gate: `logs/analysis/adaptive_topology/derivatives/summary.json`, **`go: false`**. Findings section 25 has
the details. No CFD, mesh or optimization ran, and the October 5 reference is unchanged.
- **Coverage.** T08 stopped after `gate-main10`. Flap shape, AOA, flap rotation, both flap translations and
  c1 have no data, so mandatory directions are missing.
- **The farfield really moves; cause found.**
  - `pyDAFoam.setMesh` gives IDWarp only the wall patches (main, flap) as warping surfaces. The `inout`
    farfield is therefore warped like interior nodes (IDWarp 2.6.4, `useRotations=True`). `symmetryPlanes`
    keep z exact.
  - The farfield displacement is linear in h, about 1.07× the largest surface displacement (2.15e-4 m at
    0.75 mm, 8.7e-4 m at 3 mm).
  - Connectivity, the seed (`polyMesh` and `0/` byte-identical), residual convergence and checkMesh all hold.
  - This is the production optimizer's deformation, and the adjoint differentiates the same warp. The
    rejection reflects the study contract, not a derivative inconsistency.
- **High-lift CL noise is 5.6× the prior (1.67e-4).** Solves stop on the 1e-7 residual while CL still
  drifts by 5e-8 to 2.6e-7 per iteration. The probe solves are clean (6e-7). The 0.75 mm pair is therefore
  not meaningful.
- **main10 CL is inconclusive (diagnostic).** FD gives 1.2325 and 1.2378 per m at 1.5 and 3 mm (0.4% apart);
  the adjoint gives 1.1664. The 5.4–5.8% gap is within k·u_D. CL is strongly curved and peaks near +1 mm.
- **Deterministic derivative defects (no CFD needed to reproduce).**
  - The slot-clearance GeoGrad KS total is exactly zero for all 14 `mainShape` variables, while its value
    changes linearly (−0.138 per m).
  - The mesh non-orthogonality KS total is 27% below a smooth, step-independent FD.
  - `mainCumulativeFairness[0]` and the skewness KS are kinked at the base point.
  - Thickness, volume and FFD second-difference rows verify to 1e-8 or better.
- **Recommended next steps (small; no optimization).**
  1. Check the derivative chain without CFD in the solver image: the slot-KS row and the
     nonOrtho/IDWarp chain.
  2. User decision on the farfield. Recommended: keep the production warp and amend the gate. Alternative:
     pin the farfield.
  3. Record a tighter diagnostic residual (for example 1e-8).
  4. Run a ~30 min main10 pilot.
  5. Only then invalidate T07/T08, re-prepare the study, and bump `u_CL_path` in the policy.

  **Do not run `advance`: the T09 gate blocks.**
- **User decisions (November 11).**
  - Keep the production warp and amend the gate; do not pin the farfield.
  - Derivative diagnostics use a residual of 1e-8 (production stays 1e-7/4000).
  - Next: the no-CFD derivative-chain check, before the pilot and re-preparation. This repair is outside
    the current plan; record the scope change before running it.

## T08 result — November 10, 2026

T08 ran on jony3 and stopped at the first diagnostic gate after 925.5 s
(exit 4, no OOM). Baseline and adjoint completed; all six mainShape[10]
perturbations and both noise cases were rejected because the deformed domain
bounding box differed from the reference. The gate stopped the remaining 42
cases. The cause of the bounding-box change has not been independently
investigated; do not interpret this as a derivative verification or relax the
gate without investigation. Launch record:
`logs/remote_at_t08_20261110t193048z_9ca27a.json`. Evidence collection was
completed under `logs/analysis/adaptive_topology/at_t08_20261110t193048z_9ca27a/`.
The runner completed T08 (job checks only). The T09 assessment is above.

Technical handoff prepared **2026-09-18**. This is the `codex/` directory of
`git@github.com:benoitpaillard/dafoamCases.git`. The publication branch is
`codex/two-element-maxlift-handoff-20260918`; the local source was `master`.
Read this file before launching a new simulation. `AGENTS.md` preserves the
user's operating rules for another Codex session.

## Compute server — November 10, 2026: jony3 restored; T08 awaits disk cleanup

The user corrected the temporary jony4 selection: **jony3 remains the project
computation server**, enforced by `migration/hosts.json:compute_host` without
fallback. The original RAM requirements remain intact: 32 GiB available,
16 GiB minimum container cap, and allocation limited to 75% of available RAM
(maximum 48 GiB). No RAM revision was applied and no file indexer was stopped.

T07 was reviewed and formally completed. T08 has not launched and has no active
runner attempt. **Wait for the user to report that jony3 disk cleanup is done**,
then re-probe its resources before launching T08. The 32 GiB free-disk floor
stays in force; the last recorded jony3 availability was about 19.4 GiB.
The jony4 read-only preflight is retained as historical evidence under
`logs/analysis/adaptive_topology/t08_preflight_jony4_20261110/`.

## Prepared — November 10, 2026 (adaptive topology T07): fixed-connectivity derivative study ready for T08

T07 prepared, and did not run, the scaled derivative experiment. No mesh, CFD, optimization or remote job ran.
- **Mode.** The October 5 snappy mesh is deformed by pyGeo + IDWarp only. Every evaluation is a fresh process
  from the verified October 5 seed. Both scenarios are residual-only, and the **8000 diagnostic cap is recorded
  per case** (production stays 4000). DAFoam mesh-quality checks stay active.
- **Experiment.** 47 design evaluations (≤48) plus 1 adjoint task (complete Jacobian, physical units).
  `mainShape[10]` ±0.75/1.5/3 mm first; then `flapShape[5]`, AOA, `flapRotation`, both flap translations and
  the c1 step (trust-normalised), each with a halving ladder. A return-path noise estimate follows the first
  direction, and a stop gate closes each phase. 53 cases, 17,850 s of wall caps within the 6 h job budget.
- **Files.** `studies/adaptive_topology/derivatives_design.json` (frozen contract) and `derivatives.json`
  (generated T06 manifest); `post/topology/derivatives.py`; new `runScript.py`/`workflow.sh` derivative tasks;
  39 tests in `post/test_topology_derivatives.py`.
- **Verification.** 555 project unit tests, the real launcher dry-run (53 cases, no remote mutation), and a real
  T06 driver run of the manifest with a fake solver, interrupted, resumed and collected. See
  `docs/MIGRATION.md` section 14 and the T07 completion note.
- **Next.** T08 launches it; the jony3 32 GiB free-disk floor still blocks it (~19.4 GiB free). T09 recomputes
  the derivatives independently and owns the go/no-go. No aerodynamic result changed; the October 5 reference
  stands.

## Implementation — November 10, 2026 (adaptive topology T06): complete and formally reconciled

T06 bounded study launch/resume/collection tooling is complete in the runner.
All **516 project unit tests**, including **129 study tests**, static checks and
bundle verification passed; the runner repeated its full acceptance checks.
The original unreturned agent was recovered using the explicit `reconcile-agent`
command. Its historical process exit remains unknown; the checksummed receipt is
`logs/tasks/adaptive_topology/T06/20261010T081728Z_ffe821/reconciliation.json`.
No successor was started: **T07 is next**. No mesh, CFD or optimization ran.

**Computations are now pinned to jony3**, enforced by
`migration/hosts.json:compute_host` and host selection without fallback.
User linger is enabled and verified, the exact solver image and reference seed
are present, and the real CLI dry-run/probe passed. Future launches are still
blocked by free disk: approximately **19.4 GiB versus the 32 GiB floor**. Free
at least approximately 12.7 GiB more and re-probe before a computation; no files
were deleted or storage limit relaxed. The October 5 aerodynamic reference
remains unchanged. See `docs/MIGRATION.md` section 13 and the T06 completion note.

## Implementation — October 9, 2026 (adaptive topology T05): CL-only label independent of print cadence

Code/tests/replay only; no CFD, mesh or optimization ran (details: `docs/MIGRATION.md`,
"CL-only convergence reports").
- **New default method.** `post/analyze_cl_convergence.py` reports
  `iteration_window_v2` (schema 2): a declared **500-iteration** window over cumulative
  iterations (all native invocations of one solve), std <=1e-4 and |slope| <=1e-7 per
  iteration (production native limits), >=8 samples with gaps <=71.4 iterations. Native
  rolling statistics and sampled estimates are separate evidence; an unresolved window
  (sparse printing, a solve shorter than the window) is `inconclusive`, never converged.
  The October 5 definition stays available as `legacy_printed_tail` (schema 1); saved
  reports are not reclassified. Residual/continuity/adjoint/CD stay non-required.
- **Replay result** (`logs/analysis/adaptive_topology/cl_reporting/summary.json`,
  `go: true`): intervals 1 and 10 agree on every saved solve and truncated replay;
  interval 100 only ever drops to `inconclusive`, with the reason recorded. The
  legacy label changes with the interval on 10 truncated replays. The October 7 probe stop
  (289 iterations, CL 0.0259 off) is no longer "converged" (`inconclusive`); the
  under-converged recapture stop (2312) and the capped cold start (std 2.1e-2 over the
  native 1000-iteration window) are `not_converged`; the +3 mm recapture is residual
  converged but its CL still drifts (`not_converged`); the capped -3 mm solve is
  `not_converged` and marginal.
- **Consequences.** A warm native stop after ~100 iterations (the adjoint high-lift solve)
  is `inconclusive`: runtime acceptance is unchanged and `analyze_validation` still uses
  the runtime fields. At the default print interval 100 the sampled evidence cannot resolve
  the window; use `PRIMAL_HISTORY_INTERVAL <= 50` or rely on a native window >= 500.
  `post/primal_log.py` now groups continued solves (also used by the force-stability
  fallback); the window and limits are provisional, one geometry/mesh/seed.

## Implementation — October 9, 2026 (adaptive topology T04): model identity and certificate-gated cache

Code/tests only; no CFD, mesh or optimization ran (details: `docs/MIGRATION.md`,
"Model identity and acceptance certificates").
- **Seed vs certificate.** A cached `case_state` is only a seed. Reuse of a
  validated baseline now needs a sealed `acceptance_certificate.json` that still
  matches CAD/FFD, mesh, effective snappy recipe (also a template edit at offset 0),
  solver image, flow settings, acceptance policy and reference. Unknown or conflicting
  provenance is rejected. Every cache made before this change is a seed only, so the
  next non-baseline-only validation is fresh once.
- **Family labels are diagnostics.** A/B/C/D from the 2-D wall faces, local TE/slot
  resolution, layers, quality and CAD deviation never prove equivalence or accuracy.
  A 1e-12 m coordinate drift is negligible for family purposes but never matches an
  exact digest.
- **Coloring** is bound to the mesh connectivity; unbound or stale caches are removed
  after a mesh restore.
- **Evidence.** `post/test_topology_identity.py` (50 tests; frozen c1/control
  fixtures with source SHA-256); `logs/analysis/adaptive_topology/topology_identity/`.
- **Not exercised.** The new workflow calls have not run in the container, and the
  launcher does not yet export `SOLVER_IMAGE_ID`, so the solver identity is the recorded
  expected image.

## Implementation — October 9, 2026 (adaptive topology T03): explicit transition state and cumulative budget

Code/tests only; no CFD, mesh or optimization ran. `post/primal_stopping.py`
is now policy schema 3 (details: `docs/MIGRATION.md`, "Transition state and
iteration budget").
- **Transition rule.** Native CL may end a solve only if the solver's state is
  known and accepted, and the angle/operating inputs, the volume coordinates
  actually passed to DAFoam and the owning scenario are all unchanged. A
  seed is known only through a SHA-256 certificate of `0/` + `polyMesh`, bound
  after run_primary and installed for the adjoint task. Mapped, remeshed,
  deformed and unknown states end on residual, whatever their angle. This
  removes the reliance on the template-angle accident (findings 19.2/21.4).
- **Budget.** `endTime` caps the iterations of all invocations of one solve
  combined. Exact interruption is not available in the pinned image (checked,
  not rebuilt). A continuation therefore runs only while an in-budget stop
  remains possible. An overshoot is rejected (`basis=over_budget`) but its
  residual convergence is still reported. The section 23 case of 3900 CL +
  500 residual is no longer accepted.
- **Evidence.** All 279 unit tests and static checks passed. The frozen
  contract, case replays and source hashes are in
  `logs/analysis/adaptive_topology/stopping_contract.json`.
- **Untested in the real solver.** The adjoint high-lift primal stays warm only
  if the IDWarp coordinates are bit-identical across processes and the owner
  is resolved. Otherwise it ends on residual: a cost, not a safety risk. The
  next CFD run must check `transition.reasons` in its stop records.

## Result — October 9, 2026 (adaptive topology T01/T02): refactor confirmation control passed

The required `workflow_steps` confirmation ran as adaptive-topology T01 on
jony4 (19:28–19:31 UTC, 183.5 s, exit 0, no OOM, exact image `9ad739b9…`).
It is the unchanged October 5 snappy baseline, seeded from the October 5
checkpoint, with the task 1.6 settings. T02 collected 58 checksummed files and
compared them independently: **GO**.
- **Bit-identical to task 1.6.** Validated CL=3.3946932049038594 (Δ=0; +5.6e-8
  vs the October 5 anchor). Probe 3.36565812 (+2.1e-7 vs the residual
  control). Recapture Δ=+2.9e-6 and margin Δ=−1.6e-7, inside the 1e-3/1e-4/2e-3
  limits. Every per-iteration CL, stop record and the CL-adjoint gradient
  (189 GMRES, reason 2) match task 1.6 exactly, across hosts.
- **Same inputs.** Mesh `0bdba560…` is byte-identical to the seed. CAD/FFD and
  the boundary are identical. Raw checkMesh shows the same two failed checks
  as the reference: small determinant on all 17,096 cells and 598 concave cells.
- **Stopping.** Angle-change solves ended on residual. Only the adjoint
  high-lift primal stopped natively on CL (104 iterations, −3.3e-5 vs the
  residual control). No cap stops; the largest cumulative count is 3803 ≤ 4000.
- **Report key sets.** Three report key sets differ from task 1.6 only by
  additive mesh-refinement keys (`mesh_refinement_level_offset`,
  `cached_mesh_refinement_level_offset`, `refinement_matches`). Task 3.2's
  `post/validation_recovery.py` added them before the refactor. They are
  already in the pre-refactor heredoc record and the pre-refactor task 3.3
  run. No key was removed, and all shared values are equal.
- **Path noise re-measured.** The residual-converged same-angle spread is
  u_CL_path=2.69e-5, below the provisional 3e-5, which therefore stands.

The validated baseline is qualified for the baseline-only RVW path. Screening,
backtracking and IJW bookkeeping remain unexercised until the next joint
continuation. The October 5 control remains the reference. Evidence:
`logs/analysis/adaptive_topology/control/summary.json`.

## Prepared — October 9, 2026: adaptive topology execution plan

The requested detailed successor plan is in
[`tasks/adaptive_topology/README.md`](tasks/adaptive_topology/README.md).
It has 36 sequential tasks, assigned Claude models/effort, full task prompts,
scientific gates and a runnable orchestrator. Findings section 24 records its
scope and boundaries.

```bash
./tasks/run_adaptive_topology.sh doctor
./tasks/run_adaptive_topology.sh list
./tasks/run_adaptive_topology.sh advance
```

Repeat `advance` after each task finishes: it validates the current attempt
and starts at most one successor. Long-job launches return immediately;
calling again while a job runs returns 75. Progress is separate from the old
plan, in `logs/tasks/adaptive_topology/state.json`. T00 inventories/freezes
inputs; T01 retains the required unchanged-geometry refactor confirmation.
The adaptive CFD controller is a future task output. No LLM task, mesh job,
CFD or optimization was launched while preparing this package; numerical
policies and the reference checkpoint remain unchanged.

## Review — October 9, 2026: plan completed; scientific acceptance remains open

Read findings **section 23** for the review and proposed regression/CFD tests.
The reference remains CL=3.3946931488; c1's validated +0.0096141 candidate is
not promoted. No new CFD or optimization was launched by this review.

- The task 3.3 cold diagnostic finished: mapped CL=3.3946932049, fully
  validated; cold CL=3.32237237417 at the 4000 cap, rejected. This is not
  evidence of a second converged branch. Compact reports were fetched and
  checksummed in `logs/analysis/project_review_20261009/`.
- Current trust logic still replays c1 as `expand`; do not use that expansion.
  Explicit mesh/geometry-transition detection is missing from CL stopping.
  A synthetic regression also accepts a residual stop at cumulative 4400
  with a configured 4000 cap; proposed fixes/tests are in section 23.
- Keep the required `workflow_steps_confirmation` control below. Then
  prioritize fixed-connectivity derivative checks and topology-stable snappy
  experiments, paired base/candidate refinement, branch continuation and
  repeated restart tests. The three refinement meshes have not been solved.
- All 222 lightweight unit tests and static checks passed; both handoff
  bundles verified. Solver policies and `tasks/plan.json` are unchanged.

This dated review and the recent result sections supersede older pending-test
language further down this historical handoff. The proposed next tests are
now organized in the separate adaptive topology plan above; their execution
has not started.

## Solver hosts — October 8, 2026: jony1, jony3, jony4

CFD launches now choose their host automatically (`migration/hosts.json`,
`migration/solver_hosts.py select`, `tasks/run_task.sh hosts`): exact image,
RAM/disk/cores, seed checkpoint present, no running job of this case; other
projects' containers only with `ALLOW_SHARED_HOST=1`; jony3 preferred for
comparable timings; container memory cap derived from available RAM. The
October 5 seed checkpoint is staged and hash-verified on jony1 and jony4
(`~/dafoamRuns/seeds/snappy_control_20261005/`). The exact solver image is
being copied jony3 → jony4 (detached unit `dafoam-image-transfer-jony4`,
~1.2 MB/s link; `migration/transfer_solver_image.sh --status jony3 jony4`).
jony1 cannot host the image until ~25 GB of disk is freed (16 GB free; old
`dafoam/opt-packages` v3/v4 images are ~15 GB) and needs `N_PROCS=12`.
Details: `docs/MIGRATION.md` section 7b.

## Refactor — October 9, 2026 (task 4.3): workflow heredocs moved to `post/workflow_steps.py`; confirmation control required before the next campaign

The 46 inline `python - <<'PY'` heredocs are gone: 29 in
`robust_validation_workflow.sh` and 17 in `iterative_joint_workflow.sh`. They
are now 38 named steps in `post/workflow_steps.py`. Each script calls them
through a `workflow_step` helper:
`PYTHONPATH="$case_dir/post" python -m workflow_steps STEP ARG...`.

**Behaviour is unchanged.** Arguments, bash control flow, policies,
thresholds and report schemas are all the same. The module map is in
`README.md` ("Workflow Python steps").

Proof without CFD:
- **Record.** The original heredocs were run on 518 fixture cases taken from
  `logs/analysis/*/evidence`, plus synthetic edge cases.
- **Equality.** Every step gives the same exit code, stdout, stderr and
  written-file SHA-256 as the record.
- **Mechanical rewrite.** Each script equals its frozen pre-refactor copy with
  only the heredocs replaced.
- **Static and unit checks.** `bash -n` passes, as does the full
  `migration/check_project.sh` suite (`post/test_workflow_steps.py`).

Evidence: `logs/tasks/4.3.md`.

**Before the next CFD campaign, run a task 1.6-style confirmation control.**
This means an unchanged-geometry snappy baseline seeded from the October 5
checkpoint, with host chosen by `migration/solver_hosts.py`:

```bash
migration/launch_remote_control.sh workflow_steps_confirmation \
  "unchanged-geometry snappy control after the task 4.3 workflow_steps refactor, seeded from the October 5 checkpoint" \
  PRIMAL_HISTORY_INTERVAL=1
```

These are the same settings as task 1.6, so the two runs compare like for
like.

**Acceptance:**
- Exit 0, and `validation.json`, `recovery.json`, `model_agreement.json` and
  `baseline_cache_decision.json` have the same key sets as the task 1.6
  confirmation.
- Validated CL reproduces the task 1.6 value (3.3946932049) to solver
  reproducibility. Task 1.6 itself was within 5.6e-8 of October 5.
- Probe CL, recapture delta and lift-slope margin are inside the task 1.7
  limits (1e-3, 1e-4, 2e-3).
- Guards, primary capture and the objective adjoint all passed.

This control runs only the baseline-only RVW path. The screening,
backtracking and IJW cycle-bookkeeping steps first run in production at the
next joint continuation. Check its first cycle's `convergence.csv` row and
`model_agreement.json` trust windows by hand.

No CFD was launched by task 4.3. The October 5 control (CL=3.3946931488)
remains the reference.

## Prepared — October 9, 2026 (task 3.2): snappy refinement study, meshes only

`MESH_REFINEMENT_LEVEL_OFFSET` (-1/0/+1, default 0) shifts all snappy
refinement levels; layers scale through `relativeSizes`. The three meshes of
the October 5 geometry were generated on jony3, **mesh only, no solve**:
8,439 / 17,096 / 49,297 cells. Offset 0 is byte-identical to the reference
mesh (`0bdba560…`). All quality checks match the reference failure pattern
(determinant artefact plus concave cells). **The flap is not self-similar:**
at offset 0 part of the flap stays at the min surface level, so a
-1/0/+1 CL set is not a uniform-ratio family (no Richardson extrapolation
as is). The residual-only controls `refine_m1/0/p1` are prepared in
`logs/tasks/3.2.md` with the explicit `AUDIT_ALLOW_SEED_MESH_MISMATCH=1`;
each uses a recorded `PRIMAL_ITERATION_CAP=8000` (user decision). None was launched. Details: findings section 22, `docs/MIGRATION.md`
section 11, `logs/analysis/refinement_meshes_20261008/`.

## Result — October 8, 2026 (task 3.1c): ±3 mm pair — the remesh CL shift is a snappy topology switch

**One FFD control point (`mainShape[10]`, near the main TE) was moved ±3 mm.
Each run used a fresh snappy mesh and mapped seed fields, on jony4.**
- **+3 mm:** stayed in the reference mesh family. It **validated at
  CL=3.3953805, ΔCL=+0.00069**, inside the 0.002 gain tolerance. The adjoint
  predicted +0.00350, so the deviation is −0.0028, which exceeds the
  tolerance even within the family.
- **−3 mm:** snappy's explicit feature-edge cascade near the main TE was cut
  short. The mesh fell into the 15.4k family (15,435 cells; 2-D main wall
  417 → 236 faces).
  - CL relaxes from the mapped ≈3.39 to a **converged level of about 3.3000
    (ΔCL≈−0.095)**. The exponential fit puts CL∞ 1.1e-4 below the capped
    value.
  - It was rejected at the 4000 cap (exit 4) only because nuTilda was
    2.0e-7. No floor: every residual decays at −0.76 decades per 1000
    iterations and reaches 1e-7 at about 4,400.
  - A c1 candidate in the same family lands at the same offset (−0.088).
- **The asymmetry is a topology effect, not a convergence effect.** Finding
  9.3 is explained for snappy.

| Check | Result |
| --- | --- |
| +3 mm probe CL / margin | 3.3656590 / 0.029722 (base 0.029035) |
| +3 mm separation main / flap | 0.00598 / 0.01584 |
| +3 mm capture Δ | −2.3e-4 |
| +3 mm adjoint | Passed, 202 GMRES, reason 2 |
| Family fingerprint (2-D main/flap wall faces) | A 417/99 (reference, +3 mm); D ~235/99 (−3 mm) |
| Angle detection | Keep the conservative classification (template angle 0°) and make "mapped onto a fresh mesh ⇒ residual required" explicit. If the seed angle had been read, +3 mm would have been accepted on CL at iteration 198 with a +3.6e-3 error, a false "gain" that matches the prediction. −3 mm would have been unchanged: the CL criterion never fired. |

**No lift gain and no accuracy claim follows.** Both designs are probes, and
the October 5 control (CL=3.3946931488) remains the reference. Next:
- Compare fresh-mesh CL only within a declared family.
- Make the snappy feature refinement near the main TE topology-stable.
- Optionally, run a fixed-topology (IDWarp) evaluation of ±3 mm to separate
  the linearization error. Raising endTime is not a fix.

Details: findings section 21 and
`logs/analysis/topology_perturbation_pair_20261008/` (`summary.md`, PNGs,
`analysis.json`). Run records: `logs/remote_topology_perturb_main_{p3mm,m3mm}.json`.
Design and first-attempt history: `logs/tasks/3.1.md`. On jony4, detached
runs need linger: the first +3 mm launch died with the SSH session
(`docs/MIGRATION.md` 7b). No CFD was launched by task 3.1c.

## Result — October 8, 2026 (tasks 2.2–2.3): joint continuation c1 — validated gain +0.0096, then stop and investigate

**A validated gain exists, but snappy remesh topology jumps dominate.** The
bounded continuation (one cycle, three UNO majors plus fresh-mesh validation)
ran on jony3 16:53–18:05 UTC (4,295 s). It exited 0 with no OOM; peak RAM
was 8.44 GiB.

| Item | Value |
| --- | --- |
| Optimizer majors (CL) | 3.40278 / 3.42586 / 3.44773, all feasible. Three earlier trial steps were rejected for the 4000-iteration budget. |
| Optimizer exit | Planned `major_iteration_limit` checkpoint, not a crash (`check_planned_optimizer_exit.py` re-run). |
| Selected design | `interpolation_4_0.78125`, **validated CL=3.4043072580**: +0.0096141 vs October 5. Predicted gain +0.00635, actual/predicted 1.52. Full tier, restartable. |
| Selected design checks | Margin 0.0309; separation 0.0059/0.0170; capture −3.3e-4; adjoint 182 GMRES, reason 2; all scenarios ended on residual. |
| Every full major step | Failed fresh-mesh convergence. Iteration 6 collapsed to CL 2.67. Iteration 5 sat at 3.428 with residual 1.5e-7, so the budget rejected it. |
| Root cause | snappy explicit feature-edge refinement switches between topologies (~17.08k / 17.59k / 15.9k cells) under sub-mm changes. Same-neighbourhood designs validate −0.02 (17.59k) to −0.15 (15.9k) vs the reference family, or collapse. |
| Stopping rule | Held on 26 perturbed geometries: no angle-change solve was accepted on CL. Rejections were the 4000-iteration cap or budget (residual 1–2.5e-7). |

**Verdict:**
- Do not run another cycle unchanged.
- Override the automatic trust `expand` (×1.5): the selected design used
  0.49 of 3 mm, and larger steps switch topology.
- Run task 3.1 (topology sensitivity) first, then decide the validation
  iteration budget.
- The October 5 control (CL=3.3946931488) stays the reference. The new
  candidate is recorded in
  `logs/analysis/joint_continuation_c1_20261008/candidate_checkpoint.json`,
  not promoted; promotion is a user decision.

Details: findings section 20; `analysis.json` and
`dashboard/optimization_dashboard.png` are in that directory. No further CFD
was launched.

## Result — October 8, 2026 (tasks 1.6–1.7): stopping rule (a)+(c) confirmed by CFD

**The confirmation pilot passed every acceptance limit.** It is an
unchanged-geometry snappy baseline with the production defaults, seeded from
the October 5 checkpoint. It ran on jony3 07:34:44–07:38:50 UTC (246.4 s), exit
0, no OOM, peak RAM 5.27 GiB, with a mesh byte-identical to the seed. It
validated CL=3.3946932049, +5.6e-8 vs the reference, with convergence basis
`residual`.

| Check | Result |
| --- | --- |
| Probe CL | 3.36565812, +2.1e-7 vs the residual-converged value; limit 1e-3 |
| Recapture delta | −2.69e-5; limit 1e-4 |
| Lift-slope margin | 0.02903509, −1.6e-7; limit 2e-3 |
| Guards | All guards passed |
| Iteration-cap stops | None |
| Adjoint | 189 GMRES iterations, reason 2; gradient vs October 5: L2 1.6e-3, cosine 0.9999987, patchV 0.41% |

- **Continuation path.** It worked in the real solver. Four angle-change solves
  fired 35 CL stops and every one was continued to a residual stop. Without
  it, the adjoint probe would have repeated the October 7 false convergence
  (iteration 291, CL −2.6e-2).
- **Measured saving.** It was only 8.8% of primal iterations: −4.4% wall time
  vs the task 1.2 control, +2.8% vs October 5. The mapped strict high-lift
  solve reads the seed angle from the template `0/U` `inletValue` (0°), so it
  is treated, conservatively, as an angle change. Each continuation also adds
  ≥101 iterations.

**Verdict:** the stopping rule may be used for the bounded joint continuation
(next task in `tasks/plan.json`). The October 5 control (CL=3.3946931488)
remains the reference; this pilot is not promoted. The perturbed-geometry
recheck is still open. Details are in findings section 19 and
`logs/analysis/clstop_confirmation_20261008/analysis.json`. No further CFD was
launched.

## Result — October 7, 2026 (tasks 1.3–1.5): stopping rule calibrated offline, rule (a)+(c) decided and implemented; not yet confirmed by CFD

**The residual-only history control (task 1.2) finished.** It ran on jony3
20:04:17–20:08:35 UTC (257.7 s), exit 0, no OOM, peak RAM 6.7 GiB, and
validated CL=3.3946931490 (October 5 within 2.4e-10). Every solve stopped on
the residual criterion at the October 5 iterations. Per-iteration CL histories
are deterministic: they match October 5 to 1.9e-9.

The fresh mesh differs from the seed in 2 point coordinates by 1e-12 m, so its
digest is new; topology, CAD and FFD are identical. It is not a new reference;
**the October 5 control remains the reference.** Evidence (49 checksummed
files) and `summary.json` are in
`logs/analysis/residual_history_control_20261007/`.

`post/calibrate_primal_stopping.py` replays the exact native std/slope
criterion. It reproduces the pilot's stop at 101 exactly and its probe stop
at 289. Results, findings section 18 and
`logs/analysis/primal_stopping_calibration_20261007/`:

- **CL stopping is unsafe on solves whose inlet angle changed.** These are the
  probe, the recapture and every optimizer primal, because the solver is
  shared and states are not reset. Slope 1e-7 passes the plain replay but
  fails a phase-shift stress test (probe error 2.7e-2).
- **Continuity/residual floors miss slow drift.** The recapture is 7.3e-4 low
  at iteration 2283 even though both floors pass.
- **Decided in task 1.4 (user-confirmed): residual on angle change; native
  CL stop (std 1e-4, slope 1e-7, 25%, >100) only for same-angle warm solves.**
  Probe and recapture stay exact, high-lift error is ≤3.6e-5, and it saves
  19.9% of validation primal iterations (~24 s) but ~0 in optimization.
- **Implemented in task 1.5 (no CFD run).** The CL tolerances are cached in the
  DASolver constructor, so `PrimalStoppingBoundary` enforces the rule in
  Python: it parses the solver's final statistics (rank 0 tees descriptor 1),
  records the criterion that actually fired (`residual`, `cl`, `iteration_cap`)
  in `logs/primal_stops.jsonl`, and on an angle-change solve that ends on a CL
  stop it continues (re-invokes `solvePrimal`) until a residual stop, else
  rejects like an iteration cap. Optional continuity/field-residual floors are
  enforced on native CL stops and reported per scenario (off by default).
  `convergence_basis` is `residual`, `cl_only` or `mixed_residual_cl` per the
  actual criteria; `PRIMAL_CL_SLOPE_TOL` now defaults to `1e-7`. Details:
  `docs/MIGRATION.md` "Native CL stopping". **The continuation and `tee`
  capture paths have only run against test doubles; task 1.6 must confirm
  them.** `PRIMAL_STOP_POLICY=residual` remains the exact zero-code fallback.

This is one geometry/mesh/seed, not a universal tolerance. The production
policy is unchanged and no further CFD was run.

## Result — October 7, 2026: CL-stopping pilot finished; probe falsely converged

**Outcome (analyzed, findings section 17):** exit 0 in 158.58 s (−33.8%),
validated CL=3.3947191939, but the stall probe stopped at iteration 289 with
CL=3.33973 against the residual-converged 3.36566 — a false convergence at the
turning point of a slow transient that overstated the stall margin (0.055 vs
0.029). The recapture under-converged by 7e-4. The CL adjoint gradient still
matches October 5 within 0.3%. **Fix the native stopping rule (see section 17
options) before any optimization; the October 5 control remains the
reference.** Analysis: `logs/analysis/snappy_clstop_pilot_20261007/analysis.json`.

**Task plan:** `tasks/plan.json` holds the post-pilot plan (commit → fix the
stopping rule with a residual-only history control, offline calibration, a
user decision, implementation, confirmation pilot → bounded joint continuation
→ robustness studies → hardening), each task with its assigned model/effort
and a self-contained prompt. Launch from the terminal with
`tasks/run_task.sh list|next|show|run|done`; CFD tasks go through
`migration/launch_remote_control.sh` (snapshot push, seed overlay, bounded
detached run, then return). See `tasks/README.md`.

### Launch record (for provenance)

The recommended unchanged-geometry snappy pilot with the new native
`PRIMAL_STOP_POLICY=residual_or_cl` policy was **launched at 17:59:28 UTC**
in a fresh isolated snapshot
`/home/jony/dafoamRuns/multi-element-snappy-clstop-pilot-20261007T175825Z`.
It is a baseline-only control (no optimizer, no candidates). Geometry, FFD,
recovery inputs, fairness reference, solver image and acceptance policy are
unchanged; the root mesh and primary fields were replaced by the October 5
control's verified `shape_baseline/case_state` (mesh digest `0bdba560…`,
all six field hashes verified against `restart_checkpoint.json`) using the
new opt-in `AUDIT_PRIMARY_SEED_STATE` overlay in
`migration/launch_baseline_audit.sh`. Bounds are the usual 16 core-bound
ranks, 48 GiB RAM/no swap, 8 GiB shm, two hours, >=20 GiB free disk. Container
`cf120a982f80bcaff545ca59f56ec7f0952ca9d9841d4bb9e1279feba951a0b0`, monitor
unit `dafoam-baseline-audit-20261007T175928Z`, both confirmed running; the
pipeline skipped the eligible cache to force a fresh solve. **Its result is
not yet analyzed.** Compare against the October 5 residual control
(CL=3.3946931488, 239.58 s): native stop reasons in `logs/primal_stops.jsonl`,
`convergence_basis`/`cl_only_convergence` in `validation.json`, lift, stall
margin, separation, capture and adjoint. Do not start optimization before
that analysis. Records: local `logs/remote_snappy_clstop_pilot.json`,
`logs/snappy_clstop_pilot_launch/`, `logs/snappy_clstop_pilot_source_snapshot.json`
(2,489 files, verified remotely with the new `migration/push_source_snapshot.py`).
All 108 unit tests, static checks and bundle verification passed before launch.
The October 5 container's final inspection was archived as
`final_docker_inspect_before_reuse.json` in its snapshot before name reuse.

```bash
ssh jony3 'tail -n 40 /home/jony/dafoamRuns/multi-element-snappy-clstop-pilot-20261007T175825Z/logs/pipeline.log'
ssh jony3 'cat /home/jony/dafoamRuns/multi-element-snappy-clstop-pilot-20261007T175825Z/logs/resource_watchdog.json'
```

## Resume status — October 5, 2026

The bundle's 2,334 files passed size/SHA-256 verification. jony3 has the exact
saved solver image, 32 physical cores and 125 GiB RAM; the local computer has
15 GiB RAM and was already swapping. Keep CFD on jony3.

**Latest result: the fresh snappy-only baseline control passed full validation,
exit 0, with restartable CL=3.3946931488 at 14.82286084 degrees.** Both strict
scenarios met the 1e-7 residual criterion; stall, separation, fairness,
primary-flow capture and the CL objective adjoint passed. This reproduces the
saved baseline within 0.00778%; it is not an optimization gain. Recommend
continuing with snappy-only optimization from this explicitly validated
checkpoint. The user has now selected **snappy as the reference for all
future exploration and validation**. No new run was launched
during analysis. Physical accuracy and topology-changing perturbations remain
unverified; raw snappy checkMesh still reports determinant/concavity failures.

The backend-cache bug and cross-backend gain arithmetic are repaired in source
and covered by regression tests. Cached meshes now need proven provenance;
new primary archives bind their backend to the mesh digest. Predicted gains
use the exploration baseline and actual gains use the target-mesh baseline.
This is a code correction, **not a newly validated lift improvement**.

`migration/launch_baseline_audit.sh` provides the bounded launch:
16 MPI ranks, 48 GiB RAM, no container swap, 8 GiB shared memory, two hours,
20 GiB minimum free disk and 20 GiB maximum case size. Its default backend is
now snappy. See the current launch record below and `docs/MIGRATION.md` for
operational details. Earlier alternative-mesher experiments are closed;
their unchanged evidence and results are retained in findings sections 10–13.

The **fresh snappy-only baseline control** ran **17:19:53–17:23:53 UTC**
(239.58 seconds), from `latest_snappy` in a new isolated snapshot:
`/home/jony/dafoamRuns/multi-element-snappy-control-20261005T170812Z` on jony3.
The geometry, saved primary-flow seed, solver image and acceptance policy are
unchanged; only the requested fresh-mesh backend changes to `snappy`. The
resource bounds were 16 ranks, 48 GiB RAM/no swap and two hours. The monitor
reports `finished`, exit 0, OOMKilled=false, with no resource stop. Across eight
samples, peak RAM was **5.265 GiB**, including the objective-adjoint phase;
free disk stayed >=78.415 GiB. This does not measure full optimization peaks.
The pipeline confirms a fresh solve despite an eligible same-backend cache.
The regenerated 17,096-cell mesh and CAD/FFD are byte-identical to the saved
checkpoint; the primary archives and restored root fields match. Records are
`logs/remote_snappy_control.json` locally and
`logs/source_snapshot.json`, `logs/resource_watchdog.json` and
`logs/resource_usage.csv` remotely. No optimizer is included in this control.
The container ID is
`db3462399ce45f60c1f4fd98dea76d7e24812511998fb12532f6e07b2adcb4e5`;
the monitor unit is `dafoam-baseline-audit-20261005T171953Z`.
All 2,482 source snapshot files and the transferred payload checksum passed
verification remotely; all 62 lightweight regression tests passed locally.
The earlier Gmsh container inspection was archived before reusing the audit
container name. The original optimization container and working case remain.
The new restartable candidate is
`stages/current_joint_run_20260901T091641Z/02_joint/remesh_validation/candidates/shape_baseline/`
inside that snappy snapshot: CAD, FFD and verified high-lift `case_state/`.
Local `logs/analysis/snappy_control_20261005/restart_checkpoint.json` records
the exact location and primary-field hashes. The original handoff bundle is
unchanged. Retain the remote snapshot: local analysis contains compact
evidence, not its runnable flow fields. Do not launch from the failed Gmsh
fields or promote CL=3.43762749.

Snappy probe CL=3.36565790, positive one-degree margin=0.02903525. Primary-only
recapture reproduced CL within 2.973e-5 of the strict value. The objective
adjoint converged in 188 GMRES iterations (PETSc reason 2), with 28 finite
gradient components. This verifies the configured restart/adjoint policy,
not independent derivative accuracy. Verified all 42 compact evidence files,
independently recomputed primal/capture acceptance, and checked the analyzer
against the prior Gmsh evidence. All 2,481 common source snapshot files match
except the three documentation files. All 62 regression tests and project
static/bundle checks passed: `logs/snappy_control_analysis_checks_20261005.log`.
Details are in findings section 13 and `logs/analysis/snappy_control_20261005/`.

```bash
python3 post/analyze_baseline_audit.py \
  --evidence logs/analysis/snappy_control_20261005/evidence \
  --output-dir logs/analysis/snappy_control_20261005
```

```bash
ssh jony3 'tail -n 40 /home/jony/dafoamRuns/multi-element-snappy-control-20261005T170812Z/logs/pipeline.log'
ssh jony3 'cat /home/jony/dafoamRuns/multi-element-snappy-control-20261005T170812Z/logs/resource_watchdog.json'
```

Historical audit snapshots, incident records and compact evidence remain at
the locations recorded in findings sections 10–13. They do not define the
active reference. No local CFD was launched.

## Current CL convergence policy

The user chose **CL-only computation convergence**: stable CL is sufficient
for this label, without requiring residual, continuity or adjoint checks.
Every report must explicitly state those checks' outcomes and that they are
not required for CL convergence. CD does not veto this label. This supersedes
the additional CL/CD-gate proposal in findings section 14.

`post/analyze_cl_convergence.py` implements the classification. Defaults use
eight printed CL samples, normalized range <=5e-4 and slope per printed sample
<=1e-4, divided by max(1, abs(mean(CL))). Require both primary and stall-probe
scenarios when the probe is enabled. Insufficient or nonfinite tails do not
pass; reaching iteration 4000 is unnecessary. `post/analyze_validation.py`
includes the independent `cl_only_convergence` verdict in new reports.
An example is: **CL-only converged; residual: not_converged; continuity:
failed; adjoint: not_run**, with each diagnostic marked non-required.

**October 7 implementation:** native CL stopping is now enabled by default
for validation, primary recapture and optimizer primal solves. The default
`PRIMAL_STOP_POLICY=residual_or_cl` allows either residual convergence or CL
statistics to terminate the native solve. CL uses relative standard deviation
<1e-4 and relative absolute slope <1e-7 per solver iteration (was 1e-6 in the
October 7 pilot) over the last 25%
of iterations, normalized by abs(mean(CL)). Warm solves require >100 iterations;
cold `run_model` initialization retains >1500. The window contains at least
eight actual iteration samples. These native statistics differ from the
eight-printed-sample diagnostic above; reports record which criterion passed.

**Decision (October 7, task 1.4):** production rule **(a)+(c)**, user-confirmed.
Angle-change solves (stall probe, primary recapture, adjoint probe, all
optimizer primals on the shared solver) stop on the 1e-7 residual only;
same-angle warm solves may stop on native CL with `PRIMAL_STOP_POLICY=
residual_or_cl`, `PRIMAL_CL_STD_TOL=1e-4`, `PRIMAL_CL_SLOPE_TOL=1e-7`,
`PRIMAL_CL_WINDOW_FRACTION=0.25`, `PRIMAL_CL_MIN_ITERS=100`. It preserves the
stall margin and recapture exactly, bounds high-lift CL error at ~2e-4 worst
case on this geometry, saves ~24 s per validation and nothing in
optimization. Implemented in task 1.5 (see below); not yet confirmed by CFD
(task 1.6); the October 5 control remains the reference. See findings section
18.

An iteration-limit stop or nonfinite CL is rejected even if the native solver
returns success. Native CL acceptance needs the explicit policy, the criterion
parsed from the solver's final statistics, the angle-change rule and any
enabled co-requirements, and a successful runtime guard for every required
scenario (a native stop that fails a co-requirement is rejected like an
iteration cap). `convergence_basis` is `residual` when every scenario ended on
residual, `cl_only` when all ended on CL and `mixed_residual_cl` otherwise;
reports list `scenario_terminating_criteria`, `scenario_co_requirements` and
`scenario_criterion_violations`. Reports without a runtime criterion keep their
historical interpretation. Full validation now accepts this native CL primal criterion, while
geometry, stall/separation, primary capture and adjoint qualification remain
separate. `adjoint_restart_verified` distinguishes an
adjoint-verified restart from a primary restart with the optional adjoint
skipped; skipped adjoints are now `not_run`, with `adjoint_succeeded=null`.
No log evidence means `not_checked`, rather than assuming a check was skipped.

Set `PRIMAL_STOP_POLICY=residual` for residual-only stopping or `legacy` for
the former cold/warm thresholds (the cold iteration-cap guard still applies).
The launcher forwards this choice and the four `PRIMAL_CL_*` controls in
`docs/MIGRATION.md`. Policy and per-solve records are in
`logs/primal_stopping_policy.json` and `logs/primal_stops.jsonl`; new model and
optimizer reports include the policy. No solver rebuild is needed.

All 103 unittest cases, static/lightweight checks and immutable-bundle
verification pass. Native and reverse-AD Cython APIs were checked in the saved
image on jony3 without solving CFD, under a 2 GiB/no-swap cap. Saved baseline
acceptance still matches and synthetic early CL stops are explicitly labelled
despite bad residual/continuity or skipped adjoints. See findings section 16
and `logs/cl_stopping_checks.log`, `logs/cl_stopping_source/` and
`logs/cl_stopping_examples/`. Actual stopping time, lift reproducibility and
adjoint behavior under the new policy have **not** been tested by a CFD run.

Initial reporting verification: all 80 unittest cases, other lightweight regression scripts, static checks
and the 2,334-file bundle verification passed. The saved snappy control is
CL-only converged, with its residual, continuity and adjoint diagnostics passed;
all 14 existing primal report fields still match (47 floating values within
the recorded comparison tolerance). No CFD was rerun. See findings section 15,
`logs/cl_only_checks.log`, `logs/cl_only_snappy_reference.json` and
`logs/cl_only_examples/verification.json`. The synthetic skipped-check example
is `logs/cl_only_examples/synthetic.json`; it is not a simulation result.

## Goal and current recommendation

Build a robust, reusable CAD -> mesh -> discrete-adjoint optimization ->
fresh-mesh validation tool for high sectional lift in air. The user wants
meaningful shape evolution, simultaneous shape/incidence/flap-position
optimization, repeated remeshing, and graphical diagnosis. Robust process
validation matters more than rescuing a single old optimum.

The active workflow uses **snappy for exploration and fresh-mesh validation**.
Its current reference is the October 5 fully validated CL=3.3946931488 control.
Continue from that identified primary checkpoint, retaining all cumulative
fairness and validation guards. CL stopping is now wired into the primal.
Before optimization, the next informative run is an unchanged-geometry snappy
control with the new stopping policy, compared against the October 5 residual
control. Topology-changing candidate behavior
and aerodynamic accuracy remain unverified. Do not begin another simulation
during result analysis.

Do not run a simulation merely because this handoff was opened. Inspect the
bundle, set up the new machine, agree on fresh validation versus continuation,
then launch one detached script and return control to the user.

## What actually happened most recently

1. The analytic snappy-origin lineage `analytic_joint_run_20260831T110554Z`
   reached restartable validated **CL = 3.3944291783**, cycle 5, iteration 3.
2. A continuation `current_joint_run_20260901T091641Z` started on September 1
   with 16 core-bound MPI ranks. Cycle 1 retained that baseline.
3. Cycle 2 completed three feasible accepted major points. Its last point was
   optimizer **CL = 3.4376274870**, evaluation 4. This was a planned
   `REMESH_MAX_MAJOR=3` checkpoint, **not a fresh-mesh accepted design**.
4. The old SIGUSR1 stop path made UNO process many deliberate evaluation
   errors, then PETSc reported SIGSEGV/MPI_ABORT (exit 59). The workflow
   erroneously treated this planned checkpoint as fatal.
5. The checkpoint contract was repaired: TERM/KILL verified optimizer MPI
   processes after committed history, recognize planned stops, preserve
   history, and allow interrupted-validation recovery. Unit/static checks
   passed. These changes have not yet completed an entire subsequent lineage.
6. Recovery was launched at `2026-09-01T11:36:30Z`. Its remaining candidate
   reports do **not** promote evaluation 4. Several interpolations show
   fresh-mesh CL around 3.21--3.25, negative stall slope, and failed strict
   convergence; separation fraction is generally well below its cap.
7. The saved container is now exited, **exit 255, not OOM**; Docker reports
   finish `2026-09-15T17:55:59Z`. The final saved OpenFOAM error says
   **no room on device / disk quota exhausted**, while trying to create
   processor time 4000. Treat the recovery as incomplete. No current
   `logs/validated_result.json` survived; root fields/CAD are not a restart
   certificate. The long elapsed Docker lifespan is not useful solver timing.

Evidence: `handoff/evidence/latest_recovery_pipeline.log`,
`handoff/evidence/stages/`, `handoff/evidence/incidents/`, and manifest state.

## Different results: do not mix them

| Result | Meaning | What is preserved |
| --- | --- | --- |
| CL 4.08329715, August 26 | Earlier snappy-era mapped high-lift branch passed the then-configured strict/stall/separation/adjoint checks. Repeated no-gain cycles were associated with remeshing/model mismatch, not proof of a physical maximum. | Reports, CAD, FFD and convergence summaries; original branch flow fields were previously cleaned and are **not** available for exact restart. |
| CL 3.39442918, August 31 / September 1 | Latest restartable branch, originating on a snappy mesh. Its cached mesh log runs blockMesh/snappyHexMesh and ends with 17,096 cells. | Runnable CAD/FFD/mesh/high_lift fields in `handoff/restart/latest_snappy/`. |
| CL 3.40430726, October 8 (continuation c1) | Fresh-mesh validated `interpolation_4_0.78125`, +0.0096 over the October 5 reference CL 3.39469315 (which stays the active reference). Same 17.08k snappy topology as the reference; neighbours on other snappy topologies validate lower. | Remote candidate on jony3: CAD/FFD/mesh/high_lift `case_state` with hashes in `logs/analysis/joint_continuation_c1_20261008/candidate_checkpoint.json`; not promoted. |
| CL 3.29774548, August 30 | Distinct, explicitly Gmsh body-fitted validated checkpoint (`interpolation_1_0.25`). | Runnable CAD/FFD/mesh/high_lift fields and mesh quality/preview in `handoff/restart/body_fitted_20260830/`. |

The hybrid recovery reused the 3.39443 snappy-origin baseline. A label such as
`mesh_backend=body_fitted_full_quad` in the reuse decision does not establish
the cached mesh's origin. Check cached mesh topology/source log, not only the
requested validation backend. Newly generated body-fitted candidates cannot
be compared to a snappy baseline as if their discrete lift models were equal.
This is a newly identified migration finding, **not fixed by this packaging**.

## Quick start on the new computer

```bash
git clone --branch codex/two-element-maxlift-handoff-20260918 \
  git@github.com:benoitpaillard/dafoamCases.git
cd dafoamCases/codex
python3 post/restore_handoff.py              # verifies and describes; no restore
```

Then follow `docs/MIGRATION.md` to load/rebuild the custom Docker image and
install host dashboard dependencies. `migration/check_project.sh` runs all
lightweight checks without CFD.

Future independent runs and continuations must use snappy for exploration,
validation and recovery. Prepare a bounded isolated run on jony3 from the
explicitly selected checkpoint; older hybrid launch examples are retired from
the current plan.

For an explicitly chosen continuation of the older portable snappy branch
(CL=3.39442918; the newer control fields are on jony3):

```bash
python3 post/restore_handoff.py --checkpoint latest_snappy --restore
DAFOAM_IMAGE=dafoam/opt-packages:v5.1.0-geograd-stallguard-gmsh \
DAFOAM_MEMORY_LIMIT=48g DAFOAM_MEMORY_SWAP_LIMIT=48g \
N_PROCS=16 MPI_BIND_TO_CORES=1 MESH_BACKEND=snappy \
EXPLORATION_MESH_BACKEND=snappy VALIDATION_MESH_BACKEND=snappy \
REMESH_MAX_MAJOR=3 ./launch.sh joint-remesh-continue
```

16 ranks is the old machine's selected count, not a universal optimum; reduce
it if the new machine has fewer physical cores. Rebenchmark later. These
commands require a separately prepared detached resource monitor, as described
in `docs/MIGRATION.md`; run only one solver job at a time.

## Files to read and entry points

- `docs/FINDINGS_AND_DECISIONS.md`: physical model, constraints, decisions,
  failures, result history, and prioritized next work.
- `docs/MIGRATION.md`: Docker transfer/build, restore/recovery, dashboard,
  reproducibility and storage requirements.
- `handoff/manifest.json`: selected checkpoints, latest failure, provenance,
  file sizes and SHA-256 checksums. It deliberately excludes itself.
- `handoff/environment.json`: actual solver/host versions, repository commits,
  dirty solver source list, image identity; no credentials or full environment.
- `runScript.py`: DAFoam v5.1/MPhys model, UNO, Cython contiguous-array adapter,
  geometry constraints, stall probe, and primal settings.
- `iterative_joint_workflow.sh`: simultaneous optimization, local trust-window
  adaptation, cycle checkpointing, remeshing, validation and stopping criteria.
- `robust_validation_workflow.sh`: branch mapping, two-tier screening,
  backtracking/fairness recovery, primary field recapture, objective adjoint.
- `post/workflow_steps.py`: the Python steps both workflow scripts call (task
  4.3; module map in `README.md`, byte-equality harness in
  `post/test_workflow_steps.py`).
- `post/validation_recovery.py`, `post/model_agreement.py`,
  `post/analyze_validation.py`: policy details and tests.
- `mesh/structured/README.md`: honest mesh topology description and prototype
  history. It is **two structured O-grids + unstructured quad core**, not a
  globally structured conformal multi-block C-grid/wake topology.
- `post/refresh_dashboard.sh`, `launch_dashboard.sh`: graphical lift,
  constraints, shape, remesh, FFD, accepted-U and mesh galleries.

## Suggested first task for the next Codex session

> Read AGENTS.md and the handoff docs. Verify the bundle and installed image.
> Snappy is the user-selected reference for all future exploration and
> validation. Read findings sections 13–19 and use the validated
> CL=3.3946931488 primary checkpoint on jony3. Native residual-or-CL stopping
> is now enabled, with explicit residual/continuity/adjoint outcomes. No CFD
> has tested the new policy yet; an unchanged-geometry snappy pilot should
> precede the short joint optimization continuation. Do not revalidate history
> or promote optimizer CL=3.437627; CL=4.08 cannot be resumed
> without its missing fields. Keep branch, cumulative geometry limits and
> resource bounds fixed. If a subsequent run is authorized, prepare/start its
> detached script, verify the monitor and return control to the user.

The Git package contains the surviving work, evidence and conclusions, not a
verbatim chat transcript or CFD fields deleted in previous storage cleanup.
