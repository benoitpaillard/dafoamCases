# Brief: CL adjoint, CL roughness and convection-scheme validation (5–8 Dec 2026)

**Review update, 8 December.** The user has authorized the diagnostic work in
[the execution brief](BRIEF_20261208_STALL_CONSTRAINT_EXECUTION.md), not an
optimization. The earlier options below are historical. The
[reclassification](../studies/cfd_validity/STALL_RECLASSIFICATION_20261208.md)
supersedes the pilot scripts' simplified `verified` labels: it includes
truncation and Taylor tests, and separates numerical agreement from missing
experiment provenance/noise evidence. No complete derivative certification follows.

Handover brief for the next agent on the codex case (`dafoamCases/codex`, branch
`master`, local only, never pushed). It summarises the studies run since the
incompressible polar (5 Dec 2026) and the decision that is still open. The full
numbers and tables are in `studies/cfd_validity/CONCLUSIONS.md`: the sections from
"Polaire incompressible 9–13°" up to the start of "## Interprétation" (they are in
French). This brief is self-contained for planning; re-read CONCLUSIONS for exact
values before quoting them.

## 1. Read first

1. `AGENTS.md`, `HANDOFF.md`, `docs/FINDINGS_AND_DECISIONS.md` (section 16: native
   CL stopping and reporting), `docs/MIGRATION.md`, as AGENTS.md requires.
2. This brief.
3. `studies/cfd_validity/CONCLUSIONS.md`, the sections listed above.

## 2. Working rules that applied in this period

- **Language and decisions.** Talk to the user in French. Present every user
  decision as a multiple-choice question: recommendation first, with cost and
  reversibility.
- **Compute.** Run on servers, never the laptop. Use **jony3** (64 logical cores),
  in 8-rank streams.
  - **jony1 is busy** with the user's other project (1tune_analytical): do not
    use it.
  - jony3 is now shared with another project's container,
    `wingopt-mantle-cfd-20261206` (about 16 cores). Leave it room.
- **Long jobs.** Write scripts, launch them detached, report, and stop. The user
  relaunches the agent.
- **Optimization.** Do not launch an optimization without the user's explicit
  go-ahead. None has been launched in this period.
- **Git.** Commit only scoped `codex/` files and never push.
  - `studies/cfd_validity/results/` is gitignored.
  - `studies/mesh_study/` is untracked: it is the user's mesher study. Leave it
    alone; it was not modified in this period.
- **Lift results.** Never claim a global maximum. Keep mesh, initialisation and
  stopping policy with every lift result.
- **Multifoil.** `/home/jony/multifoil` is a separate project of the user, with
  its own AGENTS.md rules.
  - Its **solver is not validated**: do not use it as evidence. The user
    explicitly corrected this.
  - Its **validation data** (wind-tunnel and MSES references) is what was meant
    to be used.
  - We only read from it. The NLR7301 data was copied (see section 4.8).

## 3. Baseline configuration (reference for all codex results below)

| Item | Setting |
|---|---|
| Solver and image | DAFoam 5.1 / OpenFOAM v2506, image `dafoam/opt-packages:v5.1.0-geograd-stallguard-gmsh` (on jony1 and jony3) |
| Flow model | Incompressible `DASimpleFoam`, SA (`SpalartAllmarasFv3`), U0 = 50 m/s, chord 1, nu = 1.4605e-5 (Re ≈ 3.4e6) |
| Wall treatment | `nutUSpaldingWallFunction` on the walls (Mantle wall y+ ≈ 50–90) |
| Mesh | Mantle +1 ring mesh `m_d100_p1`: 63,475 cells, ±100 m far field (user decision 5 Dec: optimise on Mantle +1, re-evaluate retained designs on native +2) |
| Convection of U | `bounded Gauss linearUpwindV grad(U)`; `nuTilda` upwind; `grad` `Gauss linear` |
| FFD | Separated FFD `studies/adaptive_topology/ffd/twoElementFFD_separated_snappy_control_20261005.xyz`; IDWarp rotations off |
| Scenarios | `high_lift` at α and `stall_probe` at α−1 share one solver; `stall_margin` = CL(α) − CL(α−1). `ENABLE_STALL_SLOPE_CONSTRAINT=0` removes the probe. |
| Derivative tasks | `derivative-point` and `derivative-totals` via `studies/cfd_validity/quick_pilot.sh NAME TASK POINTFILE` (host launchers `launch_pilot*.sh`) |
| Acceptance (derivatives) | Numerical rules referenced from `studies/adaptive_topology/derivatives_design.json`: central FD, k = 2, 5 % ceiling, meaningful signal, truncation uncertainty and Taylor test. The original pilot comparison scripts omitted the last two; the T07 experiment/reference itself was not reproduced. See the reclassification. |

**Incompressible polar on Mantle +1, DAFoam CL by angle**

| α | 8° | 9° | 10° | 11° | 12° | 13° |
|---|---|---|---|---|---|---|
| CL | 3.110 | 3.134 | 3.147 | 3.151 (CLmax) | 3.129 | 3.033 |

CLmax is **not mesh-converged**: native +2 reaches 3.27 at 12°.

## 4. Studies and findings (chronological)

### 4.1 Pilot: adjoint vs FD, 10°, residual 1e-8 (5–6 Dec)

Original simplified comparisons (not full-contract verification):
separation showed several agreements, with exceptions. CL comparisons gave:

- control point 10: approximately −5 %, inconclusive under the pilot uncertainty;
- AOA: +25 %;
- stall margin: fails;
- probe CL: +26 %.

### 4.2 Adjoint diagnostic D1–D3 (6 Dec)

D1 (no probe), D2 (GMRES 1e-10) and D3 (single scenario at 9°) give similar
gradients to the pilot. These controls do not identify scenario leakage or
GMRES tolerance as the explanation of the observed discrepancy; they do not
prove the entire adjoint chain correct.

### 4.3 Consistency C2/C3 (6 Dec, `launch_pilot_c.sh`)

- **Full residual.** DAFoam's full residual falls 10× per decade of the
  normalised residual (U Norm2: 37 at 1e-7, 3.6 at 1e-8, 0.036 at 1e-10). There
  is no floor.
- **C2, residual 1e-10.** Repeatability improves to 1e-6, but the FD values are
  identical to the 1e-8 ones and the CL adjoint still disagrees (5 % on point 10
  at 10°, 23 % on AOA, 28–44 % on point 10 at 9°). Several separation
  derivatives agree, but their qualification must follow the reclassification.
  Tightening the residual alone did not remove the discrepancy.
- **C3.** Unlimited `linearUpwind` stalls at a residual of 1.4e-3.

### 4.4 Step refinement C4 plus the CD adjoint (6–7 Dec, `launch_pilot_c4.sh`)

- **The CL FD wander as the step shrinks.** For control point 10 at 10°, the
  slope is 0.94, 0.93, 0.84 and 0.77 /m for steps of 3, 1.5, 0.75 and 0.375 mm.
  The secant slopes zigzag.
- **The CL response is rugged.** The ripple is about 1e-4 in CL, against a
  repeatability of 1e-6.
- **Partial evidence from CD.** CD uses the same `force` function, but
  `parallelToFlow`, whereas CL uses `normalToFlow`. Its small AOA errors in the
  original comparisons do not independently verify CL partials or the full
  Taylor criterion. Separation also has unresolved and failed components.
- **Hypothesis.** The adjoint may give a local branch slope. At 10° it
  falls inside the FD scatter; at 9° it exceeds every secant (0.94 against
  0.50–0.84).
- **Consequence for the margin.** The stall margin (≈ 0.01) is a difference of
  two rippled CLs, so its gradient is unusable.
- Code: `DERIVATIVE_EXTRA_OF` (study-only, default empty) adds adjoints of
  non-driver outputs.

### 4.5 Ripple source search, rounds 1 and 2 (7 Dec, `launch_pilot_r.sh`, `launch_pilot_r2.sh`)

Method: same 16-point sweep (point 10 from 0 to ±3 mm, AOA from 0 to ±0.2°, 10°,
1e-10). Metric: rms residual about a cubic fit (`pilot_roughness.py`). Baseline:
3.8e-5 on point 10, 3.2e-5 on AOA. Separations are smooth (monotone secants).

| Variant | Result |
|---|---|
| R1: Spalding wall function with tolerance 1e-10 and maxIter 100 | Identical to the baseline to 1e-6. Its iterative tolerance does not explain the ripple; this does not exclude every wall-model effect. |
| R2: `vanAlbadaV` | Stalls at a residual of 1.1e-5 |
| R3, R4: U and p both fixed on the far field | Diverge (over-specified; setup error) |
| R5: first-order `upwind` | CL rms 3e-7 on point 10, 6e-7 on AOA: much smoother over this sweep. The change also alters the flow (CL 3.026, dCL/dα < 0 at 10°). The limiter is a suspected cause, not isolated by this experiment; retaining `inletOutlet` does not prove its switches occur identically. R5 is not a validated production replacement. |
| R6: U fixed on the far field, p `fixedGradient` 0 plus pRef | Does not converge (p residual stays at 1). DAFoam rejects `zeroGradient` on `inout`. Not pursued after R5. |

### 4.6 Smooth second-order candidates S1–S3 on codex (7 Dec, `launch_pilot_s.sh`)

The limited gradient is named `limitedGradU`, so `grad(U)` used by SA and the
stress terms is unchanged. All three converge.

| Scheme | CL at 10° | dCL/d(point 10) | dCL/dα | Ripple |
|---|---|---|---|---|
| `linearUpwindV` (baseline) | 3.147 | +0.9 /m | 0.009 /° | 3.8e-5 |
| S1: `linearUpwind` + `cellLimited<Venkatakrishnan>` | 3.208 | +0.3 /m | 0.013 /° | 6.7e-5 |
| S2: `linearUpwind` + `cellLimited<cubic>` 1.5 | 3.198 | −0.2 /m | 0.031 /° | 2.6e-5 |
| S3: `LUST` | 3.100 | −0.4 to −1.15 /m | 0.045 /° | 7.2e-5 (curvature-dominated; secants nearly monotone) |

- Gradient limiters do not smooth the CL.
- **The sign of dCL/d(point 10) depends on the scheme on Mantle +1.**

### 4.7 Side check with Multifoil (7 Dec): discarded

A frozen copy of the multifoil solver (commit d8b985e) was started on jony3 on
DAFoam-deformed profiles. The user pointed out that **multifoil is not
validated**; the runs were killed.

- One result exists: CL 3.27, 3.21 and 3.09 at 8, 9 and 10°, i.e. already past
  its peak at 10°.
- Do not use it.
- Leftover directory: `jony3:/home/jony/dafoamRuns/codex_pilot_20261205T102947Z/multifoil_check/`.

### 4.8 NLR7301 validation of the schemes (7–8 Dec, `studies/cfd_validity/nlr7301/`)

**Purpose.** Use wind-tunnel data to judge which scheme is physically credible
near CLmax.

**Data.** `nlr7301/data/`, copied unchanged from
`multifoil/validation/data/nlr7301` at commit 21adddf. MIT licence; SHA256SUMS
and SOURCE.md included.

- ECARP geometry, 2.6 % gap, 20° flap, Re 2.51e6, Mach 0.185, natural transition.
- Measured CL(α) from 0 to 16.1°: CLmax 3.19 at 14.14°, abrupt loss at 15.09°.
- Measured Cp at about 6° and 13.1°, stored as −Cp in the CSV files.
- These are secondary digitisations.

**Setup.**

- Mesh: Mantle +1 with the same family settings as codex (68,254 cells), and +2
  (190,235 cells, grade 0.20), both with the ±100 m ring.
- Flow: native `simpleFoam`, incompressible, standard SA, cold start, codex
  incompressible dictionaries; only the convection of U changes.
- Stopping: `cfdv clwindow` convergence, cap 20,000 iterations (30,000 on +2).

**Mantle +1 results.** CFD is incompressible; "exp ×0.983" is the
Prandtl–Glauert equivalent of the measurement.

| α | exp | exp ×0.983 | `linearUpwindV` | `LUST` | cubic |
|---|---|---|---|---|---|
| 6 | 2.423 | 2.381 | 2.370 | 2.335 | 2.372 |
| 10 | 2.874 | 2.824 | 2.793 | 2.773 | 2.794 |
| 12 | 3.059 | 3.006 | 2.959 | 2.952 | 2.915 |
| 13.1 | 3.147 | 3.093 | **3.027** | stalled | stalled |
| 14.1 | 3.192 | 3.137 | stalled | stalled | stalled |

- **Pressures.** At 6°, the Cp error is 0.03–0.05 for all schemes. At 13.1°,
  only `linearUpwindV` is attached (main 0.072, peak −Cp 11.5 against 12.3
  measured); `LUST` and cubic are around 1.0 because they stalled.
- **dCL/dα between 10 and 12°.** exp 0.093, `linearUpwindV` 0.083, `LUST` 0.090,
  cubic 0.060 per degree.

**Conclusion.**

- Away from stall the schemes are equivalent.
- At 13.1° on this +1 setup, **`linearUpwindV` agrees better with experiment**.
  `LUST` and cubic stall about 1° earlier than `linearUpwindV` and about 2°
  earlier than the experiment.
- On +1, all schemes stall before the measured CLmax.
- This comparison supports retaining `linearUpwindV` provisionally for further
  diagnostics. It does not rank or validate the sign of the codex shape
  derivative: no experiment varies that control point, and the models,
  geometries and mesh sensitivity differ.

**+2 status (running).** `linearUpwindV` at 6, 10 and 13.1°, then 14.1°, then
`LUST` at the same four angles.

- Progress is very slow: about 0.3 iterations/s per case on the shared jony3,
  so a case can take many hours.
- Consider whether the +2 cases are worth their cost, or raise the priority
  once `wingopt` finishes.
- The repository has corrected Cp extraction (`-fields '(p)'`); the launched
  remote copy was recorded as retaining the old line. Verify/re-extract +2 Cp
  after completion before using them (see section 7).

## 5. What is established and what is not

**Established**

- The sampled CL response depends on the convection scheme and FD step size.
- The tested GMRES/context controls and tighter residual did not remove the CL gap.
- Several separation derivatives pass the numerical noise/truncation/Taylor
  checks, while others fail or remain inconclusive. The full experiment
  eligibility is incomplete; the sensors remain candidates for investigation.

**Not established**

- That dCL/d(point 10) > 0 is physically right, or that NLR7301 validates its sign.
- That the limiter is the unique cause, or that all CL partials are correct.
- That separation caps replace the stall margin across changing geometries.
- Mesh convergence of CLmax, of the stall angle or of the ripple amplitude.
- Behaviour on Mantle +2 for the codex sweeps (not run).

## 6. Historical options (superseded by the authorized diagnostic sequence)

The original options were recorded before review. On 8 December the user
authorized the execution brief linked above, with reclassification and offline
audit first, preliminary calibration, then a gated guard/gradient pilot. No
option below authorizes an optimization or establishes separation limits.
The options originally offered were:

| Option | Content | Cost |
|---|---|---|
| A (historical; not adopted as specified) | Keep `linearUpwindV`; investigate separate main/flap separation constraints. The proposed 0.05–0.06 caps were not calibrated for both elements or varying geometry. The stated 5–15 % CL error was a diagnostic comparison, exceeding the cited ceiling in some cases. | Original estimate: about 1 h preparation; not a validated campaign budget |
| B | Wait for NLR7301 +2 before deciding. | Some hours of waiting |
| C | Codex sweeps on Mantle +2 with `linearUpwindV`, to see whether the ripple shrinks and the sign holds. | About 10–15 h on jony3; an optimisation would then cost about 3× more |

Project history (FINDINGS around lines 140–147 and 319) once preferred the margin
over separation caps. Switching is a reversal that the user must confirm.

## 7. Code changes in this period (all committed on local master)

**Fixes and knobs**

- `post/primal_stopping.py`: `residual_tolerance` now follows `PRIMAL_MIN_RES_TOL`.
  It was fixed at 1e-7, which made every 1e-8 stop fail the tolerance check.
- `post/rename_guard.py`, installed in `runScript.py`: the two scenarios'
  adjoints no longer collide on `renameSolution` ("0.0001 already exists").
- `runScript.py` knobs: `ADJ_GMRES_REL_TOL` (default 1e-6) and
  `DERIVATIVE_EXTRA_OF` (study only, default empty). The derivative report
  records `gmresRelTol` and `stall_probe_enabled`.

**Study tooling**

- `quick_pilot.sh`: `PILOT_MESH`, `PILOT_AOA`, `PILOT_RES_TOL`, an optional
  `PILOT_HOOK` (needs `FLOW_MODEL_PREPARE=0`; recorded in `logs/pilot_hook.txt`),
  and `writeInterval` = cap.
- `run_study.sh` `mesh_m`: honours `MESH_STUDY` (default `$ROOT/mesh_study`).
- Analysis scripts: `pilot_compare.py`, `pilot_compare_single.py`,
  `pilot_roughness.py`.
- NLR7301 scripts: `prepare_geometry.py`, `quick_nlr_mesh.sh`, `quick_nlr.sh`,
  `run_nlr.sh`, `launch_nlr.sh`, `post_cp.sh`.
  - The first queue sampled Cp without `-fields '(p)'`.
  - `post_cp.sh` re-extracted the +1 cases.
  - `quick_nlr.sh` is fixed in the repo. The jony3 copy was deliberately left
    unedited while bash was executing it, so the running +2 cases still use the
    old line: run `post_cp.sh` again after they finish.

**Relevant commits**: f7970df (polar), f9b58c7 (pilot), bb1aaef (diagnostic),
3a91831, fb95d43, 94ce48f, 5f0c012, 20731ae, 7492a66, 0db3da4, e38bb92, 572ffc1.

## 8. Where things are

| What | Where |
|---|---|
| Pilot, diagnostic, C, R and S runs | `jony3:/home/jony/dafoamRuns/codex_pilot_20261205T102947Z/` (`cases/<name>/derivative.json`, `cases/<name>/logs/run.log`, `logs/<name>.out`). Its `study/` holds copies of the launchers. |
| NLR7301 runs | `jony3:/home/jony/dafoamRuns/codex_nlr7301_20261207T205116Z/` (`meshes/nlr_m_d100_p1`, `meshes/nlr_m_d100_p2_g0.20`, `cases_nlr/<case>/{result.json,cp.json,clwindow.json}`, `logs/driver.log`, `logs/nlr.out`). Container `codex-nlr7301`, queue of 3 cases × 8 ranks. |
| Mantle prototype and `mesh_study` used for meshing | `jony3:/home/jony/dafoamRuns/codex_cfd_validity_20261202T150820Z/` (`home/meshers/sources/mantle/proto2d`, `mesh_study/`) |
| Local copies of the result JSON files (ephemeral) | `/tmp/claude-1000/-home-jony-dafoamCases-codex/6efddd41-485f-4f23-b3fb-aea5e02aa654/scratchpad/{pilot,nlr}/`, including `rough.py` and `cmpc.py`. They may vanish; the masters are on jony3. |

To re-analyse a derivative run: `python3 studies/cfd_validity/pilot_roughness.py <derivative.json>...`
or `pilot_compare_single.py <derivative.json>`.

## 9. Known minor issues (unchanged, for later)

- `result.json` "solver" labels in older polar cases say `DARhoSimpleFoam`
  (stale); `flow_model.json` is authoritative.
- `mesh/structured/run_trial.sh` copies `thermophysicalProperties`.
- `analyze_baseline_audit.py` lacks Mantle.
- The production `controlDict` has endTime and writeInterval of 4000: raise both
  together if the cap rises (the rename collision otherwise returns).
- An incompressible validated seed is still missing.
