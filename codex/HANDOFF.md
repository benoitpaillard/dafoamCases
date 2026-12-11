# Start here: two-element maximum-lift tool

## December 11, 2026 — +2 check finished: the tool passes the agreed criterion; flap cap is the weak point

- Both Mantle +2 sweeps completed on December 10 (about 10 h each). Summary
  (`studies/cfd_validity/summarize_cf_tool_result.py`; figure
  `studies/cfd_validity/figures/cf_tool_polars_20261209.png`; local data
  `results/cf_margin_20261208/chain/plus2/`, `tool_polars_summary.json`):

  | Mesh | Shape | Design point | CL at design | Max CL | Incidence of max | Margin |
  |---|---|---:|---:|---:|---:|---:|
  | +1 | baseline | 10.5° | 3.1489 | 3.1516 | 11.0° | 0.5° |
  | +1 | optimized | 11.37° | 3.3364 | 3.3391 | 11.87° | 0.5° |
  | +2 | baseline | 10.5° | 3.2278 | 3.2777 | 12.5° | 2.0° |
  | +2 | optimized | 11.35° | 3.3623 | 3.4295 | 13.35° | 2.0° |

- **Verdict by the criterion fixed in advance:** higher maximum CL on both
  meshes (+0.187 / +5.9 % on +1, +0.152 / +4.6 % on +2) and the same
  design-point margin as the baseline on each mesh. The adjoint-driven stall
  constraint did its job on this case.
- **Reservation, flap:** on +2 at the design point the optimized flap reads a
  Cf margin of 0.31 (cap 0.118, calibrated on +1) with 21 % reversed-shear
  area, against 7 % for the baseline at 10.5°. The flap cap was an assumption
  (same value as the main element) and does not transfer to the finer mesh.
- Incidence steps: 0.25° on +1, 0.5° on +2. The last optimized +2 point
  (14.35°) hit the 12000 cap with CL oscillating 3.36–3.47: not converged,
  past the maximum.
- Not done: the single snappy cross-check; a flap-specific cap; a second
  round re-centred on this design; 3-D walls. One geometry, one optimization,
  steady RANS; no global-maximum claim.

## December 9, 2026, 18:40 Paris — optimization stopped on user decision; Mantle +2 check RUNNING

- **User decision:** stop the optimization now, do the +2 check, and make
  every future optimization stop itself on lift convergence ("this should not
  keep running for 6 iterations without improvement").
- **Optimization stopped cleanly** at 17:37 UTC (SIGUSR1, exit 0) after 16
  evaluations / 10 optimizer iterations. Final best feasible design
  (`best.json`, evaluation 15): **CL 3.33651 at 11.353°**, +0.1876 over the
  3.14890 start; both Cf margins at the 0.11836 cap. It is essentially
  evaluation 9 (CL 3.33640 at 11.370°), whose +1 polar already exists
  (maximum CL 3.3391 at 11.87°, 0.5° margin); that polar was not rerun. The
  armed validation driver was stopped for that reason.
- **Stagnation stop for future runs:** `post/watch_lift_convergence.py` gained
  `--stagnation-evaluations N` (stop when the best feasible lift has not
  improved by more than `--improvement-tol` over N distinct evaluations,
  accepted or rejected; duplicates of one design count once; nothing stops
  before a feasible point exists). `studies/cfd_validity/cf_opt_job.sh` now
  runs it with N = 6, improvement 5e-4, feasibility 2e-3, terminating the MPI
  job at the committed history (`opt/status.json` = `stopped_no_improvement`).
  On this run's history it would have stopped after evaluation 12. Rule added
  to `AGENTS.md`. Tests: 6 in `post/test_watch_lift_convergence.py`.
- **Mantle +2 check launched 17:38 UTC**
  (`studies/cfd_validity/launch_cf_plus2_check.py`, record
  `results/cf_margin_20261208/chain/plus2_launch.json`): mesh
  `m_d100_p2_g0.20` (173,375 cells, same CAD), optimized shape obtained by the
  same FFD/IDWarp deformation. One upward incidence sweep per shape, cold
  start at the first incidence then each from the previous one:
  baseline 10.5 to 13.5° (step 0.5°) in `codex-cf-plus2-base-20261209t173831z`,
  optimized 10.85 to 14.35° in `codex-cf-plus2-opt-20261209t173831z`.
  Residual target 1e-7, iteration cap 12000 per incidence, both Cf margins
  recorded. Both started iterating (about 0.5 s per iteration).
  - Status: `ssh jony3 'for s in base opt; do cat /home/jony/dafoamRuns/codex_cf_chain_20261208T180001Z/plus2/$s/status.json /home/jony/dafoamRuns/codex_cf_chain_20261208T180001Z/plus2/$s/pilot.log; done'`
  - Results: `plus2/<base|opt>/results/<shape>_sweep/derivative.json` (one leg
    per incidence). The runner marks the process `failed` if any incidence
    lacks a residual stop at 1e-7 or does not converge; the legs before it
    are still valid data. A capped or failed incidence is not a physical
    stall label by itself.
  - Reading: the tool passes the mesh check if the optimized shape has a
    higher maximum CL than the baseline on +2 as well, with a design-point
    margin no smaller than the baseline's on that mesh.
- Still not done: the single snappy cross-check.

## December 9, 2026, 18:20 Paris — interim polar of the optimized shape: gain and margin hold on +1

- A polar of the best feasible design so far (evaluation 9) ran in the second
  slot (`studies/cfd_validity/launch_cf_interim_polar.py`; remote
  `optpolar_interim_20261209T150026Z/`, local copy
  `results/cf_margin_20261208/chain/optpolar_interim/`). Nine incidences, each
  from the baseline seed, residual 1e-8, all converged.
- **Maximum CL 3.3391 at 11.87°** against 3.1517 at 11.0° for the baseline on
  the same mesh (+0.187, +5.9 %). **The design point (11.37°, CL 3.3364) is
  0.5° before the optimized shape's maximum**, the same margin as the baseline
  (10.5° vs 11.0°) that was used to set the cap. Incidence step 0.25°.
- From the baseline seed the design point gives CL 3.33636 against 3.33640 in
  the optimization: the result does not depend on the optimizer's path.
- Below the design incidence the flap sensor exceeds its cap (0.19 at 10.37°):
  the cap holds at the design point only.
- Table in the report (section on the optimization). Scope: one geometry, one
  mesh level, steady RANS, interim design. **Not done:** Mantle +2 check,
  snappy cross-check.
- At 17:20 UTC the optimization was still at iteration 9, rejecting trial
  steps with a shrinking trust radius (CL flat at 3.336, design on its window
  bounds). It runs until 30 iterations or 72 h unless stopped; a clean stop is
  SIGUSR1 to the solver processes inside the container. The armed validation
  step then reruns the polar on the final best design.

## December 9, 2026, 15:50 Paris — optimization at iteration 9 of 30; validation polar armed

- **Interim optimization state (14:46 UTC, not a result):** 11 evaluations,
  9 optimizer iterations, about 33 minutes each. Best feasible so far
  (evaluation 9): **CL 3.3364 at 11.37°** against 3.1489 at the start (+0.1875,
  +6.0 %), `mainCfMargin` 0.11855 and `flapCfMargin` 0.11816 (cap 0.11836;
  worst scaled violation 1.6e-3). CL has been flat since iteration 4.
- **The design sits on its window bounds:** flap rotation +3.0°, flap
  translation (+3 mm, −3 mm), seven of 14 main control points at ±9 mm and six
  of 10 flap control points at ±6 mm. Further gain needs a wider window or a
  re-centred second round; this run cannot show it.
- **Validation step armed** (`studies/cfd_validity/arm_cf_validation.py`,
  `driver_v4.sh`): when the optimization container exits, `cf_opt_best.py`
  selects the largest-CL evaluation whose every constraint holds within 2e-3
  (scaled) from `OptView.hst`, writes `best.json`, and a polar of that shape
  runs in `codex-cf-optpolar-20261208t180001z`: nine incidences from −1° to
  +1.5° around its design incidence, each from the baseline seed, residual
  1e-8, as the baseline calibration polar. Results in `optpolar/results/`;
  status in `validation_status.json` (`waiting_for_optimization`,
  `best_design`, `optimum_polar`, `finished`, or `stopped_…`).
  - Status: `ssh jony3 'cat /home/jony/dafoamRuns/codex_cf_chain_20261208T180001Z/validation_status.json; cat /home/jony/dafoamRuns/codex_cf_chain_20261208T180001Z/optpolar/pilot.log'`
- **Still not prepared:** the Mantle +2 check (needs +2 meshes of the baseline
  and of the optimized shape) and the single snappy cross-check.
- History scaling, for whoever reads `OptView.hst`: values are driver-scaled
  (incidence ×0.2, flap rotation ×0.2, translation ×100, main ×20, flap ×30,
  objective −CL, Cf margins divided by the cap).

## December 9, 2026, 10:46 Paris — pilot done, go, optimization RUNNING

- **Pilot completed** (28 processes, 30 primals, four converged adjoints) at
  02:05 UTC. Both Cf-margin adjoint gradients agree with central differences
  within 0.4 % at the smallest step wherever the sensitivity is material
  (main shape, incidence, and for the flap both of its motions). Full table:
  [report, section C03](studies/cfd_validity/CF_MARGIN_AND_H_20261208.md).
  The 5 % contract labels are mostly `inconclusive` for formal reasons (no
  truncation estimate at the smallest step, Taylor band), not disagreement.
- **The go rule first returned no-go** on one row: main-element Cf margin
  along flap y-translation (FD 0.0945 / 0.160 / 0.297 per metre at 0.125 /
  0.25 / 0.5 mm against an adjoint of 0.0696; error falling as h²; Richardson
  0.0727). The rule was not overridden: four legs at 0.0625 and 0.03125 mm
  were added (`studies/cfd_validity/extend_cf_pilot.py`, expectation written
  first). Result: **0.0728 at 0.0625 mm (4.4 % from the adjoint)**; 0.033 at
  0.03125 mm, noise-dominated (the second expectation, 0.071, was not met;
  the x0-return noise estimate of 2.3e-7 probably understates leg-to-leg
  scatter). With the unchanged rule the decision is go. That sensitivity is
  tiny anyway (2e-4 over the whole ±3 mm window, 0.2 % of the cap).
- **Calibration polar** (seven incidences, 1e-8): largest CL 3.15165 at 11.0°;
  cap = sensor value at 10.5° = **0.11836** on both elements. The 10.5° base
  state therefore starts exactly on the main-element constraint.
- **Optimization started 09:46 UTC** in `codex-cf-opt-20261208t180001z`
  (32 GiB): maximize CL, incidence free, `mainCfMargin` and `flapCfMargin`
  ≤ 0.11836, residual 1e-10, iteration cap 12000, 30 optimizer iterations or
  72 h. Case: `/home/jony/dafoamRuns/codex_cf_chain_20261208T180001Z/opt/case/`
  (`OptView.hst`, `opt_Uno.txt`, `logs/run_driver.log`,
  `logs/optimizer_settings.json`); `opt/status.json` and `opt/exit.json`.
  - Status: `ssh jony3 'cat /home/jony/dafoamRuns/codex_cf_chain_20261208T180001Z/status.json /home/jony/dafoamRuns/codex_cf_chain_20261208T180001Z/opt/status.json; tail -20 /home/jony/dafoamRuns/codex_cf_chain_20261208T180001Z/opt/case/opt_Uno.txt'`
  - The optimization path had only a model-construction check before this
    run; its first iterations are the real test.
  - First iteration confirmed at 10:10 UTC: initial point CL 3.148903; three
    adjoints converged (CL 578, mainCfMargin 586, flapCfMargin 593 GMRES
    iterations; nonOrtho trivial); first trial step solved to 1e-10 with
    CL 3.2035 at 10.255°, main Cf margin 0.090 (below the cap) and flap Cf
    margin 0.173 (above the 0.118 cap, so that trial is infeasible on the
    flap and the optimizer has to pull back). 17 of 32 GiB in use. This shows
    the loop runs end to end; it is not an optimization result.
- **Observation to keep in mind:** along incidence the central differences of
  CL at 10.5° are −0.0087 / −0.0048 / +0.0020 per degree for 0.05 / 0.1 / 0.2°
  while the polar rises towards 11°: CL ripples at the tenth-of-a-degree
  scale with an amplitude near 1e-3. The objective is noisy at that level;
  the two Cf constraints are not.
- **Next (not prepared):** export the best feasible design, then polars of
  baseline and optimum on Mantle +1 and +2. One fallback only if margin was
  lost (same sensor at +0.5°).
- Local copies: `results/cf_margin_20261208/pilot/` (results, `analysis.json`),
  `chain/remote/` (polar results, decisions), `chain/caps_preview.json`.

## December 9, 2026, 00:20 Paris — pilot adjoint OOM at 16 GiB; restarted with 32 GiB, chain re-armed

- The pilot stopped at 20:40 UTC on December 8: base and both noise processes
  completed, then the adjoint task was killed by the 16 GiB container limit
  (`OOMKilled=true`, exit 137) while forming the mesh-coordinate product,
  after the first adjoint solve had converged (586 GMRES iterations). This is
  an infrastructure failure, not a physical or gradient result.
- The first chain driver then stopped with a misleading `stopped_no_go`: its
  analysis script crashed on a path default (fixed in
  `studies/cfd_validity/cf_pilot_analysis.py`). No decision had been taken.
- Restart at 23:20 UTC (`studies/cfd_validity/rearm_cf_tool_chain.py`, record
  `results/cf_margin_20261208/chain/rearm.json`): pilot container limit raised
  to **32 GiB** (deviation from the brief's 16 GiB) and restarted with the same
  frozen plan; completed processes are skipped, the failed attempt is kept as
  `results/adjoint.attempt_20261208T232000Z`. The 24 h pilot deadline still
  counts from 17:30 UTC on December 8.
- The baseline calibration polar now runs in parallel in the second slot
  (`codex-cf-polar-20261208t180001z`, primal only, 16 GiB): it does not depend
  on the pilot verdict. NLR +2 / 14.1° had finished, so both slots were free.
- Driver v2 (`driver_v2.sh` in the chain root): pilot verdict, wait for the
  polar, caps, then the optimization with a 32 GiB limit. New terminal state
  `stopped_analysis_failed` (distinct from a no-go). Status commands unchanged.
- Measured cost: the 1e-10 solves took 29 to 45 minutes each (noise
  processes 5360 s and 3429 s for two solves), not the 14 minutes estimated.
  The 24 remaining finite-difference legs may not all fit before the pilot
  deadline; the go rule uses the directions that were run.
- **Amendment before the optimization starts (user, December 9: long
  convergence is acceptable if it secures the adjoint and the optimizer's
  choices):** the optimization now solves to **1e-10**, the tolerance at which
  the pilot verifies the gradients (was 1e-8), with an iteration cap of 12000
  (was 8000) and a 72 h limit (was 48 h). The driver was replaced at 23:30 UTC
  (`rearm_cf_tool_chain.py --driver-only`, record `rearm_driver_only.json`);
  `cf_chain_plan.json` carries the amendment. The calibration polar, already
  running, stays at 1e-8 / 8000: the caps are working values.
- **Adjoint task confirmed under 32 GiB (00:04 UTC, December 9):** completed in
  2627 s, four adjoint solves converged (586 / 593 / 587 / 558 GMRES
  iterations, PETSc reason 2), no OOM. The finite-difference legs have
  started. The polar had five of seven incidences done (about 7 min each at
  1e-8). This confirms the restart, not a gradient verdict.
- NLR +2 / 14.1° result (not yet analysed): cap of 30000 iterations reached,
  source label `not_converged`, CL between 0.15 and 2.98 over the last window.
  A cap or non-convergence is not a physical stall label.

## December 8, 2026, 19:01 Paris — finite plan agreed; optimization chain armed behind the pilot

User decisions: the goal is a working tool (stall constraint with an efficient
adjoint, multi-element high lift near maximum lift), not open-ended
qualification. **Mantle with fixed connectivity is the working mesh**, +2 the
check, snappy one final cross-check. The gradient pilot is the last gate
before an optimization; the physical check moves to the polars of the
optimized shape.

- **Go rule (frozen before any pilot derivative was seen):** no-go only if the
  main-element Cf-margin gradient has a wrong sign or is off by more than 20 %
  at every resolved step in a direction that was run. The 5 % contract status
  is still reported.
- **Caps:** main cap = baseline sensor value 0.5° before the incidence of its
  largest converged CL, from a 7-point baseline polar on the same mesh
  (10 to 12°, each from the 10.5° seed, residual 1e-8, iteration cap 8000).
  The flap cannot be calibrated by an incidence polar (its sensor decreases
  with incidence): it gets the same value. Both are working values.
- **Optimization:** `run_driver`, Uno, 30 iterations or 48 h; maximize CL with
  incidence, flap position and both shapes free; `mainCfMargin` and
  `flapCfMargin` below the caps plus the existing geometric constraints;
  witnesses recorded without adjoint. Window: ±1.5°, ±3° flap rotation,
  ±3 mm flap translation, ±9 mm main and ±6 mm flap control points (three
  times the documented per-remesh windows; not separately verified, a
  mesh-quality failure rejects the step). 8 CPUs / 16 GiB.
- **Chain armed on jony3**, root `/home/jony/dafoamRuns/codex_cf_chain_20261208T180001Z/`:
  a detached host driver waits for the pilot container, applies the go rule,
  runs the calibration polar (`codex-cf-polar-20261208t180001z`), computes
  `caps.json`, then starts the optimization (`codex-cf-opt-20261208t180001z`).
  One container at a time, never more than one other codex container. A
  one-CPU model-construction check of the optimization problem passed.
  - Status: `ssh jony3 'cat /home/jony/dafoamRuns/codex_cf_chain_20261208T180001Z/status.json; tail -20 /home/jony/dafoamRuns/codex_cf_chain_20261208T180001Z/chain.log'`
  - Stages: `waiting_for_pilot`, `pilot_decision`, `calibration_polar`,
    `optimization`, then `finished`; or `stopped_no_go` / `stopped_no_caps`.
  - Files: `pilot_decision.json`, `pilot_analysis.json`, `polar/results/`,
    `caps.json`, `opt/case/` (`OptView.hst`, `opt_Uno.txt`, `logs/run_driver.log`),
    `opt/exit.json`.
  - To cancel before it proceeds: `ssh jony3 'pkill -f "driver.sh /home/jony/dafoamRuns/codex_cf_chain_20261208T180001Z"'`.
  - Do not `docker start` the pilot container while the chain is armed: the
    driver would consider the pilot finished at its next exit.
- **After the optimization (not prepared yet):** export the best feasible
  design, then polars of baseline and optimum on Mantle +1 and +2. The tool
  works if the optimum has a higher CLmax on both meshes and stalls no
  earlier relative to its design point. One fallback only if margin was lost:
  add the same sensor at +0.5° and rerun once.
- Not covered: 3-D walls (the tangent projection refuses non-extruded
  walls), calibrated flap limit, CL adjoint qualification (5 % shape bias
  accepted as a known risk).
- Code: `runScript.py` (`ENABLE_CF_MARGIN_CONSTRAINT`, `CF_MARGIN_MAIN_CAP`,
  `CF_MARGIN_FLAP_CAP`, `ENABLE_SEPARATION_OPT_CONSTRAINT`,
  `DERIVATIVE_TOTALS_OF`); `studies/cfd_validity/`: `cf_chain_plan.json`,
  `cf_polar_plan.json`, `make_cf_chain_plan.py`, `cf_caps_from_polar.py`,
  `cf_opt_job.sh`, `launch_cf_tool_chain.py`, `cf_pilot_analysis.py`
  (`tool_decision`). 20 offline tests pass (`post/test_cf_margin.py`).

## December 8, 2026 — Cf-margin lot: offline stages done, image built, gradient pilot running

Work launched from [the Cf-margin and H brief](docs/BRIEF_20261208_CF_MARGIN_AND_OFFLINE_H.md).
Full results: [report](studies/cfd_validity/CF_MARGIN_AND_H_20261208.md).
No optimization was run. The offline stages, the build and the frozen
comparison used no primal or adjoint; the gradient pilot (last bullet) does.
The NLR +2 / 14.1° restart and wingopt were not touched.

- **C01 passed.** 23 incompressible saved states (299 files, hashed) compared
  offline. On NLR7301 +1 / linearUpwindV the current sensor stays at
  0.003–0.006 until stall; the candidate (tangential Cf, threshold 1e-3,
  width 3e-4, suction mask, no chordwise window) reads 0.0024 / 0.045 / 0.118 /
  0.171 at 6 / 10 / 12 / 13.1°. The signal sits on the aft suction side, not in
  masked or saturated faces. Chordwise windows only change the denominator and
  are not retained. No cap is proposed: the last converged state before lift
  loss reads 0.09 (LUST), 0.17 (linearUpwindV) or 0.29 (cubic).
- **H01 consistent.** Aft-main shape factor rises 1.70 → 2.49 (NLR +1) and is
  2.42 / 2.62 on the codex captures at 10 / 10.5°. Cf = 1e-3 corresponds to
  H ≈ 2.0–2.1 on every family. H is not usable on the flap (under-resolved or
  merged with the main wake).
- **C02 code.** `DAFunctionWallShearStressSoftplus` gained `measureMode=cfMargin`,
  `directionMode=geometricTangent` and `chordwiseMask=smoothWindow`; absent
  options keep the previous computation. `runScript.py`: optional responses
  `mainCfMargin` / `flapCfMargin` (`ENABLE_CF_MARGIN_RESPONSE=1`, threshold and
  width mandatory) and a `function_values` task (functions on the state read
  from disk, original and ADR libraries, no primal).
- **New image, reference tag untouched:**
  `dafoam/opt-packages:v5.1.0-geograd-stallguard-gmsh-cfmargin-20261208`,
  id `sha256:58f9c4090743f977f0d77ce6de05af6fb21675e226fbbb885f4890b2354789db`,
  parent `9ad739b9ae4c…`. Built in a limited container (8 CPUs, 16 GiB, 4 jobs)
  and committed after verification; original and ADR libraries rebuilt, ADF
  not rebuilt (it never carried this function). Evidence on jony3:
  `/home/jony/dafoamRuns/codex_cf_margin_build_20261208T150205Z/`.
- **Frozen-field comparison (no primal), tolerance `max(1e-8, 1e-6*|ref|)`.**
  Old vs new image on legacy options: 12 values bit-identical. Original vs
  ADR library: 144 identical. New C++ `cfMargin` vs offline reference: 16
  values, max error 6.2e-9. Zero-threshold limit equals the witness exactly.
  8-rank frozen values reproduce the primal record (witnesses within 2e-12 at
  10°, 5e-9 at 10.5°). **The 1-rank vs 8-rank check fails (22 of 40), identically
  in the old image:** 1-rank CL 3.146784 vs 3.147266 at 10°. An offline force
  recomputation from the files gives 3.147266020, so the serial frozen
  evaluation is the outlier; cause not established (about 40 % of the viscous
  lift, pointing at wall `nut` values after initialisation). Use
  `function_values` on 8 ranks only until explained. Remote root
  `/home/jony/dafoamRuns/codex_cf_equivalence_20261208T152106Z/`; the earlier
  `…T150843Z` attempt lacked the boundary-condition update and is not used.
- **Tests.** 15 new offline tests pass (`post/test_cf_margin.py`); 37 of 39 test
  scripts pass individually. `migration/check_project.sh` still stops on the
  known missing FFD fixtures (`test_apply_ffd_perturbation.py`,
  `test_workflow_steps.py`); not repaired here. Handoff manifest: 2334 files.
- **C03 gradient pilot LAUNCHED, 18:30 Paris (17:30 UTC).** User choices: base
  state 10.5°, converged base fields as the seed of every process, pilot caps
  0.12 (main) / 0.04 (flap) as hypotheses. Frozen plan
  `studies/cfd_validity/cf_pilot_plan.json` (28 processes, 30 primals, four
  adjoint right-hand sides: `mainCfMargin`, `flapCfMargin`, `mainSeparation`,
  `flapSeparation`; CL measured, its adjoint not computed). Directions main10
  (0.75/1.5/3 mm), AOA (0.05/0.1/0.2°), flapRotation (0.0625/0.125/0.25°),
  flapTranslation y (0.125/0.25/0.5 mm). Residual 1e-10, cap 24000, 4 h per
  solve, GMRES 1e-8, 24 h global deadline, 8 CPUs / 16 GiB / no swap.
  Container `codex-cf-pilot-20261208t172952z`, root
  `/home/jony/dafoamRuns/codex_cf_pilot_20261208T172952Z/`. Phase 2 (AOA and
  the two flap motions) starts only if the base, noise and adjoint processes
  completed and `mainCfMargin` along main10 shows no clear disagreement.
  - Status: `ssh jony3 'cat /home/jony/dafoamRuns/codex_cf_pilot_20261208T172952Z/status.json; cat /home/jony/dafoamRuns/codex_cf_pilot_20261208T172952Z/pilot.log'`
  - Per process: `results/<job>/record.json`, `derivative.json`, `run.log.gz`,
    `final_fields.tar.gz`; `results/continuation.json` after phase 1.
  - Terminal states in `status.json`: `completed`, `stopped_before_phase2`,
    `stopped_critical_job_failed`, `deadline_reached`. A timeout or OOM is a
    budget/infrastructure failure, not a physical conclusion.
  - Resume after inspection: `ssh jony3 'docker start codex-cf-pilot-20261208t172952z'`
    skips completed processes with the same plan hash, keeps failed attempts
    aside, and does not extend the 24 h deadline (counted from the first start).
  - Afterwards: copy `results/` and run
    `python3 studies/cfd_validity/cf_pilot_analysis.py --plan studies/cfd_validity/cf_pilot_plan.json --results <copy> --output <copy>/analysis.json`.
  - Known risk: the adjoint runs under the brief's 16 GiB limit, while earlier
    pilots had 24 GiB.
  - Start confirmed at 17:39 UTC: process `base` completed in 534 s with a
    residual stop at 9.994e-11 (CL 3.14890309, `mainCfMargin` 0.11836201,
    `flapCfMargin` 0.02416220, witnesses 0.03706425 / 0.00240539); the first
    noise process was running, 2 GiB of 16 GiB in use. This confirms the
    launch only, not a result.
  - Nothing collects or analyses the results automatically.
- Reproduce / inspect: commands at the end of the report. Local outputs under
  `studies/cfd_validity/results/cf_margin_20261208/` (git-ignored).

## December 8, 2026 — Cf-margin / offline H brief prepared

Read [the Cf-margin and H brief](docs/BRIEF_20261208_CF_MARGIN_AND_OFFLINE_H.md)
for the proposed optional C++ sensor, offline comparison, isolated primal/AD
rebuild and bounded gradient pilot. It supersedes the earlier no-rebuild
restriction for this work while preserving the legacy sensor and defaults.
The reported Cf trend still needs reproduction. Work can proceed before
14.1° finishes; final calibration needs the +2 result assessed.
This handoff records preparation only: no new build, pilot or sensor change
was performed. Initial pilot budget: one state, four directions, at most
30 primals/four adjoint right-hand sides, with an independent 24 h deadline.
H extraction needs saved volume fields; missing fields do not trigger CFD.

## December 8, 2026, 15:00 Paris — NLR +2 / 14.1° resumed

- Explicit user request: restart 14.1°. Launched **one MPI-8 job**, Docker
  quota 8 CPUs, memory 16 GiB/no swap, pinned image `9ad739b9ae4c…`.
  Container `codex-nlr-resume-20261208t141000z`; actual start recorded in
  `launch.json` (the directory suffix is an identifier, not the actual start time).
- Remote root `/home/jony/dafoamRuns/codex_nlr_resume_20261208T141000Z/`.
  The original stopped case remains intact. All 40 recorded checkpoint hashes
  verified before/after copying; the full copied input has its own manifest.
  Confirmed advancing from 1790 to 1799, eight native `simpleFoam` ranks.
- Same NLR7301 Mantle +2 mesh, linearUpwindV, standard SA and original cold
  branch resumed from 1790. CL-only stopping uses the archived `cfdv.py`,
  trailing 500 iterations, checks at 2000, 4000, …, absolute cap **30000**.
  Residuals/continuity are logged; no adjoint or full-validation claim.
- New restart tools: `studies/cfd_validity/nlr7301/launch_resume_nlr.py` and
  `resume_nlr.py`. The worker retains decomposed fields and reconstructs the
  final state; Cp extraction and scientific interpretation remain follow-up work.
  Syntax and lightweight restart/checkpoint checks passed. Historical handoff
  manifest: 2334 files verified. No LUST queue restarted; wingopt untouched.
- Inspect: `ssh jony3 'cat /home/jony/dafoamRuns/codex_nlr_resume_20261208T141000Z/status.json'`.
  Solver log: `case/logs/resume_solver.log`; final output: `case/result.json`.
  After investigating any failure, resume the same preserved job with
  `ssh jony3 'docker start codex-nlr-resume-20261208t141000z'`.
  Local launch evidence: `studies/cfd_validity/results/stall_20261208/nlr_14p1_resume/`.
- The separate 10.5° guard capture completed at 14:51 Paris; its fields and
  comparison still need retrieval/review. Only NLR restart and wingopt are active.

## December 8, 2026 — NLR7301 resource limit (user request)

- User requested stopping the running NLR7301 +2/14.1°/linearUpwindV case
  and limiting that campaign to **two concurrent MPI jobs of eight ranks each**.
- Applied on jony3 to `codex-nlr7301`: xargs received SIGUSR2 **once**, reducing
  its live limit from 3 to 2; Docker CPU quota is now 16. The original process
  command line still displays `-P 3`; do not send the signal again by mistake.
- 14.1° stopped cleanly through OpenFOAM `stopAt writeNow`, at iteration 1790.
  All eight decomposed states, including wallShearStress, remain in
  `/home/jony/dafoamRuns/codex_nlr7301_20261207T205116Z/cases_nlr/nlr_nlr_m_d100_p2_g0.20_a14.1_luv/`.
  `user_stop.json` blocks automatic reruns/cleanup. It is a resource stop,
  not a convergence or physical-stall result. Explicit restart preparation
  is needed to resume it; do not run the old destructive case initializer.
- 10° and 13.1° finished at 8000/10000 iterations, CL mean 2.78751797/3.05244800,
  source CL label `converged`. Cp postprocessing failed on filename discovery;
  raw Cp and reconstructed solution fields exist. This is not adjoint qualification.
- **Correction after completion:** killing the stopped case's supervisor caused
  xargs to end the pending queue after the two active cases completed. The four
  +2/LUST cases did **not** run. The NLR container exited 0 at 11:26 UTC. No
  automatic restart is planned. For future live cancellation, avoid killing an
  xargs child if the pending queue must survive; have the worker exit normally.
  Other campaigns were untouched. The two-slot limit remains in the scripts.
- Local and remote NLR scripts retain the 2×8 limit and respect the stop marker.
  Evidence: `studies/cfd_validity/results/stall_20261208/nlr_resource_change.json`;
  remote `logs/resource_change_20261208.json`, including 40 checkpoint-field
  SHA-256 hashes, process verification and backed-up scripts. Shell syntax passes.

## December 8, 2026 — stall-constraint work authorized and started

Read [the execution brief](docs/BRIEF_20261208_STALL_CONSTRAINT_EXECUTION.md)
before continuing this work. The user authorized reclassification, offline
wall-field audit, preliminary calibration, then a gated guard/gradient pilot.
No shape optimization is authorized by this campaign.

- 20 pilot cases / 170 files collected read-only from jony3 with SHA-256 checks.
- 40 numerical comparisons reclassified with truncation and Taylor tests:
  [results](studies/cfd_validity/STALL_RECLASSIFICATION_20261208.md).
  CL remains unqualified; several separation components fail or are inconclusive.
  The historical pilot paths do not satisfy the full T07 experiment contract.
- The old brief and CFD conclusions have been corrected. The limiter remains
  a hypothesis; CD does not establish CL partial correctness.
- S02 audit **finished**, exit 0: 138 cases, 27 extracted states, 106 missing
  wall fields, 3 unfinished cases excluded, 2 missing incidences, no extraction
  error. [Full report](studies/cfd_validity/STALL_FIELD_AUDIT_20261208.md).
  Remote root `/home/jony/dafoamRuns/codex_stall_audit_20261208/`; local frozen
  data `studies/cfd_validity/results/stall_20261208/fields/` (193 files verified).
- A native postprocessing-only check on a private copy of `yp_mantle_a13`
  reproduces both saved DAFoam scalars within 1.01e-11 absolute. Scope: one
  compressible state, not gradients or all models. No source fields changed.
  Keep the current C++ sensor. The LE projection effect is measurable but
  does not yet justify a replacement. Caps and false-negative rates remain
  undetermined; production incompressible polar fields are missing here.
- The 10° incompressible capture **finished**: residual 9.99098e-11 at 8102,
  CL 3.147266020226, about 3281 s. The original container exited 1 because the
  offline extractor used rounded rho=1.22523 instead of the recorded
  1.2252256827617731. Version 2 uses exact recorded units and comparison now
  agrees within 1.19e-13, with unchanged tolerance and no new CFD.
  Frozen evidence: `studies/cfd_validity/results/stall_20261208/capture_frozen/`
  (580 files SHA-256 verified); corrected analysis `capture_corrected/` and
  remote `codex_stall_audit_20261208/s02_followup/capture_validation.json`.
  Original failed comparison/status are retained: do not restart that container.
- NLR follow-up: three +2 fields extracted, 14.1° explicitly `stopped_by_user`.
  At 13.1°, S_main decreases from 0.00641070 (+1) to 0.00193561 (+2), while
  CL increases by 0.0251. Caps remain mesh/model dependent and uncalibrated.
- Next bounded experiment: a **single 10.5°** cold capture, same code/CAD/FFD
  and original Mantle +1 mesh as 10°, to assess the proposed +0.5° guard point.
  One MPI-8 slot, 16 GiB/no swap, residual 1e-10 / cap 24000 / timeout 4 h.
  No NLR resumption, no adjoint, no optimization. Launcher takes `--aoa` and
  a separate `--record`; never overwrite the 10° launch record.
  **Launched December 8 at 14:34 Paris; completed at 14:51 Paris**:
  `codex-stall-capture-20261208t133421z`, remote root
  `/home/jony/dafoamRuns/codex_stall_capture_20261208T133421Z/`.
  Local record `studies/cfd_validity/results/stall_20261208/capture_10p5_launch.json`.
  Inspect `status.json`, `case/logs/run_primary.log`, then `comparison.json`.
  Retrieval and scientific review remain pending; see the newer NLR restart above.
- No production solver/constraint configuration changed. The new guard is
  **not implemented yet**; calibration and its integration follow the audit.
- Checks: 19 diagnostic tests pass (including exact-unit and user-stop regressions); existing derivative suite
  39 tests, one skipped (first session, not rerun without relevant changes).
  Global project checks stop on three errors from missing/inconsistent FFD
  perturbation fixtures (including `topology_perturb_main_p3mm/FFD/twoElementFFD.xyz`),
  unrelated to these edits. The 2,334-file historical bundle verifies.
- Orchestra remains disabled. Preserve wingopt; NLR7301 restart is described above.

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
