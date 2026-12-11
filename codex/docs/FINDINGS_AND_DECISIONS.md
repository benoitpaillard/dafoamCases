# Findings, decisions and remaining risks

**December 8, finite plan (user decisions):** the goal is a functioning tool,
a stall constraint with an efficient adjoint for multi-element high-lift
optimization near maximum lift. Mantle with fixed connectivity is the working
mesh (+2 as check, snappy as one final cross-check). The gradient pilot is the
last gate before one bounded optimization (go unless the main-element
Cf-margin gradient has a wrong sign or a resolved error above 20 %); caps come
from a baseline polar on the same mesh (0.5° before its CLmax; flap given the
same value); incidence stays a design variable; the result is judged by polars
of the optimized shape, with one fallback only. **Pilot result (December 9):**
both Cf-margin adjoint gradients agree with central differences within 0.4 %
at the smallest step wherever the sensitivity is material; one near-zero
cross-sensitivity needed smaller steps (4.4 % at 0.0625 mm). Decision go;
caps 0.11836 from the baseline polar (CLmax at 11.0°); the bounded
optimization started on December 9 at 09:46 UTC (see `HANDOFF.md`).
**Result (December 9–11):** stopped at iteration 10 on user decision with CL
flat; best feasible design CL 3.3365 at 11.35° against 3.1489 at 10.5°.
Polars on Mantle +1 and +2: maximum CL 3.3391 vs 3.1516 (+1) and 3.4295 vs
3.2777 (+2), with the same design-point margin as the baseline on each mesh
(0.5° on +1, 2.0° on +2). The tool passes the criterion fixed in advance.
Reservation: on +2 the optimized flap shows 21 % reversed-shear area at the
design point and a Cf margin of 0.31 against the 0.118 cap calibrated on +1;
the flap cap (an assumption) does not transfer across meshes. Every future
optimization stops itself after six evaluations without feasible lift
improvement (user rule).

**December 8, Cf-margin lot (results):** offline comparison, offline shape
factor and the optional C++ mode are done; see the
[report](../studies/cfd_validity/CF_MARGIN_AND_H_20261208.md). On 23 saved
incompressible states a positive tangential-Cf threshold (1e-3, width 3e-4)
gives a pre-stall signal on the aft suction side where the current sensor
stays near zero (NLR7301 +1 / linearUpwindV: 0.0024 / 0.045 / 0.118 / 0.171 at
6 / 10 / 12 / 13.1° against 0.003–0.006). The independently extracted shape
factor agrees: aft-main H rises 1.70 → 2.49 and Cf = 1e-3 corresponds to
H ≈ 2.0–2.1 on every family. Chordwise windows add nothing and are not
retained. No cap is calibrated: the last converged state before lift loss
reads 0.09, 0.17 or 0.29 depending on the convection scheme, the +2 mesh reads
lower than +1 at the same incidence, and the flap sensor decreases with
incidence. A new image (`…-gmsh-cfmargin-20261208`, id `58f9c4090743…`) carries
the optional mode; the reference tag and legacy defaults are unchanged.
On two frozen
captures the old and new binaries give bit-identical legacy responses and the
new mode matches the offline reference within 6.2e-9; a 1-rank frozen
evaluation differs from the 8-rank one (CL by 5e-4) in the old image as well,
unexplained, so frozen evaluations are trusted on 8 ranks only. The gradient pilot (C03) was launched on December 8
(base 10.5°, every process from the converged base, pilot caps 0.12 / 0.04 as
hypotheses); its results are pending. CL remains unqualified.

**December 8, Cf-margin proposal:** the user requested a
[dedicated brief](BRIEF_20261208_CF_MARGIN_AND_OFFLINE_H.md) for a positive-Cf
threshold, optional geometric tangent/chordwise mask, an isolated primal/AD
rebuild, one bounded derivative pilot and offline H extraction. The proposed
scope explicitly supersedes the no-rebuild restriction, with legacy defaults
preserved. The reported early-warning Cf sequence is not yet reproduced in
the saved audit. This is a prepared plan, not implemented or validated work;
14.1° +2 need not finish before implementation or initial gradient checks.

**December 8 update:** the stall-constraint diagnostic campaign is authorized
and started; see [the execution brief](BRIEF_20261208_STALL_CONSTRAINT_EXECUTION.md)
and the latest `HANDOFF.md` entry. The reclassified December pilots do not
establish complete CL or separation-gradient qualification. Historical statements
below about earlier meshes/models retain their original scope.

**December 8, S02 follow-up:** the [wall-field audit](../studies/cfd_validity/STALL_FIELD_AUDIT_20261208.md)
finished with 27 extracted states / 138 inventoried cases. A postprocessing-only
comparison reproduces both DAFoam scalars on one saved compressible state within
1.01e-11 absolute. Keep the current sensor; LE projection bias is measured, but
caps and physical false-negative rates remain uncalibrated. A single
incompressible capture also finished (10°, CL 3.14726602, residual 9.99e-11).
Its initial scalar comparison failed because the extractor rounded the recorded
density. Using exact recorded units gives agreement within 1.19e-13 without
rerunning CFD or changing tolerance. NLR +2 at 6/10/13.1° is available; +2 at
14.1° was stopped for resources, and pending LUST cases did not launch after
xargs ended. Guard implementation and gradient qualification remain outstanding.

## Current state in one page

Snapshot as of October 9, 2026. Numbers are copied from the cited sections.

**Active reference**
- October 5 snappy control: **CL=3.3946931488** at AOA **14.82286084°** (section 13). Primary residual stop 9.95656e-8 at iteration 1245; adjoint 188 GMRES iterations, PETSc reason 2 (section 13).
- Mesh: 17,096 cells, digest `0bdba560ca08af6603c294d9053a730ef2c9825c2b6c4f2962aea799e760db2a` (section 13). Primary mean y+ 56.6117 (section 13).
- Location: jony3 (section 12); candidate `/home/jony/dafoamRuns/multi-element-snappy-control-20261005T170812Z/stages/current_joint_run_20260901T091641Z/02_joint/remesh_validation/candidates/shape_baseline/`; local evidence `logs/analysis/snappy_control_20261005/` and `logs/latest_validated_snappy_control.json` (section 13).
- Fairness reference kept immutable; maximum cumulative curvature ratio 1.98368, limit 3.5 (section 13).

**Flow model (section 27).** Default `FLOW_MODEL=incompressible` (`DASimpleFoam`, same Re). The
October 5 reference and all archived checkpoints are compressible: they are restarted or reproduced only
with `FLOW_MODEL=compressible`, and incompressible CLs are a separate result family (never mixed).

**Stopping policy and validation (sections 16–19)**
- Rule (a)+(c) (section 18): solves with an inlet-angle change stop on the 1e-7 residual; same-angle warm solves may stop on native CL (std 1e-4, slope 1e-7, trailing 25%, >100 iterations). Default `PRIMAL_STOP_POLICY=residual_or_cl`.
- Section 17: the CL-only pilot falsely converged on the stall probe (CL 0.0259 below the converged value); it is not to be used as the sole criterion, which led to rule (a)+(c) in section 18.
- Section 19 confirmation on unchanged geometry passed: CL=3.3946932049 (+5.6e-8 vs reference), probe error +2.1e-7, recapture −2.69e-5 (limit 1e-4), margin error −1.6e-7.
- The c1 run closed the perturbed-geometry angle-change recheck (section 20); explicit mesh/geometry-change detection is still missing (sections 21, 23). Residual, continuity and adjoint status do not veto the CL-only label (section 16).

**Results that must not be mixed** (HANDOFF.md, "Different results: do not mix them"; the table has four rows)
- CL 4.08329715 (August 26): snappy-era branch; fields not available for exact restart.
- CL 3.39442918 (August 31 / September 1): latest restartable snappy-origin branch, 17,096 cells.
- CL 3.40430726 (October 8, c1 `interpolation_4_0.78125`): validated +0.0096 vs reference; not promoted (section 20).
- CL 3.29774548 (August 30): Gmsh body-fitted checkpoint; not comparable to the snappy baseline.

**Open scientific risks**
- Mesh/branch consistency: fresh Gmsh control differs by −0.1432 CL (−4.22%); the hybrid path has a consistency problem (section 13).
- y+: measured mean 56.6 (min 3.58, max 351) vs Gmsh 2.356; wall-function consistency unresolved (sections 13, 22).
- checkMesh: raw determinant fails at every refinement level; concave cells 2.4–3.5% (sections 13, 22).
- Topology-changing perturbations: a 3 mm move of `mainShape[10]` gave ΔCL −0.095 via a snappy topology switch (section 21); c1 neighbours validate −0.02 to −0.15 (section 20).
- Flap is not self-similar under refinement, so no Richardson extrapolation (section 22).
- No global-maximum claim: this is a local steady-RANS result (sections 1, 19).

**Next step (November 10):** the fixed-connectivity derivative gate (T09) is **NO-GO** (section 25). The slot-clearance KS has a zero mainShape Jacobian row; the nonOrtho mesh-chain total is 27% off a smooth FD; the production IDWarp warp moves the farfield; high-lift CL path noise is 1.67e-4. Repair the derivative chain and the study contract before rerunning the study. Section 23 reviews the executed plan; section 24 records the successor plan and its runner.

This reconstructs the project's technical history from the conversation,
surviving code and reports. A report records the policy at the time it ran;
later policy changes do not retroactively revalidate older results.

**Current user decision:** snappy is the reference for future exploration,
validation and recovery. Previous alternative-mesher experiments are closed
history. Sections 16–19 record native CL stopping, its calibration and its
confirmation; section 15 describes the initial reporting implementation. These
supersede the proposal in section 14.

## 1. Physical and numerical problem

- Objective: minimize `-high_lift.aero_post.CL`, maximize sectional lift at
  fixed 50 m/s, 101325 Pa, 288.15 K, 1 m reference chord, 0.1 m span and
  0.1 m2 reference area. Re is roughly 3.4e6. This is not minimum drag at a
  target CL, and CD is not a primary optimization constraint.
- Baseline analytic CAD: NACA 2412 main chord 0.8 m; NACA 2412 flap chord
  0.32 m, origin approximately (0.76, -0.040) m, initial downward deflection
  15 degrees. Fresh joint startup incidence is 10 degrees; the older standalone
  baseline default is 2 degrees.
- Model: DAFoam 5.1.0 / OpenFOAM v2506, steady RANS, Spalart--Allmaras with
  wall functions. Since December 2026 the production chain is incompressible
  `DASimpleFoam` (section 27); every earlier result in this document is
  compressible `DARhoSimpleFoam` (`FLOW_MODEL=compressible` reproduces it). MPhys/OpenMDAO, pyGeo,
  IDWarp, pyOptSparse/UNO, compiled GeoGrad and a custom native DAFoam
  reverse-AD wall-shear function.
- One cell across the span with symmetry-type patches. Validate the actual
  generated boundary types and flow direction; do not assume a 3-D wing or
  experimental stall model is being solved.
- A local steady-RANS adjoint optimum is not an absolute global or validated
  physical maximum. Mesh refinement, multiple starts/branches, and URANS or
  experiment remain outstanding. High lift does not inherently mean the
  optimizer must choose massive stall, but near-stall steady branches can be
  multiple, ill-conditioned and initialization-dependent.

## 2. Design space and scaling decisions

The old shape-then-angle/translation sequence was removed. All joint variables
are active together: 14 main shape modes, 10 flap shape modes, incidence,
flap rotation, and x/y translation. Local rebasing resets FFD increments, not
the accumulated engineering geometry limits.

| Control | Current default | Reason / interpretation |
| --- | --- | --- |
| Main/flap maximum local FFD envelopes | +/-45 / +/-25 mm | Earlier 6/4 mm bounds suppressed meaningful shape changes. Actual initial trust windows are smaller. |
| Initial main/flap trust windows | +/-3 / +/-2 mm | Expand after favorable fresh-mesh/model agreement; do not immediately take the full envelope. |
| Initial incidence/rotation/translation trust | +/-0.75 deg / +/-1.5 deg / +/-1 mm | Balance useful shape/rigid motion and remesh restartability. |
| UNO variable scalers | AOA .20, rotation .20, translation 100, main 20, flap 30 | A scaled step of .1 corresponds to roughly .5 deg, .5 deg, 1 mm, 5 mm, 3.3 mm before direction normalization. These are characteristic step sizes, not guaranteed physical updates. |
| Incidence envelope | 0--22 deg, hard upper 28 deg | Expand only if a validated design genuinely activates the bound. |
| Absolute downward flap deflection | 0--50 deg, hard upper 70 deg | Local `flapRotation=0` means the rebased flap angle is unchanged, not that flap rotation is disabled. |
| Cumulative flap translation | x +/-15 mm; y -15/+5 mm relative to reference origin | Dashboard must transform local increments into accumulated absolute displacement when showing bounds. |
| Hybrid remesh checkpoint | 3 feasible major points | Generic launcher defaults to 2. Lift-gain-triggered stopping is disabled because it repeatedly interrupted shape evolution after a rigid-motion step. |

The trust policy uses actual fresh-mesh gain versus the optimizer's predicted
gain. Default shrink/expand factors are .5/1.5; acceptance/expansion agreement
thresholds .10/.75. Treat zero/negative predicted gains and mesh-model bias
carefully. After changing computers, do not interpret smaller steps as a
scaling issue without checking active guards and model agreement.

## 3. Geometric safety and fairness

- Keep finite NACA trailing-edge thickness: approximately .252% of each
  chord, 2.016 mm main and .8064 mm flap. Sharp coincident points caused
  degenerate CAD/STL and layer/slot problems. The user showed early main-TE
  mesh collisions; clearance must be checked on real deformed surfaces.
- Thickness bounds: cumulative 60--180% of analytic reference at sampled
  stations. Volume bounds: cumulative 70--160%. CAD metadata stores the
  accumulated ratios so remeshing cannot reset them to one physically.
- Clearance: GeoGrad triangulated-surface KS distance with an 8 mm slot
  target and zero-intersection-perimeter metric. A conservative custom
  differentiable proxy was explicitly rejected by the user in favor of
  reinstating GeoGrad. The compiled real and complex/MPI modules are required.
- Mesh quality guards include skewness and non-orthogonality. They protect
  numerics, not stall. The Gmsh mesher also checks positive volume, conformity,
  interface node identities, ring intersection/slot clearance, and quality
  limits before acceptance.
- Strong dashboard kinks led to differentiable second-difference constraints
  on upper/lower FFD control sequences and cumulative curvature variation on
  all four surfaces. Current `FFD_SECOND_DIFFERENCE_FRACTION=.5`,
  `PROFILE_MAX_TURN_DEG=5`, curvature-variation ratio cap **3.5**. Coordinate
  derivatives use the implemented smooth/complex-step machinery.
- All cumulative curvature comparisons use immutable
  `reference/analytic_cad`, including after continuation. Measuring against
  the latest deformed baseline would permit incremental accumulation of waves.
- Pre-mesh fairness rejections must participate in recovery. Bisection
  searches an admissible point along the proposed direction, fresh-mesh
  validates it, and repeated genuine fairness-bound activity can be classified
  as constrained convergence instead of consuming every remesh cycle.
- Do not simply loosen fairness because a rejected trial had higher CL.
  Initially retain 3.5. The conversation considered 3.75 only if a fresh-mesh
  validated optimum actually activates fairness; it was not a blanket change.

## 4. Stall/convergence policy evolution

Early cold/strict force-standard-deviation and slope gates rejected later,
apparently better optimizer candidates. An early iteration-3 selection often
looked unchanged because it was the last candidate satisfying that policy,
not because the optimizer never explored larger deformation. Absolute slope
checks such as 4.08e-5 versus 1e-5 were slopes per printed sample, not physical
lift-curve slopes in degrees. Do not mix them.

Over-conservative/tightening separation caps and strict cold-start vetoes were
replaced by a simpler restartability contract:

1. Solve design AOA and AOA minus 1 degree. Require
   `CL(alpha) - CL(alpha - 1 deg) >= 0`. This keeps the discrete operating point
   on its locally rising lift branch without a manually tuned slope-margin
   target. It is not a proof of attached flow or a broad dynamic stall margin.
2. Cap a smooth suction-side separated-area indicator at **.30 on each
   element**. The native function name remains `wallShearStressSoftplus`, but
   the production mode is `separatedAreaFraction`: area-averaged logistic
   response to negative streamwise wall shear, with `tau_ref=1 Pa`, beta=10.
   The original proposed softplus integral represented stress intensity; that
   mode remains in the custom function but is not the current default.
3. Map the previous validated **primary high_lift** fields onto each fresh
   candidate mesh with `mapFields/cellPointInterpolate`. Validate that branch
   strictly, then test the objective adjoint. A generic cold start can find a
   different separated branch; retain it as a non-vetoing diagnostic rather
   than discard a restartable mapped high-lift design because of it.
4. Residual acceptance is authoritative when met (target around 1e-7).
   A bounded force-stable alternative exists: last 8 samples, normalized CL
   range <=5e-4, normalized absolute slope per sample <=1e-4, continuity <=1e-6,
   relevant field initial residuals <=1e-5, all required scenarios. Check the
   implementation: the out-of-plane U2 residual is not part of that field
   list. This relaxation permits small instability, not unlimited transient
   lift exploitation. Record `convergence_basis`.
5. Full acceptance also requires geometric/separation/stall checks and a
   successful objective adjoint. `compute_validation_adjoint` deliberately
   computes **CL objective totals only**, not the complete response Jacobian;
   the next optimizer still needs full sensitivities. Do not overstate the
   scope as all constraint adjoints having been validated.

Two-tier screening performs cheap strict primal validation before only the
best finalists pay for primary recapture and objective adjoint. Failed
endpoints are interpolated toward the validated base; small plus/minus probes
can help distinguish a stalled direction from a mesher discontinuity. Hybrid
defaults are one screening block, two full strict blocks, three finalists,
four backtracking steps, one recovery target, up to eight candidate records.

Separation and convergence are not interchangeable. The latest rejected
interpolations have separation well below .30 yet a negative lift-slope margin
and nonconverged force tails. Removing the shear cap would not resolve those
failures. Neither a finite residual nor an OpenFOAM process exit alone certifies
an acceptable high-lift state.

## 5. Branch/state correctness fixes

Two MPhys scenarios can share a DAFoam solver. After a combined solve or totals
calculation, the physical solver may hold the lower-AOA stall-probe fields.
Promoting that tail as the primary next-mesh seed previously created apparent
restarts/lift loss. Every accepted candidate now performs `run_primary`, checks
CL within .002 and inlet/result incidence within .001 deg, and archives the
primary state separately. A dedicated `primary_capture.json` records the
checks. Root/archived `case_state/0` should be the primary high_lift state.

DAFoam v5's Cython interfaces require C-contiguous NumPy buffers. Distributed
views from sequential MPhys scenarios can be strided. The adapter wraps the
full original/AD boundary, makes contiguous inputs, and copies writable
temporary outputs back. Do not remove it without rerunning multi-point
primal/adjoint/total derivative tests.

Mesh-dependent Jacobian coloring caches are keyed too weakly (MPI size).
Every mesh/partition change invalidates `dRdWColoring_*.bin*`; carrying those
files to another computer can cause false derivative failures.

## 6. Meshing path and honest conclusions

1. Original mesh: blockMesh farfield -> snappyHexMesh with refinement/layers
   -> one-cell extrusion -> scaling/createPatch/renumber/checkMesh. Relatively
   fast design exploration achieved CL around 4 with suitable branch handling.
   Root deformed mesh may show farfield/outlet artifacts from IDWarp; inspect
   cell quality and boundary movement rather than assume they are harmless.
2. A deterministic conformal fully block-structured C/O-grid/slot/wake topology
   was proposed. Several generic recombined/compact many-block attempts did
   not meet the user's request for one fitted zone per element; they were
   stopped. Prototype files remain for history, not production defaults.
3. Current Gmsh tool constructs **one periodic structured O-grid per element**,
   22 radial cells, radial growth 1.22, requested outer offset .012 m,
   outer-ring clearance >=.005 m, fixed wall indexing. Identical ring IDs make
   the core interfaces conformal without overset/AMI.
4. Gmsh meshes an **unstructured outer core**, optionally all quadrilateral;
   extrusion then gives all hex cells. Fully quad/all hex does not imply a
   globally structured multi-block mesh, fixed core connectivity, or
   differentiability of independent remeshing.
5. Production all-quad core uses Gmsh algorithm **6** (frontal/Delaunay) and
   full-quad recombination setting **3**, followed by merge, controlled
   circumferential refinement and extrusion. The earlier generic prototype
   uses recombination 1; do not confuse the two. Gmsh algorithm 8 was avoided
   because of a documented prototype segfault on this topology.
6. Current body-fitted quality example: approximately 41,600 cells, max
   non-orthogonality ~42.7 deg, skewness ~2.47, high aspect ratio ~4201. These
   are an example snapshot, not every geometry's quality. Expected one-cell
   span determinant/high-aspect checks can report `raw_mesh_ok=false` while
   explicit configured gates pass. Report both; do not call it an unqualified
   checkMesh pass. Near-wall y+ and wall-function consistency still need work
   (recent printed mean y+ around 2.36, not wall-function ideal).
7. Body-fitted runs made little validated progress and were slower at reaching
   a design. The source comments and archived mismatch flags indicate mesh
   discontinuity/model inconsistency. Their cleaner topology alone does not
   establish better aerodynamic accuracy or end-to-end optimization speed.
8. Latest hybrid recommendation separates cheap snappy exploration from
   body-fitted candidate validation. The October 5 source fixes address
   cache identity and separate predicted/actual gain baselines; their CFD
   consequences are now partly tested: the October 5 unchanged Gmsh baseline
   failed acceptance (section 11). For a controlled comparison,
   validate both the base and candidate on the same target backend, seeds,
   operating point, residual/force policy and mesh resolution.

A 3-D wing could reuse CAD/FFD/adjoint orchestration and spanwise extrusion for
simple sections. Tips, swept/tapered/twisted wings and 3-D flap slot topology
need a new mesh architecture and quality/stall validation. The current 2-D
tool is not a ready-made general 3-D multi-block wing mesher.

## 7. Run history: the useful landmarks

| Surviving lineage | Final recorded validated CL | Interpretation |
| --- | ---: | --- |
| Aug 6--8 early analytic/continuation runs | ~2.23--3.54 | Over-conservative gates, bound/scaling, seed correctness and convergence policy evolved substantially. |
| `analytic_joint_run_20260822T131636Z` | 3.73130106 | 12 cycles; final mismatch flag, shrink. |
| `analytic_joint_run_20260823T181613Z` | 3.78874123 | 16 cycles; repeated mismatch/small trust window, not proven physical convergence. |
| `analytic_joint_run_20260824T150802Z` | 4.01951103 | High-lift mapped branch; baseline comparisons/cold diagnostics motivate branch policy. |
| `current_joint_run_20260825T144034Z` | 4.07445101 | Later gains tiny, mismatch persists. |
| `current_joint_run_20260826T164009Z` | 4.08329715 | Strict CL~4.083 versus cold CL~2.815 at the same design; cold stall margin negative and main separation .343, mapped branch slope positive and main separation .0126. Later cycles retained the base. Raw branch fields now absent. |
| `analytic_joint_run_20260828T093439Z` | 2.72008106 | New meshing path had much poorer practical progress. |
| `current_joint_run_20260830T143244Z` | 3.29774548 | Runnable Gmsh body-fitted checkpoint preserved in cleanup. |
| `analytic_joint_run_20260831T110554Z` | 3.39442918 | Five completed cycles; cycle 6 MPI/pre-solver failure, snappy-origin restart preserved. |
| `current_joint_run_20260901T091641Z` | 3.39442918 through completed cycle 1 | Cycle 2 optimizer 3.43762749 is unpromoted; planned-checkpoint PETSc failure fixed, subsequent robust recovery incomplete with disk/quota error. |
| October 5 snappy control (`multi-element-snappy-control-20261005T170812Z`) | 3.39469315 | **Active reference.** Baseline reproduction, full validation, restartable (section 13). |
| `current_joint_run_20261008T165324Z` (continuation c1) | 3.40430726 (`interpolation_4_0.78125`) | +0.00961 vs reference, full validation, restartable, same 17.08k snappy topology; not promoted. Optimizer majors 3.4028/3.4259/3.4478 failed fresh-mesh convergence on other snappy topologies (section 20). |

All surviving low-weight histories/reports/CAD/FFD are in `handoff/evidence/`.
Do not construct precise speedups from Docker started/finished timestamps or
from different policies/meshes. The saved MPI selection is 16 on a 64-logical-CPU
host, but the original per-rank timing files were cleaned; benchmark the new
machine's full primal-plus-Jacobian evaluation, not primal alone.

## 8. Runtime failures and mitigations

- 64-rank hyperthread use was not assumed faster; the local selected count
  became 16 physical-core-bound ranks. Excess communication/work-per-rank and
  oversubscription can dominate this relatively small 2-D problem.
- Docker shared memory is 8 GiB instead of its 64 MiB default; all BLAS/OpenMP
  thread counts are one. DAFoam library builds independently cap compile jobs
  (default 16) to avoid original+ADR build memory exhaustion.
- Decomposition before validation has a 180 s watchdog; strict model, primary
  capture and objective-adjoint limits default to 1200/900/3600 s plus 30 s
  kill grace. A timeout failure is numerical/process evidence, not a shape
  acceptance.
- Optimizer watchdog uses OpenMDAO evaluation and DAFoam solver-entry markers:
  300 s pre-solver/IDWarp timeout, 1200 s no-output/no-history timeout after
  entry. Only verified rank/parent commands can be terminated; completed
  history remains eligible for validation.
- September 1 planned-stop failure: asynchronous SIGUSR1 deliberately
  returned evaluation errors; UNO shrank repeatedly and PETSc cleanup segfaulted.
  Production now terminates the MPI optimizer at a committed-history checkpoint
  and `check_planned_optimizer_exit.py` distinguishes planned stops from a real
  crash. It does not blanket-ignore arbitrary nonzero optimizer exits.
- `resume_interrupted_validation.sh` can archive a missing cycle history from
  a root history newer than the cycle baseline. Root history from another
  lineage is unsafe; restore explicit recovery inputs on migration.
- Long workflow scripts run from an immutable snapshot; editing a live Bash
  source previously caused false exit 127. Do not mutate active run sources.
- Dashboard initial/final overlays must use cycle entering CAD versus selected
  validated CAD, not the same rebased profile twice. Accepted U fields use
  fractional processor solution times archived before decomposition cleanup;
  stall-probe fields must not be silently labeled as design-AOA primary U.
- Latest no-space/quota abort: verify bytes **and inodes**, Docker storage and
  bind-mount filesystem quotas, retain controlled checkpoint evidence, then
  bound retention. Do not blindly rerun cleanup with its old hardcoded
  checkpoint/default report or delete the last valid branch.

## 9. Prioritized next work

1. Restore/test Docker and host postprocessing on the new computer, verify
   checksums, storage/inodes, wall-clock logging and physical core count.
2. Audit `baseline_cache_decision()` against **the cached mesh's proven
   backend**, not the requested backend. The latest reuse copied a snappy mesh
   into a body-fitted validation lineage. Revalidate the baseline on target
   mesh before target-mesh gain/model agreement. Add regression tests.
3. Investigate why tiny remeshed perturbations shift CL by ~.15--.2 and produce
   negative stall slope despite low shear separation. Test same-backend seed
   transport, target-backend baseline, 2-D boundary/solver residual behavior,
   wall spacing and mesher connectivity changes.
4. Use a storage-safe, bounded experiment to compare snappy-only and hybrid
   **end-to-end validated lift gain per wall-hour**, not just checkMesh or
   cell count. Keep strict branch, fairness and adjoint contracts fixed.
5. Only if that is resolved: expand local trust after agreement, revisit
   active fairness/bounds, increase remesh cycles. Do not relax guards solely
   to accept a higher transient/deformed-mesh lift.
6. Independent refinement/URANS/multiple-start verification before publishing
   any maximum-lift claim. A truly fixed-topology global multi-block grid or
   topology-preserving controlled IDWarp rebase remains future work.

No MCP monitor/server was installed for this project. MCP was discussed as
potential persistent run-state access, not as a replacement for the adjoint,
mesh or validation algorithm. The current product rule is launch a detached
script and stop until the user resumes the session.

## 10. October 5 resumption: provenance repair and bounded baseline audit

- Verified all 2,334 checksummed handoff files. SSH/Docker on jony3 work; its
  solver image ID matches the saved SHA-256 exactly. Compiled GeoGrad real and
  complex imports, DAFoam/MPhys/optimizer imports, Gmsh 4.12.1 and headless
  Matplotlib were checked. Its root mount has no quota options; bytes and inodes
  have ample initial headroom. Keep CFD on jony3: the local 15 GiB workstation
  was already using about 4.4 GiB swap.
- Reproduced the failure in the archived snappy checkpoint: a requested
  body-fitted backend and an identical active mesh/lift used to allow cache
  reuse without checking the cached mesh's origin. The new policy identifies
  snappy from the actual mesh command log, Gmsh full-quad from validated O-grid
  topology/all-hex evidence, and rejects unknown/conflicting provenance. New
  primary archives store a backend/mesh-digest record; stale digests fail closed.
- An empty `mesh_summary.json` no longer proves body-fitted provenance. Genuine
  byte-identical body-fitted CAD/FFD/strict-adjoint caches can still be reused
  across a snappy exploration lift bias. Same-backend snappy reuse still needs
  matching mesh and lift. Historical reports are not rewritten.
- Corrected model agreement to use `predicted_candidate - exploration_base`
  and `validated_candidate - target_validated_base`. Interpolation/probe lift
  predictions and failed optimizer-direction ranking use the exploration base
  too. The target baseline remains authoritative for actual recovery gain.
- Added a validation-only recovery entry point and `VALIDATION_BASELINE_ONLY=1`
  (forces a fresh baseline solve even if a cache is eligible). It uses saved
  cycle-2 base CAD/FFD and primary fields with the unchanged stall, separation,
  fairness, convergence and objective-adjoint policy. It does not begin the
  usual post-recovery optimization. The original fairness reference matches the
  saved recovery reference byte-for-byte.
- First long experiment: remesh this unchanged snappy-origin geometry on Gmsh,
  map the preserved primary fields and establish whether a restartable target
  baseline exists. Candidate comparison and optimization wait for that result.
  Use an isolated remote snapshot; retain failed reports and immutable restart
  evidence. Memory is limited by Docker (48 GiB, swap total also 48 GiB), and a
  detached monitor records memory/storage/time and stops on resource limits.
  No retention cleanup deletes scientific evidence. This baseline audit
  diagnoses transfer before an optimization campaign.
- Initial audit monitor startup failed on Python 3.10's timestamp parser
  (Docker emits nine fractional digits). Its systemd stop hook stopped the
  just-launched container: exit 137, `OOMKilled=false`, no promoted lift. The
  parser now truncates nanoseconds to microseconds, with a regression test.
  Restart uses another fresh snapshot/checkpoint; preserve the first as evidence.

After this run: inspect baseline mesh quality, boundary types, mapped strict
force/residual tails, stall slope and primary/adjoint outcomes. If the baseline
fails, choose a same-backend control or diagnose branch transport before
testing candidates. If it passes, compare candidate and base on that target
mesh policy. No new lift improvement or mesh-accuracy claim is established yet.

## 11. October 5 completed Gmsh baseline audit

**Verdict: no restartable Gmsh baseline; keep the snappy checkpoint.** The job
ran on jony3 from 08:23:45.469 to 08:33:36.100 UTC (590.63 s), then exited 4
because the remeshed baseline failed primal acceptance. No optimizer,
primary-only recapture, objective adjoint or candidate sweep ran. Docker
`OOMKilled=false`; the resource monitor reports `finished`, not a guard stop.

| Measure | Archived snappy checkpoint | Fresh Gmsh block 1 | Fresh Gmsh block 2 |
| --- | ---: | ---: | ---: |
| CL at 14.82286084 deg | 3.39442918, validated | 3.25237041, unaccepted | 3.25145482, unaccepted |
| CL at 13.82286084 deg | 3.36565695 | 3.26273768 | 3.26269353 |
| One-degree lift margin (required >=0) | +0.02877223 | -0.01036728 | -0.01123871 |
| Main separation (cap .30) | .00582237 | .02602228 | .02634181 |
| Flap separation (cap .30) | .01415529 | .00363996 | .00359101 |

Facts and verification:

- All CAD profile/metadata files and FFD match the archived checkpoint
  byte-for-byte. The cache fix correctly identified `cached_mesh_backend=snappy`
  and rejected reuse on the body-fitted target despite identical active mesh,
  geometry and close baseline CL. `mapFields/cellPointInterpolate` completed
  for U, p, T, nuTilda, nut and alphat: 17,096 source cells -> 41,868 target cells.
- Both strict blocks executed both scenarios through iteration 4000. Neither
  logged the authoritative residual-convergence marker. In block 1, primary
  and probe normalized last-eight CL ranges were 5.6833e-4 and 5.4180e-4.
  In block 2, they were 4.6068e-4 (pass) and 5.5172e-4 (fail), against 5e-4.
  Slopes, continuity and the listed field initial residuals passed the force
  fallback's other bounds. The overall two-scenario convergence gate failed.
- The probe-range miss is only 10.34% over its limit, but changing that limit
  would still leave the negative lift margin. Every combination of primary
  and probe CL in the last eight block-2 printed samples has a margin between
  -0.01123871 and -0.00794087. This is a descriptive tail envelope, not a
  confidence interval or proof of physical stall. Both blocks agree on the sign.
- Gmsh produced two structured O-grids plus an unstructured quad core, 41,868
  hex cells and one cell across the span: `sym` has 83,736 symmetry faces. Wall
  patches are `main` and `flap`; farfield `inout` is a patch. Configured mesh
  gates passed: max non-orthogonality 45.50 deg, skewness 2.473, minimum volume
  1.015e-9 m3 and aspect ratio 4200.8 <=5000. Raw checkMesh failed two checks
  (aspect ratio and determinant); retain that qualification. Profile fairness
  passed; maximum cumulative curvature ratio was 1.984 against 3.5.
- Block-2 primary mean y+ was 2.356 (min .0448, max 8.592), with the model's
  wall functions enabled. This preserves the documented near-wall modelling
  concern; this audit does not isolate its contribution to the lift difference.
- Each model startup emits a duplicate `decomposePar` error because the
  workflow already pre-decomposed 16 partitions. DAFoam explicitly notes the
  existing decomposition and then solves normally. Both JSON outputs and all
  four completed time loops are present, with no `Primal solution failed!`
  marker. This startup diagnostic did not cause the final policy rejection.
- Across 19 resource samples (about 31 s apart), peak memory was 4.048 GiB of
  the 48 GiB limit, maximum case size 95,013,324 bytes, free disk >=78.5005 GiB,
  free inodes >=13,718,194. These sampled maxima cannot exclude between-sample
  peaks; Docker's hard cap stayed active and no OOM occurred.
  This measures primal-only memory; optimizer and reverse-AD peaks were not
  exercised. Keep the remote host and existing cap for subsequent work.
- Downloaded a compact, checksummed 50-file evidence package (logs, reports,
  mesh preview, CAD/FFD and boundary; no flow fields or volume mesh). Verified
  every size/digest. Independently reran `analyze_validation.py`: every verdict
  matches and numeric values agree within 1e-12 relative / 1e-14 absolute.
  Inspected the mesh preview and exported convergence/RAM PNG and PDF figures.

Interpretation: the unchanged geometry already shows a 0.14297436 lower
observed CL (4.212%) and a reversed two-angle margin after cross-backend
remeshing/branch transfer. This reproduces the earlier hybrid failure signature
without candidate deformation. It supports a mesh/model/branch-consistency
problem before optimizer step-size or fairness tuning; it does not establish
which mesh is more accurate, a physical maximum, or the definitive cause.

**Next recommended check:** a fresh snappy-only baseline audit of this same
checkpoint, initialization and policy, using the same isolated remote launcher
and resource caps. If it validates, proceed with same-backend snappy work and
keep hybrid optimization gated. If it fails, replay the exact saved snappy mesh
to distinguish remeshing/mapping from restart/solver effects. Do not loosen
stall, convergence or fairness solely to accept the Gmsh output. No new solve
was launched during this analysis.

Artifacts: local `logs/analysis/baseline_audit_20261005/` (analysis JSON,
recomputed policy report, figures, verified evidence and manifest); remote
snapshot `/home/jony/dafoamRuns/multi-element-baseline-audit-20261005T082018Z`.
Reproduce with `post/analyze_baseline_audit.py` as shown in HANDOFF.md.

## 12. October 5 authorized fresh snappy baseline control

The user requested launch of the recommended snappy-only control. It launched
at **17:19:53.459 UTC**, using a new isolated jony3 snapshot at
`/home/jony/dafoamRuns/multi-element-snappy-control-20261005T170812Z`, restoring
the explicit `latest_snappy` checkpoint and cycle-2 recovery inputs. It changes
the fresh-mesh target from Gmsh to snappy, while retaining geometry, preserved
primary fields, exact solver image, immutable fairness reference, initialization
branch and strict/stall/separation/primary-capture/CL-adjoint policy. It forces
a new baseline solve despite eligible same-backend cache reuse. No optimizer
or candidates are authorized by this launch.

Verified 35 solver, mesher-recipe, validation, template, reference and launcher
files against the completed Gmsh audit source snapshot: every digest matches.
All 62 project lightweight regression tests, static checks and handoff
integrity verification pass. The 2,482-file source snapshot and entire
transferred payload SHA-256 were also verified on jony3 before restoration.
The remote host has 121 GiB available RAM and 79 GiB free disk, with no active
Docker solver. Docker limits remain 48 GiB memory/no swap, 8 GiB shared memory,
16 core-bound ranks. The detached monitor imposes a two-hour limit, >=20 GiB
free disk, >=100000 free inodes and <=20 GiB case size.

The remote user systemd manager is functional. Its two historical failed units
include the initial timestamp incident and the completed Gmsh monitor returning
the solver's policy-rejection exit code 4; neither prevents the new supervisor.
Keep their incident evidence. Docker inspect confirms 16 ranks, the 48 GiB
RAM/no-swap cap, 8 GiB shared memory, `snappy` target backend, baseline-only
mode and required objective adjoint. Container
`db3462399ce45f60c1f4fd98dea76d7e24812511998fb12532f6e07b2adcb4e5`
and unit `dafoam-baseline-audit-20261005T171953Z` were both confirmed running.
The monitor reports `monitoring` and has written its first RAM/storage sample;
the pipeline explicitly skips the eligible cache to require a fresh solve.
Before reusing the audit container name, its previous Gmsh Docker inspection
was saved in that completed snapshot's logs. The original optimization
container and working directory remain preserved.

The control has now completed successfully; see section 13 for the analyzed
result. Source snapshot hashes and local `logs/remote_snappy_control.json`
record launch and completion. Inspect
`logs/snappy_control_launch/` for copied launch/preflight confirmation and
`logs/snappy_control_checks_20261005.log` for prelaunch checks. Analyze the
finished control before continuing optimization.

## 13. October 5 completed snappy control: baseline reproduced

**Verdict: restartable snappy baseline CL=3.3946931488, full validation passed.**
The job ran from 17:19:53.460 to 17:23:53.040 UTC (239.58 s), exit 0,
OOMKilled=false. The resource monitor finished without stopping the solver.
No optimizer or candidate sweep ran. The tiny change from the archived CL is
baseline reproduction, not shape improvement.

| Measure | Archived snappy | Fresh snappy control | Fresh Gmsh, final block |
| --- | ---: | ---: | ---: |
| CL at 14.82286084 deg | 3.39442918, validated | 3.39469315, validated | 3.25145482, unaccepted |
| CL at 13.82286084 deg | 3.36565695 | 3.36565790 | 3.26269353 |
| One-degree margin (required >=0) | +0.02877223 | +0.02903525 | -0.01123871 |
| Main separation (cap .30) | .00582237 | .00582129 | .02634181 |
| Flap separation (cap .30) | .01415529 | .01420032 | .00359101 |
| Primary capture / CL adjoint | Passed | Passed | Not reached |

Verification and interpretation:

- The pipeline explicitly forced a fresh solve despite an eligible snappy
  cache. New mesh generation is present in `mesh.log`; all CAD/metadata/FFD
  files and the complete archived mesh directory are byte-identical to the
  preserved checkpoint. Mesh digest is
  `0bdba560ca08af6603c294d9053a730ef2c9825c2b6c4f2962aea799e760db2a`.
  `mapFields` completed from 17,096 source cells to 17,096 target cells.
  Root mesh/fields and the high-lift scenario archive match `case_state/`;
  U, p, T, nuTilda, nut and alphat are present and checksummed remotely.
- Both scenarios met the actual 1e-7 residual criterion in the first strict
  block: primary iteration 1245, residual 9.95656e-8; probe iteration 2786,
  residual 9.97618e-8. The normalized last-eight CL ranges were 2.9373e-5 and
  2.3474e-5, far below the 5e-4 range bound. The report's force-fallback
  `satisfied=false` is expected: that fallback requires reaching iteration
  4000, whereas the authoritative residual criterion stopped both early.
  No stall, convergence, separation or fairness threshold was relaxed.
- Primary-only recapture CL=3.3946634223 differs by -2.97265e-5 from strict CL,
  well within .002. Its archived inlet angle is 14.8228608413 deg, consistent
  with the requested primary angle within .001 deg. Recomputed capture passes
  every check. Root fields were restored from this verified high-lift archive
  after adjoint execution; the lower-angle shared-solver tail is not the
  restart state.
- The high_lift.aero_post.CL objective adjoint converged in 188 GMRES
  iterations with PETSc reason 2. Logs report residual tolerance satisfied;
  all 28 returned design-variable derivative components are finite. This
  validates adjoint completion on this state, not independent gradient accuracy
  or constraint-adjoint/complete-optimization behavior.
- The regenerated mesh has 17,096 cells: 16,088 hexes, 116 prisms, 892
  polyhedra. Main/flap are walls, sym is symmetry with 34,192 faces, and inout
  is a patch. Max non-orthogonality=39.5128 deg, skewness=1.00497, aspect
  ratio=315.811 and minimum volume=8.58484e-8 m3. Raw checkMesh still fails
  determinant/concavity checks, matching the archived mesh; numerical
  acceptance does not resolve those findings. Primary mean y+=56.6117
  (min 3.5777, max 351.24), compared with Gmsh 2.356. Different near-wall
  resolution under the same wall-function setup is a concrete modeling
  difference, but its causal contribution to the lift shift is unisolated.
- Profile regularity and immutable-reference fairness passed, with maximum
  cumulative curvature ratio 1.98368 <3.5. The fairness reference was retained.
  Model agreement correctly reports actual gain 0: baseline-only control has
  no improving candidate. Its generic `shrink/no_required_fresh_mesh_gain`
  label does not mean this baseline validation failed.
- Fresh snappy CL differs from the archive by +.0002639705 (+.00777658%).
  Gmsh differs from this fresh validated control by -.1432383300 (-4.21948%).
  All 2,481 shared snapshot paths match byte-for-byte except HANDOFF.md and
  the two documentation files; source commit, solver, mesher recipes,
  validation policy, templates and fairness reference match. The added
  postprocessing file in the snappy snapshot does not participate in the solver.
  This supports a mesh/backend/branch-transfer consistency problem in the
  hybrid path, rather than inability to restart the saved snappy branch. It
  does not identify the definitive physical cause or the more accurate mesh.
- Across eight samples, peak RAM=5.265 GiB of the 48 GiB hard cap, maximum
  case size=75,635,909 bytes, free disk >=78.41537 GiB, free inodes >=13,713,576.
  The samples include the objective-adjoint phase. Between-sample peaks and
  full optimizer/other-adjoint memory are unmeasured; retain remote execution,
  the existing cap and resource monitor.
- Verified the 257,800-byte evidence archive SHA-256 and all 42 payload-file
  sizes/digests. Independently recomputed primal/capture policy reports,
  reproducing verdicts and numbers within 1e-12 relative / 1e-14 absolute.
  Reverified the prior Gmsh evidence and regressed every existing Gmsh analysis
  field. The analyzer now accepts snappy log/boundary evidence and overlays
  the Gmsh comparison. Inspected the PNG and saved a standalone PDF. All 62
  lightweight tests, static checks and immutable handoff verification passed.

**Next recommendation:** continue a bounded same-backend snappy optimization
from this new explicitly validated checkpoint, preserving the original
analytic fairness reference and all fresh-mesh/stall/separation/adjoint guards.
Keep hybrid continuation gated. The unchanged-geometry control regenerated
the exact saved mesh; it does not yet test topology changes caused by shape
perturbations. Independent mesh/near-wall/refinement validation remains needed
for aerodynamic-accuracy or maximum-lift claims. No further CFD run was
launched during this analysis.

Artifacts: `logs/analysis/snappy_control_20261005/` contains verified compact
evidence, analysis/comparison/verification JSON, recomputed acceptance and
PNG/PDF figures. `collect_evidence.py` records the collection method;
`verify_reports.py` reproduces verification. The remote candidate is
`/home/jony/dafoamRuns/multi-element-snappy-control-20261005T170812Z/stages/current_joint_run_20260901T091641Z/02_joint/remesh_validation/candidates/shape_baseline/`.
Its CAD/FFD and verified primary `case_state/` constitute the runnable
checkpoint. Local `restart_checkpoint.json` and
`logs/latest_validated_snappy_control.json` record location, mesh and field
hashes. Retain the remote snapshot; local compact evidence omits volume meshes
and flow fields. The immutable handoff bundle remains unchanged.

## 14. Snappy reference decision and force-convergence proposal

The convergence proposal below is historical. The user's later decision and
implemented reporting policy are in section 15; snappy remains the reference.

The user explicitly selected snappy as the reference and ended further
alternative-mesher work. The active numerical reference remains the October 5
snappy control: CL=3.3946931488, AOA=14.82286084 deg, exact primary checkpoint
and fairness reference in section 13. Updated AGENTS.md and HANDOFF.md so
future sessions follow this decision. The generic audit launcher now defaults
to `snappy`; exploration/validation/recovery already default to snappy in the
general workflow. Keep historical evidence and the exact existing solver image
without beginning another mesher experiment or rebuild.

The user asked whether to implement force convergence. **Recommendation: add
CL/CD stability as an additional validation check alongside the existing
strict residual/continuity and objective-adjoint contract.** This is a
proposal; no force acceptance or solver stopping policy was changed and no
simulation was launched for this assessment.

What exists now:

- `runScript.py` enables native CL standard-deviation/slope stopping for cold
  `run_model` initialization: minimum 1500 iterations, trailing 25% window,
  std tolerance .002, slope tolerance 1e-5. Native force stopping is disabled
  in strict solves/optimizer evaluations, which use residual target 1e-7.
- `post/analyze_validation.py` already has a CL-only bounded fallback: eight
  printed samples, range divided by max(1, abs(mean(CL))) <=5e-4, slope per
  printed sample with the same normalization <=1e-4, continuity <=1e-6 and
  relevant field residuals <=1e-5, both scenarios, no primal failure marker.
  This fallback requires reaching iteration 4000. It therefore reports false
  for a residual-converged run stopping earlier even when its force tails are
  stable. That is the meaning of the snappy control's fallback flag, not a
  failed force-convergence measurement.
- Native force stopping and external fallback use different windows, slope
  units and normalization. Do not transfer tolerances between them directly.
  In particular, the fallback's denominator floor makes a CD coefficient
  below one effectively use an absolute range, rather than its fractional
  change. Define CL and CD scales separately before enforcing new thresholds.

Measured on existing snappy evidence (no CFD rerun):

| Last-eight metric | Primary | One-degree-lower probe |
| --- | ---: | ---: |
| CL absolute range | 9.97116e-5 | 7.90067e-5 |
| CL fractional range | 2.93731e-5 | 2.34741e-5 |
| CL normalized slope per printed sample | 4.43824e-6 | 3.65492e-6 |
| CD absolute range | 2.19018e-5 | 2.52734e-5 |
| CD fractional range | 7.30873e-5 | 8.70545e-5 |

These are observed tails from the residual-converged control, not universal
force tolerances or statistical error bounds. They provide a reproducible
starting point for calibration. Save actual sample iterations and analyze
drift per solver iteration; printed spacing can differ at the final sample.
Relate lift-stability tolerances to the .002 required validated gain rather
than accepting force drift comparable with the claimed improvement.

Proposed implementation scope:

1. Track both CL and CD for both operating angles. Separate tail availability,
   force stability, residual convergence and the bounded fallback in reports,
   so an early residual stop does not masquerade as a failed force diagnostic.
2. Check force range and drift on a trailing window with a minimum history,
   including residual-converged runs. Use explicit per-coefficient scales and
   actual iteration spacing. Validate against saved snappy logs before making
   it an acceptance gate. Keep the strict primal target for adjoint-driven
   optimization and all primary-capture, stall, separation and fairness checks.
3. Treat native early termination separately from design acceptance. The
   [DAFoam solver loop at the saved source commit](https://github.com/mdolab/dafoam/blob/9a201f3cdd1d7e44f4d5c2b3f3a54cae66a83be7/src/adjoint/DASolver/DASolver.C)
   permits termination on either residual convergence or force statistics.
   Merely enabling native force options does not require both. Preserve the
   strict optimizer path while deciding how to combine the checks; a plateau
   in integrated forces alone is insufficient evidence about the flow state.
4. Keep only the small rolling coefficient history for online monitoring;
   avoid additional full-volume snapshots or dense field histories. Such a
   diagnostic has negligible memory relative to the CFD/adjoint state. Retain
   jony3 and the existing Docker cap for actual runs.

Artifact: `logs/snappy_force_convergence_assessment.json` records the source
log, eight-sample window, normalization and all CL/CD values. The handoff
manifest was reverified. The new launcher default is checked with shell
syntax validation; this turn has not rerun the solver or adopted a new force
policy. A separate implementation should include regression cases for stable
and drifting CL/CD, both scenarios, early residual stops, insufficient history,
changed print intervals and nonfinite coefficients.

## 15. User-selected CL-only computation convergence

This section records the initial reporting-only change. Section 16 adds
native primal stopping and updates the current acceptance behavior.

The user decided that **CL convergence alone can be sufficient**, without
continuity, residual or adjoint checks, provided the report explicitly says
the computation converged with CL only and identifies the other checks.
Implemented that classification in `post/analyze_cl_convergence.py` and as
`cl_only_convergence` in newly generated validation reports. No CD criterion
is required. Full design validation and adjoint-restart qualification remain
separate; this implementation does not change native solver stopping or the
existing full workflow's acceptance gates.

- CL convergence uses the last eight printed samples: range divided by
  max(1, abs(mean(CL))) <=5e-4 and absolute least-squares slope per printed
  sample with the same normalization <=1e-4. These reuse the existing CL-tail
  thresholds, rather than treating the measured baseline tail as a new limit.
  The standalone reporter accepts one scenario by default; integrated
  validation requires both high-lift and lower-angle probe when enabled.
  Insufficient history, a missing required scenario, drift or a nonfinite CL
  tail fail this criterion. Iteration 4000 is not a prerequisite. Sample
  iterations and slope units are saved explicitly.
- Residual, continuity and adjoint are **non-required diagnostics**. Failed or
  unavailable checks do not change `cl_only_convergence.converged=true` when
  CL is stable. The summary explicitly labels the basis as `CL-only converged`
  and lists each diagnostic status plus `not required for CL convergence`.
  Residual diagnostics use the 1e-7 convergence marker and primal-failure
  evidence; continuity uses the last sum-local value against 1e-6. Missing
  evidence is `not_checked`; explicitly skipped adjoints are `not_run`.
  Supplied adjoint logs can be `passed`, `failed` or `not_verified`.
- Fixed the workflow's skipped-adjoint metadata: an optional adjoint that
  never ran previously inherited exit status zero and appeared successful.
  It now reports `adjoint_succeeded=null`, `adjoint_status=not_run` and
  `adjoint_restart_verified=false`. The existing `restartable` flag can still
  describe a primary restart under an explicitly optional-adjoint policy;
  it must not be described as an adjoint-verified restart.

Verification used saved snappy logs and synthetic cases only. All 80 unittest
cases, remaining lightweight regression scripts and Python/shell static checks
passed; all 2,334 handoff files passed size/SHA-256 verification. Recomputed
the saved snappy report: its 14 existing primal fields agree, including 47
floating values within rel_tol=1e-12/abs_tol=1e-14. Both snappy CL tails pass;
its residual, continuity and completed adjoint diagnostics also pass. Synthetic
stable-CL cases pass with bad/missing diagnostics or failed/skipped adjoints;
drifting/nonfinite CL and incomplete required scenarios fail. CLI regressions
also distinguish a recovered pre-solve preparation error from a later adjoint
failure. No solver run, optimization or historical-report rewrite occurred.

Artifacts: `logs/cl_only_checks.log`, `logs/cl_only_snappy_reference.json`,
`logs/cl_only_examples/{synthetic.log,synthetic.json,snappy_validation.json,verification.json}`.
The synthetic example is reporting evidence, not a CFD result. Use the CLI
in `docs/MIGRATION.md` to classify another saved run; CFD remains on jony3.

## 16. October 7: native CL stopping connected to the primal

The user requested actual CL stopping before the next continuation. Enabled
the installed DAFoam native standard-deviation/slope criterion in all primal
tasks, including strict mapped validation, primary recapture and optimizer
evaluations. The default `PRIMAL_STOP_POLICY=residual_or_cl` permits residual
convergence **or** CL statistics. Residual, continuity and adjoint checks do
not veto a CL-only computation-convergence label. Full restart qualification
still reports geometry/stall/separation, primary capture and objective-adjoint
outcomes separately.

Native CL defaults are relative standard deviation <1e-4 and absolute relative
slope <1e-6 per solver iteration, on the trailing 25% of elapsed iterations.
The native normalization is abs(mean(CL)), rather than the printed-tail scale
floor. Warm solves must exceed 100 iterations and cold `run_model` starts must
exceed 1500; the policy ensures at least eight native iteration samples in the
window. These are explicit starting settings, **not calibrated error bounds**.
The original eight-printed-sample range/slope assessment remains available.
Native stop evidence can pass before eight CL samples have been printed;
reports retain the native method, statistics, units and policy instead of
pretending the sparse printed tail met the separate criterion.

Read the exact installed image on jony3 (ID
`sha256:9ad739b9ae4c3b75528726ae22302f628b7f76121e83092dbd10cdca0f0c92eb`):
the loop stops on residual OR CL statistics, but `checkPrimalFailure()` returns
zero unconditionally whenever force stopping is enabled. Added a small Python
boundary guard that rejects iteration-limit stops, premature exits, nonfinite
CL/time and existing native failures before MPhys accepts the state. Stops
exactly at endTime are conservatively rejected, including a coincident
convergence criterion. This project requires numeric startTime=0/deltaT=1;
the policy validates that time scale before using endTime as the iteration cap.
No C++ patch, image rebuild or installation was required.

New validation accepts native CL convergence only with an explicit CL-enabled
policy, complete matching std/slope stop evidence and a successful runtime
guard for every required scenario. Each scenario may stop on residual or CL;
the combined basis is `residual`, `cl_only` or `mixed_residual_cl`. The legacy
postprocessing fallback cannot override a native iteration-cap rejection.
Historical reports without this policy retain their original interpretation.
Optional skipped adjoints remain explicitly `not_run` and unverified.

The launcher forwards `PRIMAL_STOP_POLICY`, `PRIMAL_CL_STD_TOL`,
`PRIMAL_CL_SLOPE_TOL`, `PRIMAL_CL_WINDOW_FRACTION` and `PRIMAL_CL_MIN_ITERS`.
`residual` disables native CL stopping; `legacy` restores former cold/warm
thresholds, with the cold runtime guard retained. The policy is saved in
`logs/primal_stopping_policy.json`, model/optimizer settings and primal-log
headers. Small per-solve records append to `logs/primal_stops.jsonl`.
The implementation uses existing native coefficient history and scalar
checks; it adds no flow-field snapshots or volume history. Keep actual CFD
on jony3 with the established 48 GiB/no-swap cap and detached resource monitor.

Verification: all 103 unittest cases and other lightweight regression scripts,
Python/shell static checks, and all 2,334 immutable handoff files pass. Checked
the actual primal/reverse-AD compiled APIs in the saved image under a 2 GiB
memory/no-swap cap; no CFD was solved. Synthetic tests cover early CL stops,
poor diagnostics, missing/failed probe, mixed and residual-only stops,
iteration caps, nonfinite values, existing failures, rollback settings and
protection against a post-hoc fallback overriding the cap. The saved snappy
report's 14 legacy primal fields still agree, including 47 floating values
within rel_tol=1e-12/abs_tol=1e-14. Source hashes, compiled API evidence and
synthetic reports are in `logs/cl_stopping_source/` and
`logs/cl_stopping_examples/`; checks are `logs/cl_stopping_checks.log`.

No actual solver stopping time, lift reproduction or adjoint accuracy under
the changed policy has been verified. Next informative experiment: an
unchanged-geometry snappy control from the identified October 5 primary
checkpoint on jony3, comparing native stops, lift and diagnostics with the
saved residual-converged control, before the short joint continuation.
No CFD or optimization was launched during this implementation.

## 17. October 7 CL-stopping pilot: faster, validated, but the probe falsely converged

**Verdict: do not use the current native CL defaults as the sole stopping
criterion for transitional solves.** The unchanged-geometry snappy pilot
(`PRIMAL_STOP_POLICY=residual_or_cl`, seeded from the October 5 verified
primary checkpoint; snapshot
`/home/jony/dafoamRuns/multi-element-snappy-clstop-pilot-20261007T175825Z`)
ran 17:59:28–18:02:06 UTC (158.58 s, 33.8% faster than the 239.58 s residual
control), exit 0, OOMKilled=false, sampled peak RAM 8.088 GiB. Full validation
passed with CL=3.3947191939; stall, separation, capture and the CL objective
adjoint (188 GMRES iterations, reason 2) all reported passed.

| Solve | Stop iteration | CL | Residual control | Assessment |
| --- | ---: | ---: | ---: | --- |
| Block-1 high_lift | 101 | 3.39471919 | 3.39469315 (it. 1245) | Accurate only because the seed was already converged; stopped at `min_iterations`+1. |
| Block-1 stall probe | 289 | 3.33972858 | 3.36565790 (it. 2786) | **False convergence**: CL went 3.399 -> 3.351 -> 3.338 -> 3.340; the std/slope test fired at the turning point of an undershoot/recovery transient, 0.0259 (13x the 0.002 gain tolerance) below the converged value. Continuity 7.1e-5. |
| Primary recapture | 2312 | 3.39398773 | 3.39466342 | Under-converged by 7.0e-4 while still drifting (std 9.9e-5 just under 1e-4, slope 4.2e-7); passed the 0.002 capture tolerance (October 5 delta was 3.0e-5). |
| Adjoint primal (high_lift / probe) | 101 / 288 | 3.39402190 / 3.33931537 | — | Same two behaviors. |

Consequences: the lift-slope margin was overstated (+0.0550 instead of
+0.0290), so the stall guard is weakened by this policy; the per-solve
`basis` field in `logs/primal_stops.jsonl` records the policy name rather
than the criterion that actually fired, so a 2312-iteration stop is ambiguous
without the log. The non-required residual/continuity diagnostics flagged the
problem exactly as designed (`residual: not_converged; continuity: failed`),
but under the CL-only policy they do not veto. The CL objective gradient agrees
with the October 5 control within 0.30% (L2) with cosine 0.999996; the AOA
component differs by 3.4%, the shape/flap groups by <=0.5%. The adjoint is
therefore directionally robust to the 7e-4 primary under-convergence; this is
not a statement about the probe.

Interpretation: the native criterion (trailing-25% std <1e-4 and slope <1e-6
per iteration on abs(mean(CL))) cannot distinguish a converged state from a
slow non-monotonic transient at its extremum, and the slope tolerance allows
accumulated drift of order 1e-3 over a thousand iterations. Options, in
preference order: (a) require residual convergence for the stall probe and any
solve whose inlet angle changed, keeping CL stopping for warm same-angle
solves; (b) add a continuity/residual floor (e.g. continuity <=1e-6 and
`p`/`U` initial residuals <=1e-5) as a co-requirement of the native CL stop;
(c) tighten `PRIMAL_CL_SLOPE_TOL` to ~1e-7 and raise the probe minimum
iterations. Recalibrate against the saved residual-converged logs before the
next CFD run. Do not promote this pilot as the reference; the October 5
control remains the active reference. Evidence:
`logs/analysis/snappy_clstop_pilot_20261007/` (41 checksummed files,
`analysis.json`), `logs/remote_snappy_clstop_pilot.json`. No optimization
was run.

## 18. Offline calibration of native CL stopping (task 1.3) and decision (task 1.4)

**Decision (2026-10-07, task 1.4, confirmed by the user).** The production
stopping rule is **(a)+(c)**: every solve whose inlet angle changed relative
to the solver's current state (stall probe, primary recapture, adjoint probe
and every optimizer primal, because the shared solver is not reset) must stop
on the 1e-7 residual criterion; the native CL stop is permitted only on
same-angle warm solves. Defaults: `PRIMAL_STOP_POLICY=residual_or_cl`,
`PRIMAL_CL_STD_TOL=1e-4`, `PRIMAL_CL_SLOPE_TOL=1e-7`,
`PRIMAL_CL_WINDOW_FRACTION=0.25`, `PRIMAL_CL_MIN_ITERS=100` (cold starts keep
>1500). Task 1.5 implements the angle-change override at the Python boundary
(the DASolver caches the tolerances) and records the criterion that actually
fired in `basis`. On this evidence the rule keeps the stall margin and
recapture identical to residual-only and the high-lift CL within 3.6e-5
(≤2.1e-4 under the phase-shift stress), saving about 19.9% of validation
primal iterations (~24 s) and ~0 in optimization. It does not guarantee
behaviour on perturbed geometries or meshes, savings during optimization, or
safety if an angle-change solve is misclassified as same-angle. It remains
provisional until the task 1.6 confirmation pilot and a perturbed-geometry
recheck; the October 5 control (CL=3.3946931488) remains the reference.

**Implementation (task 1.5, no CFD).** Rule (a)+(c) is implemented in
`post/primal_stopping.py`/`runScript.py` and described in `docs/MIGRATION.md`
("Native CL stopping"). The boundary identifies the terminating criterion from
the solver's final statistics (not the policy name), continues angle-change
solves that stop on CL until a residual stop (rejecting like an iteration cap if
the budget is exhausted), enforces optional continuity/field-residual
co-requirements on native CL stops, and reports everything per scenario. The
default `PRIMAL_CL_SLOPE_TOL` is now 1e-7. October 7 probe trajectory
(must-reject) and the October 5 residual primary (must-accept) are unit-test
cases. The continuation (`solvePrimal` re-invocation from the in-memory state)
and `tee` capture have not run in the real solver; task 1.6 is the first test.
Cold starts compare against the uniform `0/U` seed angle (0 degrees), so they are
angle-change solves and end on residual.

**Status of the calibration below: calibration and recommendation only.** The
calibration itself left the production policy unchanged (`residual_or_cl`, std 1e-4, slope 1e-6). The rule is chosen in
task 1.4 and implemented in task 1.5. This is a calibration on **one geometry
(the October 5 snappy baseline), one 17,096-cell snappy mesh and one seed**.
It does not establish universal tolerances.

**Ground truth.** A residual-only control (`PRIMAL_STOP_POLICY=residual`,
`PRIMAL_HISTORY_INTERVAL=1`) was seeded from the October 5 checkpoint. It ran
on jony3 20:04:17–20:08:35 UTC (257.72 s), exit 0, no OOM, sampled peak RAM
6.715 GiB. It validated CL=3.3946931490, which is the October 5 value within
2.4e-10, not a new reference. Margin +0.029035; capture delta −2.97e-5; the
objective adjoint took 188 GMRES iterations (reason 2). Every solve stopped on
the 1e-7 residual criterion at the October 5 iterations: high-lift 1245, probe
2786, recapture 3767, adjoint high-lift 1358, adjoint probe 2786. Printed CL
matches October 5 within 1.9e-9, so the trajectories are deterministic.

The fresh snappy mesh differs from the seed in the last printed digit of 2 of
35,864 points (max 1.0e-12 m). Its digest is therefore `7ab48408…`, not
`0bdba560…`. Topology, boundary, CAD and FFD are identical.

Evidence is in `logs/analysis/residual_history_control_20261007/`: 49
checksummed files including `history/*.csv`, plus `summary.json` and the
remote collector `collect_evidence.py`. The run record is
`logs/remote_residual_history_control.json`.

**Method.** `post/calibrate_primal_stopping.py` replays the installed
`DASolver::loop`/`calcFuncStd`/`calcFuncSlope` logic on each solve's
per-iteration CL. At timeIndex t it uses the trailing max(2, round(f·t))
iterations, population std/|mean| and least-squares slope per
iteration/|mean|. It stops when t > min, t < endTime, and either residual or
(std < tol and |slope| < tol). Parameters come from `stopping_settings()` in
`post/primal_stopping.py`.

- **Replay check.** The October 7 pilot started from the same seed. The
  replay reproduces its high-lift stop exactly: iteration 101, CL to 12
  digits, std and slope to ≤3e-9 relative. It also fires on the probe at
  iteration 289, as the pilot did.
- **Start-state caveat.** A solve whose predecessor stops early starts from
  a slightly different state (marked `*` in the table). For example, the
  pilot probe started from the 101-iteration state, and its CL differs from
  the control's by ≤5.9e-5.
- **Path noise floor.** Residual-converged CL at the same angle depends on
  the start state by up to 3e-5: strict 3.39469315, recapture 3.39466342,
  adjoint 3.39468386. The 1e-4 recapture limit is only about 3× this floor.
- **Phase-shift stress test.** Each solve is also replayed as if it started
  k=0…1500 iterations into its own transient. The state at iteration k is a
  valid initial state with the recorded future. The test reports the worst
  stop error, which probes sensitivity to turning-point timing.

Errors below are versus each solve's residual-converged CL. Limits: probe
<1e-3 and recapture <1e-4 (task); high-lift <1e-4 (added here, advisory).

| Rule | Probe stop / error | Recapture stop / error | High-lift strict / adjoint error | Stress worst probe / recapture | Saved iterations (all / angle-change) |
| --- | ---: | ---: | ---: | ---: | ---: |
| native default (std 1e-4, slope 1e-6, >100) | 289 / −2.6e-2 | 2283 / −7.3e-4 | +2.6e-5 / −6.0e-5 | 3.4e-2 / 3.3e-2 | 74% / 69% |
| (a) residual on angle change | residual / 0 | residual / 0 | +2.6e-5 / −6.0e-5 | 0 / 0 | 20.1% / 0% |
| (b) + continuity ≤1e-6, p/U ≤1e-5 at the stop | 1600 / +4.5e-4 | 2283 / −7.3e-4 | −5.7e-5 / −1.6e-4 | 8.2e-4 / 3.9e-3 | 51% / 41% |
| (b) as a guard (reject on floor failure) | rejected | 2283 / −7.3e-4 | rejected | rejected | — |
| (c) slope 1e-7 (env-only, >100) | 1651 / +2.9e-4 | 3399 / −5.2e-5 | −1.3e-5 / −3.6e-5 | 2.7e-2 / 2.9e-2 | 42% / 28% |
| (c) slope 1e-7, >500 on angle change | 1651 / +2.9e-4 | 3399 / −5.2e-5 | −1.3e-5 / −3.6e-5 | 1.4e-3 / 3.7e-3 | 42% / 28% |
| (c) slope 1e-7, >500 everywhere | 1651 / +2.9e-4 | 3399 / −5.2e-5 | −9.4e-5 / −1.5e-4 | 1.4e-3 / 3.7e-3 | 35% / 28% |
| **(a)+(c) recommended** | residual / 0 | residual / 0 | **−1.3e-5 / −3.6e-5** | 0 / 0 | **19.9% / 0%** |

The full table, including (a)+(b), (b)+(c) and margin errors, is in
`logs/analysis/primal_stopping_calibration_20261007/calibration_table.md`.
The JSON there also holds a 480-rule sensitivity grid (std, slope, window,
minimum, floors) and the cross-checks.

Findings:

1. **CL stopping on angle-change solves is unsafe at these tolerances.**
   Transitional CL oscillates ±3.4e-2 with periods of hundreds of
   iterations, then drifts slowly. The recapture is still −7e-4 at iteration
   2000 and −1.5e-4 at 3000. Rule (c) passes the plain replay, but only
   because of where the turning points fall in this realization; shifting
   the start reintroduces 1e-2-level errors.
   - Of the 400 grid rules that pass the plain replay, 64 also keep probe and
     recapture inside their limits under stress.
   - The one that saves anything on transitional solves (slope 1e-7, 50%
     window, >1500 iterations) cuts only 454 of 6,553 probe+recapture
     iterations (about 7%). It stops the probe at 2332.
2. **Residual/continuity floors do not detect slow drift.** At recapture
   iteration 2283, continuity ≤1e-6 and p/U ≤1e-5 already hold while CL is
   7.3e-4 low. As a guard, the floors reject the pilot-style stops, so the
   validation fails rather than continuing.
3. **Same-angle warm solves wander about ±1e-4 for about 1,000 iterations.**
   Early CL stops land at 1e-5 to 6e-5. Under stress, every CL rule reaches
   1.0e-4 to 2.1e-4 on these solves (1.7e-4 for the recommended rule). That
   is small against the 0.002 capture/gain tolerances, but it exceeds the
   advisory 1e-4. A uniform larger minimum (500) is worse here (−1.5e-4),
   because it stops inside that wander.
4. **The installed code limits optimizer savings.** One DAFoam solver is
   shared by `high_lift` and `stall_probe` (`runScript.py` `Top.setup`).
   MPhys `solve_nonlinear` does not reset states, so every optimizer primal
   starts from the other scenario's fields one degree away: it is an
   angle-change solve. Under (a), CL stopping therefore saves only in the
   validation's seeded high-lift solves.
   - **Per-scenario rules are not possible through DAFoam options alone.**
     `primalFuncStdTol`, `primalMinIters` and `primalMinResTol` are cached in
     the DASolver constructor (`DASolver.C` lines 95–113), and
     `updateDAOption` (`DASolver.H` line 606) refreshes only the dictionary.
     Rule (a) therefore needs a Python-level scheme in task 1.5, for example
     the boundary re-invoking `solvePrimal` until a residual stop on
     angle-change solves, or residual-only for those tasks.

**Recommendation (for the task 1.4 decision): rule (a)+(c).**

- **Angle-change solves:** require residual convergence (1e-7). This covers
  the stall probe, primary recapture, the adjoint probe and every optimizer
  primal that starts from the other scenario's state.
- **Same-angle warm solves:** allow the native CL stop with std 1e-4,
  slope 1e-7 per iteration, 25% window and >100 iterations.

On this evidence the rule keeps probe and recapture exact (errors 0, so the
stall margin is unchanged). High-lift errors are −1.3e-5 (strict) and −3.6e-5
(adjoint), with margin errors of the same size. It saves 2,375 of 11,942
primal iterations per baseline validation: 19.9%, about 24 s at 0.0099
s/iteration. It saves ~0 in optimizer evaluations.

The honest trade-off for task 1.4 is that no tested CL rule can safely shorten
the transitional solves that dominate cost. If the per-scenario machinery is
judged not worth about 24 s per validation, `PRIMAL_STOP_POLICY=residual` is
the exact, zero-code alternative.

Do not adopt rule (c) alone, the floors alone, or a uniform larger minimum as
a production stop for transitional solves. Before any optimization this still
needs the task 1.4 decision, the task 1.5 implementation and a confirmation
pilot; it also needs a check on a perturbed geometry. Reproduce with
`python3 post/calibrate_primal_stopping.py` (about 4 minutes; `--skip-grid`
for the named rules). `post/test_calibrate_primal_stopping.py` covers
synthetic monotone, undershoot-recover and slow-drift trajectories. No CFD was
run for this calibration; the control was task 1.2.

## 19. October 8 confirmation pilot (tasks 1.6–1.7): rule (a)+(c) confirmed

**Verdict: acceptance passed; rule (a)+(c) may be used for the bounded joint
continuation.** The October 5 control (CL=3.3946931488) remains the
reference; this pilot is not promoted. One geometry, one mesh, one seed: no
optimization gain and no global maximum claim. The perturbed-geometry recheck
required by section 18 is still open. The first optimizer cycles of the
bounded continuation are the natural place to check it: every primal there is
an angle-change solve and must end on residual.

Run: unchanged-geometry snappy baseline, production defaults
(`residual_or_cl`, std 1e-4, slope 1e-7, 25%, >100, angle-change rule
`residual`, floors off) plus `PRIMAL_HISTORY_INTERVAL=1`, seeded from the
October 5 checkpoint. Snapshot
`/home/jony/dafoamRuns/multi-element-clstop-confirmation-20261008T073422Z`
on jony3. It ran 07:34:44–07:38:50 UTC (246.37 s), exit 0, OOMKilled=false,
sampled peak RAM 5.268 GiB. The mesh is byte-identical to the seed (digest
`0bdba560…`, 0 of 35,864 points differ); CAD/FFD are identical. Full
validation passed: validated CL=3.3946932049 (+5.6e-8 vs the reference),
restartable, convergence basis `residual`. Residual, continuity and the
adjoint all passed; under the section 15 policy they are not required for the
CL-only label.

| Solve | Iterations (confirmation / residual control) | Invocations: firing criteria | Final criterion | CL error vs residual control | First-stop CL error without continuation | Final continuity |
| --- | ---: | --- | --- | ---: | ---: | ---: |
| Strict high_lift | 1310 / 1245 | 12: 11×cl, residual | residual | +5.6e-8 | −1.3e-5 (it. 124) | 3.1e-9 |
| Strict stall probe | 2836 / 2786 | 10: 9×cl, residual | residual | +2.1e-7 | +2.9e-4 (it. 1651) | 3.6e-9 |
| Primary recapture | 3803 / 3767 | 5: 4×cl, residual | residual | +2.9e-6 | −5.2e-5 (it. 3399) | 5.8e-9 |
| Adjoint high_lift (same angle) | 104 / 1358 | 1: cl | cl (allowed) | −3.3e-5 | — | 3.2e-6 |
| Adjoint stall probe | 2836 / 2786 | 12: 11×cl, residual | residual | −6.1e-7 | **−2.6e-2 (it. 291)** | 3.6e-9 |

| Acceptance (limit) | Value | Result |
| --- | ---: | --- |
| Probe CL vs residual-converged 3.36565790 (≤1e-3) | 3.36565812, +2.1e-7 | pass |
| Recapture delta (≤1e-4) | −2.69e-5 (October 5: −2.97e-5); vs residual recapture +2.9e-6 | pass |
| Lift-slope margin vs 0.02903525 (≤2e-3) | 0.02903509, −1.6e-7 | pass |
| All guards (every stop accepted, no criterion violation, stall, separation .00582/.01420, capture, adjoint) | all passed | pass |
| No iteration-cap stops | none in 40 invocations | pass |

Adjoint: 189 GMRES iterations, PETSc reason 2 (October 5 and the task 1.2
control: 188). Component-wise comparison with the October 5 gradient (section
17 method, 28 components): relative L2 difference 1.6e-3, cosine 0.9999987;
per group patchV 0.41%, mainShape 0.36%, flapShape 0.16%, flapRotation
0.07%, flapTranslation 0.05%. The task 1.2 gradient is identical to October 5
(L2 0), so the comparison is the same against both controls. The difference
comes from the only native CL stop, the adjoint high-lift primal, whose CL is
3.3e-5 below its residual value. It is half the October 7 pilot's (L2 3.0e-3,
patchV 3.4%).

Cost: 10,889 primal iterations against 11,942 for the residual control
(−8.8%). Wall time is 246.4 s against 257.7 s for the task 1.2 control with the
same print interval (−4.4%) and 239.6 s for October 5 (+2.8%, default
printing). Peak RAM 5.27 GiB (5.27 and 6.72 GiB for the controls).

Findings:

1. **The continuation and `tee` capture work in the real solver.** Four
   angle-change solves fired CL stops in 35 invocations, and every one was
   continued from the in-memory state to a residual stop. Nothing was
   rejected. Without the continuation, the adjoint stall probe would have
   repeated the October 7 false convergence: it stopped at iteration 291 with
   CL 2.6e-2 low. The first stops of the strict probe and the recapture land
   exactly where section 18 predicted (1651 / +2.9e-4, 3399 / −5.2e-5).
2. **The strict high-lift task was treated as an angle-change solve.**
   `seed_state_angle_deg` read `0/U.gz:inletValue` = 0.0°. The candidate
   case is built from `0.orig/U` (`inletValue $internalField` = (50 0 0)), and
   `mapFields` maps only the interior. The rule was therefore applied
   conservatively, with a residual stop forced. This removes the calibrated
   strict high-lift saving (1,245 → 101 iterations). The mapped interior is
   not converged anyway: initial p residual 1e-2 and continuity 3.6e-3 at
   iteration 1. Whether to read the angle from the mapped interior instead is
   an open question, not a safety defect.
3. **Each re-invocation restarts the native window, so it needs >100 more
   iterations** even when the residual is nearly met. This adds 201
   iterations over the residual control on the four continued solves
   (36–65 each). It also means a continued solve can only end on residual.
4. Projected optimization saving remains about 0. Every optimizer primal is an
   angle-change solve (section 18), so it now pays the small continuation
   overhead instead.

Evidence: `logs/analysis/clstop_confirmation_20261008/` contains 53 manifest
files (SHA-256 verified locally), `evidence.tar.gz`, `collect_evidence.py`
(run on jony3), `analyze.py`, `analysis.json` and `SHA256SUMS`. The run
record is `logs/remote_clstop_confirmation.json`. Reproduce with
`python3 -I logs/analysis/clstop_confirmation_20261008/analyze.py`. No CFD was
launched for this analysis.

## 20. October 8 joint continuation c1 (tasks 2.2–2.3): validated gain, but snappy topology jumps dominate

**Verdict: a validated gain ≥0.002 exists, but do not run another cycle
unchanged and do not apply the automatic trust expansion. Stop and
investigate the snappy remesh topology sensitivity (task 3.1) first.** One
candidate, `interpolation_4_0.78125`, passed full fresh-mesh validation with
CL=3.4043072580. That is +0.0096141 (+0.283%) vs the October 5 reference
3.3946931488, 4.8× the required 0.002. It is restartable and adjoint-verified,
and residual-converged in every scenario. It sits on the same snappy
topology family as the reference (17,084 vs 17,096 cells). Neighbouring
designs that remesh into other snappy topologies validate 0.02–0.15 lower,
or fail to converge. The remesh model error is therefore 2–15× the gain. The
October 5 control stays the reference; the candidate is recorded, not
promoted (`candidate_checkpoint.json`). This is a local steady-RANS result on
one mesh family, not a maximum.

Run: snapshot
`/home/jony/dafoamRuns/multi-element-joint-continuation-c1-20261008T165108Z` on
jony3 (host selection: 32 cores, 120 GiB available, not shared, timing
comparable). One cycle of `REMESH_MAX_MAJOR=3` plus fresh-mesh validation,
production stopping rule, seeded from the October 5 checkpoint. Docker
16:53:24–18:04:59 UTC (4,295 s), exit 0, no OOM, sampled peak RAM 8.44 GiB
(17:07:25, optimizer adjoint) of 48 GiB, free disk ≥61.5 GiB, case ≤135 MB.

**Optimizer (UNO filtersqp, 28 variables, 119 constraints).**
- Eval 0: CL 3.39465, the exploration base.
- Evals 1–3 were rejected trial steps at radius 0.1, 0.05 and 0.025. Eval 1
  hit the 4000-iteration cap at CL 3.314. Evals 2 and 3 exhausted the
  cumulative 4000-iteration budget after CL-stop continuations (4,829 and
  4,060 iterations; final residual 2.5e-7 and 1.5e-7). UNO therefore shrank
  the radius to 0.0125.
- Accepted majors, all strictly feasible:

| Major | Eval | Optimizer CL | Predicted gain | AOA (deg) | Max FFD shape (mm) | Time since previous major (s) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 4 | 3.4027850 | +0.00812 | 14.885 | 0.63 | 309 (includes 3 failed trials) |
| 2 | 5 | 3.4258559 | +0.03119 | 15.010 | 1.88 | 147 |
| 3 | 6 | 3.4477333 | +0.05307 | 15.155 | 3.00 | 148 |

- Exit: `check_planned_optimizer_exit.py`, re-run offline on the fetched
  records, reproduces the archived classification. It is a **planned
  checkpoint, not a crash**: source `lift_convergence`, reason
  `major_iteration_limit`, status `checkpoint_terminated`. The 16 rank PIDs
  received TERM, none was force-killed, and no watchdog stop was recorded.
  The UNO log ends cleanly after major 3 and the container exited 0.
- Fairness/curvature: the local second-difference fairness constraints
  became active at majors 2–3 (11 components at major 3). The slot
  perimeter constraint was active throughout. At major 3 the FFD shape trust
  bounds were reached: main ±3 mm, flap +2 mm. The cumulative curvature ratio
  against `reference/analytic_cad` (byte-identical to the stage's fairness
  reference) peaked at 2.074 (iteration 6) and 2.008 for the selected design
  (base 1.984; limit 3.5). There were no fairness rejections.

**Fresh-mesh validation (27 candidates, about 56.6 min).** Section 10
definitions apply: predicted = optimizer CL − exploration base 3.3946629;
actual = strict fresh-mesh CL − target base 3.3946931.

| Snappy family (cells) | Candidates | Fresh-mesh outcome |
| --- | --- | --- |
| **17.08k** (reference topology) | base; 4@0.5, 0.75, 0.78125 | All residual-converged. CL 3.40045 / 3.40396 / **3.40431**: actual gain +0.0058 / +0.0093 / +0.0096 vs predicted +0.0041 / +0.0061 / +0.0063 (ratio 1.42–1.52). Lift-slope margin 0.0309–0.0310 (base 0.0290). |
| 17.55k–17.60k | 4@0.7891–0.875; 5@0.125–0.1875; 6@0.0625, 0.125, 0.5; iteration 4; probe 6+ | Converged ones (5@0.125, 5@0.15625, 6@0.0625): CL 3.3772–3.3775, **actual −0.017** for predicted +0.003…+0.005. Margin 0.020–0.021; flap separation 0.028–0.029. The rest stopped at residual 1.06–1.95e-7 near CL 3.376–3.381 (6@0.5: 3.4013), and the 4000 budget rejected them. |
| 15.4k–15.95k | 4@0.7969; 5@0.1641, 0.25, 0.5; 6@0.0703–0.25; iteration 6; probe 6− | Never converged. Small steps drift to CL ≈3.26 (residual 3–8e-7 at the cap). Larger steps collapse to CL ≈2.68 (residual ~1e-5), including iteration 6 (optimizer 3.448). |
| 17,055 (own) | iteration 5 | CL flat at 3.4281 (2e-5 drift over the last 400 iterations), but nuTilda residual 1.52e-7 at 4,099 iterations, so it was rejected. Stall probe never run. **A lead, not a result.** |

- The cliff is mesh-driven. Fractions 0.78125 → 0.7890625 of major 1
  differ by 6e-5 in predicted CL. Yet the mesh jumps 17,084 → 17,591 cells
  and fresh CL drops 3.40431 → 3.38038.
- The cause is snappy's explicit feature-edge refinement. The first-pass
  marked cell count changes 7 → 9, and the extra refinement cascades through
  the later levels. Max non-orthogonality changes 39.6° → 33.1°.
- Within one family, fresh-mesh gains track the optimizer (ratio ≈1.5). The
  optimizer direction is therefore sound, and the remeshed topology decides
  the outcome. All rejected candidates had positive predicted gain.
- Selected design: full validation reran the strict pair (identical CL),
  then:
  - Primary capture: CL 3.4039741, delta −3.33e-4 (limit 2e-3; October 5:
    −2.97e-5), angle within 5e-11°.
  - Adjoint: CL objective, 182 GMRES iterations, PETSc reason 2.
  - Separation: main 0.00585, flap 0.01695 (cap 0.30).
  - Probe CL 3.37341, margin +0.03090.
  - CL-only label passed; residual, continuity and adjoint diagnostics all
    passed. Field hashes and mesh digest `ab2718a9…` were verified remotely.
    Root state equals the candidate.
- Model agreement: ratio 1.515, decision `expand` (×1.5). The trust window
  would become main 4.5 mm, flap 3 mm, AOA 1.125°, rotation 2.25°,
  translation 1.5 mm. **Do not apply this.** The ratio comes from the one
  family-consistent point, and the selected design uses 0.49 mm of the 3 mm
  window, so the window did not limit the gain. Larger steps raise the
  chance of a topology switch: every full major step failed fresh-mesh
  convergence.

**Stopping criteria (production rule (a)+(c); closes the section 18/19
perturbed-geometry recheck).** 52 guarded solves:

| Phase | Accepted on residual | Accepted on CL (same angle) | Rejected: continuation budget | Rejected: iteration cap |
| --- | ---: | ---: | ---: | ---: |
| Recapture/baseline | 3 | 1 | 0 | 0 |
| Optimizer | 7 | 1 | 2 | 1 |
| Validation | 16 | 1 (adjoint high-lift) | 10 | 10 |

- No angle-change solve was accepted on CL, so the rule held on 26
  perturbed geometries. Every CL stop on an angle-change solve was continued.
- Budget rejections end at residual 1.06–2.5e-7 and are equivalent to what a
  residual-only solve would do: the trajectory is contiguous and the cap is
  the same 4000. One invocation can overshoot the cumulative budget (4,829).
- The binding constraint is the 4000-iteration cap with the 1e-7 residual
  on mapped fresh topologies. Angle-change validations need 2,700–4,000
  iterations, and nuTilda is the last residual to fall.

Cost:
- Optimizer phase about 724 s: baseline 33 s, three failed trials 248 s,
  then about 147 s per accepted major (high-lift and probe primals plus the
  adjoint).
- Validation phase 3,396 s: screened candidates 100–162 s each (median
  116 s, mesh plus strict solve); finalist primary plus adjoint about 234 s.
- The cached snappy baseline was reused (provenance proven, ΔCL 3.0e-5).

**Recommendation.**
1. **Stop and investigate before cycle 2.** Run task 3.1 with these
   families as natural experiments. Make snappy topology insensitive to
   sub-millimetre shape changes, for example by fixing feature-refinement
   levels and regions or by morphing the reference mesh for small steps.
   Alternatively, compare candidates only within a declared mesh family.
2. Decide the validation budget. Options: raise endTime for fresh-mesh
   validation, or accept a CL-only label for screening on mapped meshes
   (section 15) while keeping the strict residual for the finalist.
   Iteration 5 (CL 3.428, unvalidated) is the test case.
3. If a cycle is run before that, start from the validated candidate (user
   decision), keep or shrink the trust window, and override `expand`.

Evidence: `logs/analysis/joint_continuation_c1_20261008/`:
- `evidence/` (672 files) and `evidence.tar.gz` (sha256 `79e589c2…`);
  `evidence_manifest.json` was verified locally.
- `collect_evidence.py` (run on jony3), `analyze.py` and `analysis.json`.
- `candidate_checkpoint.json`, `planned_optimizer_exit_recheck.json` and
  `final_docker_inspect.json`.
- `dashboard/optimization_dashboard.{html,png}`, regenerated offline from
  the fetched HST. Its shape panel is empty because the local Docker shape
  export is unavailable.
- `SHA256SUMS`.

No CFD was launched for this analysis.

## 21. October 8 ±3 mm perturbation pair (task 3.1c): the asymmetry is a snappy topology switch, not convergence

**Verdict.**
- **+3 mm:** stayed in the reference mesh family. It validated at
  CL=3.3953805, so ΔCL=+0.00069 vs October 5. That is inside the 0.002 gain
  tolerance, but it is −0.0028 from the adjoint prediction (+0.00350, ratio
  0.20).
- **−3 mm:** snappy switched to a coarser-main topology, and the
  flow converged to a different level. CL≈3.3000, so ΔCL≈−0.095, 27× the
  predicted magnitude. Convergence accounts for only about 1e-4 of this.
- **What the asymmetry is:** a topology effect, reproduced by an unrelated c1
  candidate in the same family.
- **What it means for gains:** a 3 mm single-control-point move can
  change CL by 47× the gain tolerance through remeshing alone. Even within
  one family, the deviation from the linear prediction (2.8e-3) exceeds the
  tolerance.

**No lift gain and no accuracy claim follows.** Both designs are probes and
are never promoted. The October 5 control (CL=3.3946931488) remains the
reference. This is one control point, one seed and one steady-RANS snappy
setup. Both runs were on jony4 with the exact image. No unchanged-geometry
control was run on jony4; deviations here are ≥8e-4 from every decision
boundary, ≫ the ≤3e-5 reproducibility floor.

**Runs.** Plan tasks 3.1a/3.1b. Each run used the October 5 checkpoint with
`mainShape[10]` (FFD ijk 6,0, lower face near the main TE) at ±3 mm. Each got
a fresh snappy mesh, mapped primary fields and baseline-only validation, with
the production stopping rule and `PRIMAL_HISTORY_INTERVAL=1`. Records:
`logs/remote_topology_perturb_main_{p3mm,m3mm}.json`.
- +3 mm: exit 0, validated.
- −3 mm: exit 4, a policy rejection. The strict high-lift solve hit the
  4000-iteration cap, so the stall probe, recapture and adjoint never ran.
  Fairness, regularity and mesh gates passed.

**(1) Mesh topology.**

| Quantity | Oct 5 ref | +3 mm | −3 mm | c1 `interpolation_6_0p0703` |
| --- | ---: | ---: | ---: | ---: |
| Cells | 17,096 | 17,097 | **15,435** | 15,400 |
| Hex / prism / poly | 16,088 / 116 / 892 | 16,089 / 116 / 892 | 14,633 / 92 / 710 | 14,604 / 91 / 705 |
| 2-D wall faces main / flap | 417 / 99 | 417 / 99 | **236** / 99 | 234 / 97 |
| Explicit-feature cells marked per pass | 9,24,40,84,182,398 | 9,24,39,30,121,282,233 | 9,19,13,55,47,97 | 9,6,29,63,110,32,4 |
| 3-D level-6 cells | 44,376 | 44,048 | 40,322 | 38,664 |
| Max / avg non-orthogonality | 39.51° / 5.06° | 39.33° / 5.05° | 39.90° / 4.68° | 39.66° / 4.67° |
| checkMesh failures | 2 | 2 | 2 | 2 |
| Mesh digest | `0bdba560` | `cb003d70` | `176a26b9` | — |

- **Mesh quality is not the cause.** The two checkMesh failures are the same
  in every mesh: small-determinant cells, which every one-cell-thick 2-D mesh
  has, and concave cells (598/586/442). Layer coverage is unchanged (main
  2.92 layers, 94–95%).
- **The cause is the snappy feature-edge cascade near the main TE.** At −3 mm
  it was cut short: 97 instead of 398 cells marked in the last pass. So 9% of
  the level-6 cells were lost. The 2-D main wall lost 43% of its faces
  (417 → 236), while the flap was unchanged.
- **+3 mm followed a different refinement path** (one extra pass) but ended
  at the same counts. It is in the same family, not the same local mesh.

The 2-D wall-face counts are a cheap fingerprint for the c1 families of
section 20:
- A: 417 / 97–99, ~17.05–17.10k cells (reference).
- B: 417 / 150, 17.55–17.60k.
- C: ~232 / 150, 15.9k.
- D: ~235 / 97–99, 15.4k.

+3 mm is in A. −3 mm is in D, which in c1 held only `interpolation_6_0p0703`.

**(2) +3 mm outcome.**

| Item | +3 mm | Baseline |
| --- | ---: | ---: |
| Validated CL (full tier, residual basis, restartable) | 3.3953805 | 3.3946931 |
| ΔCL observed / predicted | +0.000687 / +0.003499 | — |
| Observed − predicted | **−0.00281** (≥ the 0.002 tolerance) | — |
| Stall-probe CL / lift-slope margin | 3.3656590 / 0.029722 | 3.3656579 / 0.029035 |
| Separation main / flap (cap 0.30) | 0.00598 / 0.01584 | 0.00582 / 0.01420 |
| Primary capture Δ (limit 2e-3) | −2.34e-4 | −2.97e-5 |
| CL adjoint | passed, 202 GMRES, PETSc reason 2 | 188, reason 2 |
| Strict high-lift / probe / recapture iterations | 2,508 (14 invocations) / 2,823 / 3,083 | 1,245 / 2,786 / 3,767 |

Every angle-change solve ended on residual. The adjoint high-lift primal was
accepted on CL at 116 iterations; it is a same-angle solve, so this is
allowed. This is outcome B of the task 3.1 plan: same family, but
|observed − predicted| ≥ 2e-3.

The pair cannot separate the in-family remesh difference from the second-order
term or a linearization error, for three reasons:
- The odd part is meaningless, because −3 mm changed family:
  r_lin = 13.6.
- No −3 mm adjoint exists for a Hessian estimate.
- The c1 in-family multi-DV steps gave ratios of 1.42–1.52, not 0.20.

**(3) −3 mm trajectory (strict high-lift, single 4000-iteration invocation).**
- **The CL loss is a genuine flow change.**
  - Mapping briefly reproduces the old level: CL is 3.391–3.393 for
    iterations 60–200.
  - CL then falls monotonically: 3.372 (300), 3.341 (500), 3.319 (1000),
    3.303 (2000), 3.30011 (4000). CD settles at 0.2946 (reference 0.2997).
  - An exponential fit for t>2000 gives CL∞=3.30000, τ=584 iterations.
    CL∞ is 1.1e-4 below the capped value. The fit rms is 4.6e-6.
- **Tail statistics vs the native tolerances.**

  | Window | Rel. std (tol 1e-4) | Slope per iteration, absolute | Rel. slope (tol 1e-7) | Range |
  | --- | ---: | ---: | ---: | ---: |
  | Last 25% (3001–4000) | 3.9e-5 (pass) | −4.36e-7 | **−1.32e-7 (fail)** | 4.6e-4 |
  | Last 500 | 1.2e-5 | −2.7e-7 | −8.1e-8 | 1.3e-4 |
  | Last 200 | 3.5e-6 | −2.0e-7 | −6.1e-8 | 4.0e-5 |

  - The task summary's "−1.7e-7 per iteration" matches no window. The
    last-25% fit gives −4.4e-7 absolute (−1.3e-7 relative).
  - The native CL criterion never fired in 4000 iterations: the minimum
    trailing slope was the final 1.32e-7.
  - The printed-tail diagnostic says "stable": relative range 3.6e-7,
    slope 5.1e-8 per sample. With interval 1, the last eight samples are
    just eight iterations, so it is blind to this drift.
- **c1 replicate.** The c1 family-D candidate (a different shape: major 3 at
  7%) behaves the same way. It ended at CL 3.31040, −0.088 below its optimizer
  CL, with nuTilda 1.7e-7 at 4,075 iterations and the same trajectory shape.

**(4) Angle detection.** `state_deg=0.0` comes from the template
`0/U.gz:inletValue`. So the mapped strict high-lift solve was classified as
an angle change, and a residual stop was required (finding 19.2). The
evidence answers the open question of section 19: do **not** read the seed
angle from the mapped interior. Replaying the production same-angle rule
(std 1e-4, slope 1e-7, 25%, >100 iterations; `calibrate_primal_stopping`)
shows why:
- **−3 mm:** reading 14.82° would have changed nothing. The criterion never
  fires, so the cap rejection stands.
- **+3 mm:** the run actually fired a CL stop at iteration 198 (CL 3.39894).
  The angle-change rule continued it to the residual stop. Under a same-angle
  label it would have been accepted, 3.6e-3 above the converged value. That
  is a false "gain" of +0.0042 that would also have looked like a
  confirmation of the +0.0035 prediction. The phase-shift stress worst case
  is 3.7e-3.
- **−3 mm, earlier start:** a stop inside the 60–200-iteration plateau, e.g.
  starting 60 iterations in, would accept CL≈3.393 (error +0.093). That would
  completely hide the topology shift.
- **The unchanged-mesh control** (task 1.2) stays within 1.3e-5 (stress
  1.0e-4), as in section 18.

So a mapped solve on a fresh mesh is a transition solve, whatever its inlet
angle. The template-angle accident is the correct behaviour. It should be
made explicit (`mesh changed ⇒ residual required`) before anyone "fixes" the
angle read.

**(5) Residual target.** No floor appeared on this topology; convergence is
slower.
- **No floor:** p, U, nuTilda and continuity all decay at the same
  −0.76 decades per 1000 iterations up to the cap. p (7.7e-8) and U (3.6e-8)
  are already below target. The rate matches the CL time constant
  (log10(e)/584 = 0.74 decades per 1000 iterations).
- **Extrapolation:** nuTilda (2.0e-7) reaches 1e-7 at about 4,400
  iterations, the c1 twin at about 4,320. 1e-7 is attainable.
- **Why the cap was hit:** the mapped field must relax to a different
  solution, and the nuTilda transient peaks at 4e-4 near 500 iterations. On
  the reference topology it peaks at about 5e-6 (task 1.2 control, stop at
  1,245) and about 7e-5 (+3 mm, stop at 2,508).
- **What a higher budget would buy:** at the residual stop CL would be
  ≈3.3000–3.3001, a change of about 1e-4.

**Finding 9.3 conclusion.**
- The shift for a 3 mm control-point move is within the 0.002 gain tolerance
  only when snappy keeps the topology family (+3 mm: +6.9e-4). Even then the
  deviation from the adjoint prediction (−2.8e-3) exceeds the tolerance.
- When the family switches (−3 mm, family D), the shift is −0.095. That is the
  order of the historical 0.15–0.2 and of the c1 levels (−0.017 for B, −0.09
  to −0.15 or collapse for C/D).
- The asymmetry is a **topology effect**: the −3 mm CL is converged to about
  1e-4 at a level 0.095 below the reference, and an independent shape in the
  same family lands at the same level. The **convergence effect** (cap,
  residual 2e-7) contributes about 1e-4 and only explains the exit-4 label.

**Consequences.**
1. Compare fresh-mesh CL only within a declared family. Record the 2-D
   main/flap wall-face fingerprint in every validation, and flag a mismatch
   with the baseline.
2. Making the snappy explicit-feature refinement near the main TE
   topology-stable is a prerequisite for using remesh validation as a gain
   judge (section 20, item 1).
3. Raising the endTime only converts a family-D cap rejection into a
   validated ≈−0.095 result. It is not a fix.
4. Keep the conservative classification of mapped solves (item 4).

**Proposed next tasks** (not launched):
- **(a) Fixed-topology evaluation of ±3 mm, the most informative next
  test.** Run a strict primal on the IDWarp-deformed October 5 mesh. This
  separates the linearization error from the in-family remesh deviation of
  the +3 mm run. It needs a small tool, because the launcher has no
  deformed-mesh primal mode.
- **(b) Optional confirmation of item 5.** A −3 mm re-run with a raised cap.
  `system/controlDict` hard-codes endTime 4000, and no launcher variable
  overrides it. A `PRIMAL_END_TIME` override must first be forwarded through
  `launch.sh` and applied to `controlDict` before the solve. Then:
  `PREFER_HOST=jony4 PRE_LAUNCH_HOOK="migration/apply_ffd_perturbation.py
  perturbations/topology_perturb_main_m3mm" migration/launch_remote_control.sh
  topology_perturb_main_m3mm_end6000 "task 3.1d: -3 mm mirror re-run with
  endTime 6000 to confirm residual 1e-7 attainability on family D"
  PRIMAL_HISTORY_INTERVAL=1 PRIMAL_END_TIME=6000`.
  Expected: a residual stop near 4,400 iterations with CL≈3.3000. The
  stopping rule is unchanged.

**Evidence:** `logs/analysis/topology_perturbation_pair_20261008/`.
- `collect_evidence.py` (run on jony4 through the registry ssh args).
- `evidence_{p3mm,m3mm}.tar.gz` and `evidence/` (59 + 42 files, each with
  its own SHA-256 `evidence_manifest.json`). Large solver and pipeline logs
  are kept as their last 3,000 lines (`*.tail3000`). There are no volume
  fields.
- `analyze.py`, `analysis.json`, `summary.md`, `cl_cd_trajectories.png`,
  `residual_trajectories.png` and `SHA256SUMS`.

Reproduce with
`python3 -I logs/analysis/topology_perturbation_pair_20261008/analyze.py`. No
CFD was launched for this analysis.

## 22. October 8–9 snappy refinement meshes (task 3.2): mesh only, no CFD

`MESH_REFINEMENT_LEVEL_OFFSET` (-1/0/+1, default 0) shifts every snappy
feature, surface and region level. Layers follow through `relativeSizes`.
Implementation and launch rules are in `docs/MIGRATION.md` section 11. The
three meshes of the October 5 geometry were generated on jony3 in the exact
image; no solve was run.

| Offset | Cells | Main/flap wall faces | Max non-ortho | Max skewness | Max aspect | Layer coverage main/flap | Est. mean y+ |
| --- | ---: | --- | ---: | ---: | ---: | --- | ---: |
| -1 | 8,439 | 208/75 | 34.3 | 1.55 | 162 | 91%/85% | ~95 |
| 0 | 17,096 | 417/99 | 39.5 | 1.00 | 316 | 94%/89% | 56.6 (measured) |
| +1 | 49,297 | 834/298 | 46.7 | 2.77 | 393 | 99%/98% | ~24 |

- Offset 0 is byte-identical to the October 5 mesh (digest `0bdba560…`).
- Every level fails only the raw determinant check (all cells, an artefact of
  the 2-D extrusion) and the concave-cell check (2.4–3.5% of cells), as the
  reference does.
- The main element refines self-similarly: its wall-cell distance halves
  exactly. **The flap does not.** At offset 0, part of the flap stays at the
  min surface level (99 faces versus ≈150 at full max level), so the
  effective flap ratios are ≈1.3 and ≈2.9. Snappy's resolution-dependent
  min/max surface-level choice makes the reference mesh the odd member, the
  same mechanism class as the section 21 topology switch.
- A -1/0/+1 CL set is therefore not a uniform-ratio family. Report CL per mesh
  and do not Richardson-extrapolate unless the recipe is made flap-consistent
  (a user decision).

The three residual-only controls (`refine_m1`, `refine_0`, `refine_p1`) are
prepared in `logs/tasks/3.2.md` and not launched. Evidence:
`logs/analysis/refinement_meshes_20261008/` (`summary.md`, `analysis.json`,
previews).

## 23. October 9 plan review: stable optimization needs a trustworthy gain measurement

**Assessment.** The executed plan established a reproducible, restartable
two-element baseline and one validated improvement. It has not yet established
stable repeated optimization or mesh-independent lift gains. The reference is
still October 5, CL=3.3946931488; c1's selected CL=3.4043072580 is +0.0096141
(0.283%), not promoted. The c1 optimizer endpoint CL=3.4477333 is not a
validated improvement. Keep snappy, the exact solver image, mapped primary
branch, and immutable analytic fairness reference.

All 22 tasks are marked done in `logs/tasks/status.json`, but task completion
does not close every scientific question. Task 3.2 produced meshes, not a
refinement result; 4.3 still needs its CFD confirmation; 3.3 ran but had no
scientific analysis task. Completed controls and the behavior-preserving
refactor are useful foundations. Repeating c1 unchanged would spend most time
recovering from the same mesh discontinuities: its validation took 3,396 s
versus about 724 s in optimization (section 20).

**New saved-result check: task 3.3.** Read eight compact report files from
jony4's `multi-element-cold-branch-diagnostic-20261008T224134Z` and verified
their transferred SHA-256 hashes. The job finished exit 0, without OOM:

| Quantity | Mapped branch | Generic cold start |
| --- | ---: | ---: |
| CL | 3.3946932049038594, fully validated | 3.32237237417 at the cap, unvalidated |
| Stop | Residual, primary/probe | Iteration 4000, native guard rejected |
| Probe CL / margin | 3.36565811555 / 0.02903508935 | Not obtained |
| Primary recapture delta | -2.6922e-5 | Not obtained |
| Objective adjoint | Passed | Not obtained |
| Last field residual maximum / continuity | See saved per-scenario records | 1.84185e-4 / 1.01880e-5 |

The cold task returned 1; the containing workflow correctly returned 0 because
this diagnostic is non-vetoing. `cold.json` is empty and `cold_diagnostic.bounded`
is false, so that flag does not establish a physical loss of boundedness or
excess separation. No successful cold result exists. A capped CL 0.07232 below
the mapped value does **not** demonstrate a second converged branch. The
mapped result agrees with task 1.6 to the reported digits on jony4; it is also
useful evidence of cross-host baseline reproducibility, not comparable timing.

The cold report labels its last eight printed samples CL-only converged, while
the native trailing-25% std/slope test fails. This is consistent with the
current independent reporting policy, but highlights its sampling dependence:
with printing every iteration, the diagnostic sees just eight iterations.
Preserve the CL-only label's independence from residual/adjoint outcomes;
propose an iteration-based CL window and explicit method/version, with replay
tests at print intervals 1/10/100. Do not silently reinterpret old reports.

**Code findings and proposed regression cases (not implemented).**

| Priority | Evidence in current code | Proposed change and test |
| --- | --- | --- |
| P0 | `post/primal_stopping.py:PrimalStoppingBoundary` tracks angle only. A mapped candidate currently requires residual convergence because template `0/U` says 0 degrees, not because remapping was recognized. | Track mesh coordinates/connectivity, geometry revision, field mapping/restoration, and operating-condition changes explicitly. Same angle on a new or deformed mesh must be a transition solve. Test same-angle remap, shape-only change, unknown state, rejected solve, scenario switch, and unchanged warm solve. Use section 21's +3 mm false stop as the real-data regression. |
| P0 | `post/model_agreement.py:validation_points` includes only restartable candidates; `agreement_decision` expands using the best ratio alone. Exact offline c1 replay still returns `expand`, ratio 1.515147. | Separate candidate acceptance from radius expansion. Require adequate use of the normalized trust radius plus evidence that nearby trials are comparable and reliable. Include failed trials and mesh-family changes in the decision. Replay c1: retain its candidate but disallow expansion. Test good ratio with an interior step, changed family, small predicted gain, and a genuine successful boundary step. |
| P1 | The stopping wrapper checks cumulative budget only when deciding whether to continue a CL stop. | A scripted CL stop at 3900 followed by residual convergence at 500 returns success at cumulative 4400 with cap 4000. This is a reproduced contract gap, not an observed CFD failure. Specify hard-budget versus bounded-overshoot semantics; test both residual and CL terminal cases, exact cap, exhausted budget and failed native calls. Record compute-budget outcome separately from physical convergence. |
| P1 | `baseline_cache_decision` checks CAD/FFD, backend, mesh, lift and refinement offset, but has no complete solver/recipe/policy identity. | Key qualification by solver image, full meshing recipe, flow settings, acceptance policy and fairness reference as well as mesh/state. Test a changed snappy dictionary at offset 0 and tightened policy against an otherwise eligible cache. Keep usable seed fields distinct from a reusable validation certificate. |
| P1 | `runScript.py` validation computes the CL objective adjoint only; `check_totals` uses one absolute step 1e-3 for variables with different units. | Add configurable, scaled directional derivative/Taylor checks with independent restored primal seeds and residual-only solves. Cover objective, probe margin, custom separation response, clearance and active geometric constraints. Existing curvature unit tests do not establish the full CFD Jacobian's accuracy. |
| P1 | The 518 refactor fixture cases demonstrate equivalence, not scientific correctness or an entire shell workflow. | Add an isolated scripted integration path covering screening rejection, backtracking, finalist adjoint failure, primary restoration, checkpoint/resume and the first IJW CSV/trust update. Verify failure cannot promote probe fields or reset cumulative fairness. Retain the required real control. |

**Recommended experimental order.** These are proposals, not a launch or a
change to `tasks/plan.json`. New numerical thresholds below are suggested
acceptance targets, not established universal tolerances.

1. **Confirm the refactored baseline path.** Use `workflow_steps_confirmation`
   from HANDOFF with the October 5 seed. Require its existing report-schema,
   CL, probe, recapture, guard and adjoint criteria. The independent local
   checks already pass; this closes the solver-image/runtime gap. A passing
   baseline control alone does not cover IJW or backtracking.
2. **Check derivatives on fixed connectivity before changing the mesher.**
   Deform the October 5 snappy mesh with IDWarp and evaluate `mainShape[10]`
   at ±3, ±1.5 and ±0.75 mm, beginning with the smallest pair. Restore the
   same verified starting state for each solve; inspect warped mesh quality
   and require residual convergence. Compare central differences to the
   adjoint and check that first-order Taylor error decreases approximately
   quadratically until solver noise dominates. A useful provisional target
   is 1–5% directional agreement on well-resolved nonzero derivatives;
   report absolute errors and noise for near-zero components. Extend only
   after that passes to a flap-shape direction, AOA, rotation, both translation
   directions, and the c1 step. This separates differentiation/nonlinearity
   from fresh-mesh error; it is not a replacement for snappy validation.
3. **Stabilize snappy resolution around both trailing edges and the slot.**
   First run mesh-only variants, one conceptual change at a time: equal
   surface min/max levels; then an explicit local refinement volume that
   covers the allowed local motion; inspect the feature-edge cascade.
   Preserve geometric feature snapping and layer quality. Measure patch-face
   counts, local resolution, layer coverage, connectivity and CAD fit, not
   just total cells. Reuse ±3 mm and c1 fractions 0.75, 0.78125, 0.7890625,
   0.796875 as discontinuity probes. Equal counts do not prove equal topology
   or aerodynamic accuracy, and snappy cannot be assumed to guarantee fixed
   connectivity. Re-solve both base and candidate for every changed recipe.
   Compare paired fresh-mesh gains to fixed-connectivity gains; an initial
   target is discrepancy below 5e-4, comfortably below the 0.002 gain rule.
   A changed family triggers investigation, never selective deletion of bad
   results. Restricting comparisons to a family is temporary containment,
   not a way to find the physically best mesh family.
4. **Test gain robustness, not only baseline CL under refinement.** The
   prepared -1/0/+1 meshes remain useful sensitivity tests, but the flap is
   not a uniform refinement family. Evaluate the baseline **and** c1 candidate
   on each declared mesh recipe with the same branch and residual policy.
   Report `CL(candidate, mesh) - CL(base, mesh)`, plus pressure/friction
   distributions, slot/wake resolution, actual per-element y+ distributions,
   and layer coverage. Do not impose a universal y+ cutoff on the installed
   Spalding wall function, or claim Richardson convergence from the present
   family. Proposed gate: gain stays positive and fine/medium gain variation
   is below 0.002; if not, numerical uncertainty still dominates the decision.
   The prepared residual-only controls use the already authorized 8000 cap.
5. **Resolve branch sensitivity with continuation.** Preserve task 3.3's
   failed cold start. Compare mapped, cold and low-AOA continuation seeds on
   identical geometry/mesh; sweep AOA up and down in 0.25–0.5 degree steps
   around the operating point, keeping a checkpoint for each converged state.
   Compare CL, pressure and separation, and distinguish hysteresis from
   unfinished transients. The two-point rising-slope guard alone does not
   locate CLmax. A higher cap for the cold diagnostic is informative only if
   its history supports ongoing convergence. Use time-accurate validation of
   finalists if steady states remain ambiguous; cold success need not become
   a new production veto.
6. **Demonstrate repeated operation before a larger campaign.** Once the
   measurement and derivative tests pass, run a bounded continuation with
   conservative trust windows. Exercise at least three remesh/restart cycles
   and one deliberately interrupted validation/resume in an isolated copy.
   Require no accepted loss relative to the comparable baseline, exact
   checkpoint provenance, unchanged cumulative fairness, and agreement of
   resumed versus uninterrupted results within measured solver tolerance.
   Record full optimizer constraint derivatives, active bounds and an
   optimality measure when available. Report stagnation, mesh mismatch,
   budget exhaustion and local constrained convergence separately. Only then
   compare multiple starting designs under the same policy. This can support
   a best validated local result, not a global physical maximum.

For efficiency, reducing failed candidate validations is the first target.
The measured CL-stopping control saved 4.4% wall time against the matching
residual-history control (section 19), whereas about 79% of c1 wall time was
validation. Independent scenario state caches/solver instances are a later
performance experiment, requiring shared-state correctness and full-Jacobian
memory checks; they do not make a changed-geometry state CL-safe by themselves.
Keep gain per wall-hour and rejection cause/cost, rather than raw optimizer CL,
as campaign diagnostics. Do not enlarge the iteration budget simply to hide
topology-induced lift loss.

**Verification and artifacts.** `bash migration/check_project.sh` passed:
222 unittest cases plus the other lightweight scripts, Python/shell static
checks and 2,334-file original-bundle verification. The October 9 bundle also
passed all 37 payload size/SHA-256 checks; all 672 c1 evidence files were
reverified. No new solver, mesh or optimization
run was launched, and no numerical policy or checkpoint was changed.
`logs/analysis/project_review_20261009/` contains `project_checks.log`, the
eight cold-diagnostic report files with remote source/hash manifest, and
`review_probes.json` with reviewed source hashes. Reproduce offline probes:

```bash
python3 logs/analysis/project_review_20261009/reproduce_review.py
```

External technical cross-checks support the proposed methods, not the case's
numerical outcomes: [DAFoam derivative-checking documentation](https://dafoam.github.io/get-started-runscript.html)
describes adjoint versus central finite differences;
[OpenFOAM castellation controls](https://doc.openfoam.com/2312/tools/pre-processing/mesh/generation/snappyhexmesh/castellation/)
document explicit features, min/max surface levels and volumetric refinement.
Use the pinned local solver implementation when developing the tests; current
online documentation does not replace the saved image's version contract.

## 24. Adaptive topology successor plan — October 9, 2026

The user requested a complete plan, per-task LLM model/effort, sequential
execution script and useful file/folder encapsulation. The deliverable is
[`tasks/adaptive_topology/README.md`](../tasks/adaptive_topology/README.md),
with 36 ordered tasks (27 agent tasks and 9 detached job tasks), individual
prompts, machine-readable plan, proposed policy and implementation contracts.
`tasks/run_adaptive_topology.sh` is the entry point. The completed original
plan and its progress are preserved; this plan has separate runtime state.

The proposed outer controller has OPTIMIZE, SUSPECT, EXPLORE, STABILIZE,
REBASE and HOLD states. It retains snappyHexMesh as the reference, diagnoses
solver/gradient/branch failures before blaming topology, explores a bounded
recipe set and resumes local optimization only with a qualified working
model. Compare candidate-minus-baseline lift on each matched numerical
model. Never choose a recipe because it gives the largest absolute CL,
count a mesh-policy offset as design improvement, or reset immutable fairness
constraints during rebase. See `architecture.md` for module and state contracts.

The sequence covers reference reproduction; transition/budget and identity
fixes; fixed-connectivity objective/constraint derivative tests; mesh-only
recipe screening and paired CFD; controller implementation and interruption
tests; a real recovery pilot; repeated cycles/restart equivalence; paired
refinement and branch/incidence diagnostics; bounded multi-start lift
optimization; portable packaging and final audit. A safe HOLD demonstrates
operational protection, but does not qualify successful topology recovery.
No globally maximal physical lift is claimed by this local steady-RANS plan.

Opus high/xhigh is assigned to numerical design and scientific reviews;
Sonnet high to implementation under explicit contracts, tests and packaging.
Job tasks use deterministic scripts without an LLM. The installed Claude
Code CLI supports the required flags; account/model access and paid inference
were not tested. Model aliases are recorded per attempt and may be overridden
with an available full model identifier.

The runner enforces dependencies, attempt/contract identity, explicit acceptance
checks, hashed required outputs, project checks and separate `go: true`
scientific decision files. Jobs require a matching, freshly read terminal
monitor before advancing. Diagnostic exit 4 is execution evidence only;
the subsequent analysis must independently qualify the science. Unknown
launch state cannot trigger an automatic replacement. Attempts and failures
are retained; retries use unique labels. Long jobs launch and return, and the
user resumes with `advance` after completion. Proposed thresholds and caps
are not validated numerical results; T00 freezes their interpretation.

This preparation does not implement the adaptive CFD controller, change the
solver policy, promote c1, or launch any task. Implementation and scientific
qualification are the work assigned by the plan.

Preparation verification passed: all 250 project unit tests (including 28
runner regressions), static checks, both bundle manifests (2,334 and 37
files), local doctor, plan lint and dry-run/no-state checks. Source snapshot
inventory includes every new package file. The runner tests use temporary
workspaces, fake CLI and mocked SSH; paid inference and real remote execution
remain untested. Evidence and package hashes are in
`logs/analysis/adaptive_topology_plan_20261009/verification.json` and adjacent
logs. No new task state was created.

## 25. November 10 fixed-connectivity derivative study (adaptive topology T08/T09): gate NO-GO

**Execution (T08).** On jony3 the study ran 925.5 s, exit 4 (`completed_diagnostic_rejection`), no OOM.
`base` and `adjoint` completed. All six `mainShape[10]` evaluations and both return-path noise cases were
rejected by the study's own declared invariant (exact nominal domain bounding box). `gate-main10` then
stopped the remaining 42 cases. Flap shape, AOA, flap rotation, both flap translations and c1 have no data.

**Independent assessment (T09).** Gate: `logs/analysis/adaptive_topology/derivatives/summary.json`, `go: false`.
- **Evidence.** Full raw logs and records were fetched read-only (103 files; remote SHA-256 match). The
  script `independent_assessment.py` uses its own log parser; it agrees with the generator's JSON to 7.7e-12.
- **State and mesh.** Read-only remote hashing shows `constant/polyMesh` (16 files) and `0/` byte-identical
  to the October 5 seed in every case. Deformed meshes were measured directly (processor points against
  the seed points).

**State, mesh and numerics retained.** Each case was a fresh process from the seed. All 20 primal solves
stopped on the 1e-7 residual (maximum 3,765 iterations, cap 8000) with `Mesh OK.`. Applied increments
were exact; only FFD points 21/33 moved, by exactly h in y. The flap wall did not move, and no point moved
out of plane. Identical-start repeats are bit-identical. The T08 CL adjoint equals October 5 to a relative
L2 of 1.5e-9; that is consistency, not verification.

**The farfield moves under the production deformation.** `pyDAFoam.setMesh` calls IDWarp
`setSurfaceDefinition` with `allWallsGroup` (main, flap) only. Every other node, including the `inout`
farfield, is warped by inverse-distance interpolation with rotations (IDWarp 2.6.4 defaults:
`useRotations=True`, aExp 3, bExp 5, LdefFact 1, alpha 0.25). `runScript.py` declares only the two symmetry
planes. The source was read in the exact image without solving.

| h (mm) | max main-wall motion (m) | max farfield motion (m) | ratio |
| --- | ---: | ---: | ---: |
| 0.75 | 2.018e-4 | 2.150e-4 (+) / 2.136e-4 (−) | 1.07 |
| 1.5 | 4.035e-4 | 4.317e-4 / 4.260e-4 | 1.07 |
| 3 | 8.071e-4 | 8.707e-4 / 8.478e-4 | 1.08 |

The DAFoam-printed bounding box equals the box of the measured points exactly. Unperturbed states return
to the nominal box to 1e-12 m. The optimizer uses this warp and the adjoint differentiates it, so FD and
adjoint describe the same discrete function. Its aerodynamic effect was not measured separately.

**Noise and convergence.** High-lift CL at x0 spans 1.670e-4 over base and the two return paths: 5.6× the
policy `u_CL_path` (3e-5), below the 10× branch-suspect level. High-lift solves stop on the residual while
CL still moves by 5e-8 to 2.6e-7 per iteration; the stall-probe solves reach ~1e-9 per iteration and agree
to 5.9e-7. This slow mode, not a branch change, explains the spread. It makes the 0.75 mm pair
non-meaningful: the meaningful-signal step is ≥1.01 mm at the measured noise, against 0.18 mm at the prior.

**main10 diagnostics** (rejected legs; frozen rule, k=2, u_R = measured):

| Response | FD 0.75 / 1.5 / 3 mm | Adjoint | Status |
| --- | --- | ---: | --- |
| CL (per m) | 1.1489 / 1.2325 / 1.2378 | 1.1664 | inconclusive: e_rel 5.4/5.8% within k·u_D; Taylor order 1.87 |
| Stall margin | 0.0032 / 0.0168 / 0.151 | 0.0296 | near-zero slope, unresolved at the measured noise |
| Probe CL (diagnostic) | 1.1457 / 1.2157 / 1.0868 | 1.1368 | inconclusive (0.75 mm supports, 0.8%) |
| Main separation | −0.0238 / −0.0262 / −0.0270 | −0.0259 | inconclusive (inactive) |
| Flap separation | −0.366 / −0.407 / −0.216 | −0.457 | inconclusive, contradicted at 0.75 mm (inactive) |

CL is strongly curved: f″ ≈ −1,100 per m² and it peaks near h = +1 mm. The quadratic term reaches half of
the linear term at about 1 mm. A one-sided linear prediction is unreliable beyond a few tenths of a mm.
Because curvature dominates the Taylor remainder, the order test cannot detect a 5% gradient error at
these steps. The probe's D(h) is non-monotone even though its noise is low; the convection schemes
(`linearUpwindV`, flux-sign `upwind`) can switch, which is a hypothesis to test.

**Deterministic responses localize derivative defects** (no solver noise):
- **pyGeo DVCon chain verified.** Thickness, volume and second-difference rows match to 1e-8 or better
  (exactly linear, or Taylor order 2.000).
- **Slot GeoGrad KS.** Its total is exactly 0 for all 14 `mainShape` variables (nonzero for the flap
  groups). The forward value changes linearly, −0.13773 per m at every step. The optimizer has therefore
  never seen how main-shape changes affect slot clearance. The constraint is inactive here (0.00342 vs
  0.028406).
- **Mesh non-orthogonality KS.** Central FD is −69.79 per m at all steps, and the one-sided slopes bracket
  it. The total is −50.91, 27% smaller, on a smooth, noise-free function. The error lies in pyGeo surface →
  IDWarp `warpDeriv` → DAFoam dF/dXv, the chain CL also uses.
- **Skewness KS and `mainCumulativeFairness[0]` are kinked at the base point.** Their one-sided slopes are
  −0.0156/+0.0112 and −4.52/−5.40; the fairness adjoint equals the forward slope. Component [1] verifies
  to 1e-5 at 0.75–1.5 mm.
- **Flap thickness stations 0–2 respond to `mainShape[10]`** although the flap wall does not move. Those
  DVCon points lie in the main FFD box: a constraint-model point to review.

**Decision and requirement change.** Missing directions block, and so do the inconclusive CL and the
farfield contract violation. T09 tightens the stall-margin requirement: it must verify wherever its signal
is meaningful, because it binds at maximum lift. Elsewhere it must be consistent with u_R at or below its
prior. The measured `u_CL_path` requires a policy version bump at re-preparation (reason recorded in the
gate).

**Recommended repair** (small, no optimization):
1. Check the derivative chain without CFD (check_totals and IDWarp derivative verification) for slot KS,
   nonOrtho and fairness.
2. Decide the farfield explicitly. Recommended: keep the production warp; amend the gate to check z extent,
   connectivity, nominal unperturbed states and bounded recorded farfield motion.
3. Use a recorded tighter diagnostic residual, for example 1e-8, at about 500–1,250 extra iterations.
4. Run a ~30 min main10 pilot.
5. Only then re-prepare and rerun all seven directions.

No global or physical claim follows: this is the local discrete steady-RANS model on the October 5 mesh
and branch.

## 26. November 11 no-CFD derivative-chain diagnostic (scope change after T09)

**Scope.** The user authorized this diagnostic outside the adaptive-topology plan (T09 decision "no-CFD chain
check first", then an explicit yes). Runner state is unchanged: T09 is still `blocked`, awaiting validation.
- `post/topology/chain_check.py` imports the production model through `runpy` (`runScript.py -task
  setup_only`). It runs no primal or adjoint solve and leaves the image and runScript unchanged.
- It ran on jony3 (exact image `9ad739b9…`) in a copy of the T08 adjoint workdir (October 5 seed), on 16
  ranks and on 1 rank. The 16-rank decomposition is byte-identical to T08's.
- Evidence (gitignored): `logs/analysis/adaptive_topology/chain_check/`, including `scope_change.md`,
  `summary.json` and the collected raw JSON, logs and gathered meshes.

**Reproduction.** On 16 ranks the diagnostic reproduces T08 bit for bit:
- base nonOrtho 39.9824178587967 and skewness 1.0085893298323838;
- the nonOrtho main10 adjoint chain −50.90534490663519;
- the chained FD at 0.75/1.5/3 mm (relative difference 0.0);
- every geometric total in the T08 Jacobian.

**Results by link.**

| Link | Result |
| --- | --- |
| pyGeo DVCon: thickness, volume, cumulative fairness, slot perimeter | match central FD (rel < 1e-4, FD step-converged). `mainCumulativeFairness` is differentiable at x0 (the T09 one-sided slopes at ≥0.75 mm are nonlinearity). Rows under rigid flap motion are exactly zero up to roundoff. |
| pyGeo GeoGrad slot KS vs `mainShape` | **defect**: 11 nonzero rows are reported as 0. The image's `TriangulatedSurfaceConstraint.evalFunctionsSens` assigns the surface-2 block over the surface-1 block when both prisms share one DVGeo. With the two surfaces summed, all 11 rows match FD. Flap rows were already correct. |
| DVGeo aero-surface derivative | exact (forward vs FD 1e-11 to 1e-15; reverse/forward 1e-16) |
| DAFoam nonOrtho partial dF/dXv | exact (AD vs FD of DAFoam's own primal 7e-9 to 1e-7) |
| DAFoam skewness KS | **not differentiable at x0** on both rank counts. One-sided slopes stay apart as t→0 (main10 −0.0122 / +0.0059; flap y-translation −0.027 / +0.075). The AD value is an arbitrary subgradient (T08 −0.0103 against central FD −0.0022). The value is 1.0086 against the 7.5 limit. |
| IDWarp warp derivative, production options (`useRotations=True`) | **defect**: forward and reverse agree with each other (1e-15) but disagree with FD of `warpMesh` by a step-independent 150–1400% in norm. This holds in fast and exact mode. Serial flap translation is the only exception. |
| IDWarp with `useRotations=False` | exact: forward/reverse vs FD 1e-11 for all directions, fast and exact mode, 1 and 16 ranks |

**The IDWarp rotation-term defect alone explains the nonOrtho gap.** With production options, the reverse
chain gives −50.905 and the FD warp direction gives −69.794. For flap rotation the figures are −0.0884 and
−0.1759; for flap y-translation, 304.8 and 377.6. Without rotations the reverse chain equals the FD-warp
product exactly. Every optimizer gradient of a CFD response (CL, stall margin, separation, mesh quality)
passes through this reverse product. Its effect on CL has not been measured; it needs an adjoint. The
inconclusive 5.5% main10 CL gap of T09 is consistent with it.

**The rotation term also causes the farfield motion.** Per unit main10 DV, the farfield moves 0.325
(production FD) against 0.043 without rotations; the largest surface motion is 0.269. With rotations, a
1 mm main10 step moves volume points up to 0.83 mm, three times the largest wall motion. **This refutes the
T09 premise "the adjoint differentiates the production warp"**, on which the farfield decision ("keep warp,
amend gate") rested.

**The FFD embedding depends on the decomposition.**
- pyBlock `projectPoints` tries the last-used volume first, and `attachPoints` has no volume option. A
  surface node inside both FFD boxes therefore embeds by point order.
- Under the production 16-rank decomposition, main-element node (0.79591, 0.00701) (both span planes; on
  the main profile to 1.5e-9 m, 3.3 cm from the flap) is embedded in the flap FFD. It moves rigidly with
  flap rotation and translation and ignores `mainShape`. On 1 rank it embeds in the main FFD.
- Every other surface node is correct in both runs (834 main and 198 flap nodes).
- Consequently the 1-rank and 16-rank deformed meshes differ in about 30k points. Processor-shared points
  agree exactly.

**The flow-angle context leaks between scenarios.** Both scenarios share one DAFoam solver, and
`calcJacTVecProduct` sets only the input it is given.
- Under the probe angle, CL follows cos(1°)·CL + sin(1°)·CD (3.399376 against the predicted 3.399382).
  dCL/dW changes by 1.0% and dCL/dXv by 1.0–1.7%.
- In the T08 adjoint log, each CL right-hand side is computed before that scenario's `d[CL]/d[patchV]`
  product, so it runs in the other scenario's angle. The first and third high-lift solves have an
  identical RHS norm, 6.282369399219.
- Expected effect: about 0.2–1% on dCL/dx and about 10% on the near-zero stall-margin slope. Not yet fixed.

**Decomposition dependence of meshQualityKS.** `includeProcPatches=0` drops processor faces. Here the effect
is small: nonOrtho differs by 3.6e-7 and skewness by 1.8e-6 between 16 ranks and 1 rank.

**Repair made (uncommitted).** `post/geograd_sensitivity.py` sums both GeoGrad surfaces. `runScript.py`
installs it at import. `post/test_geograd_sensitivity.py` has 5 tests.

**User decisions (November 11), all the recommended options:**
1. **IDWarp.** Set `useRotations=False` after a no-CFD mesh-quality audit over the trust window (stress
   designs reported for information).
2. **FFD.** Regenerate the FFD boxes so that no surface node lies in two boxes, and add a no-CFD membership
   audit to study preparation.
3. **Skewness.** Monitor only: removed from the optimizer constraints, with the 7.5 limit kept as a check.
4. **Scenario context.** Fix it now and verify it with a no-CFD product test.

No study re-preparation, pilot or CFD comes before these repairs and a repeat of the chain check.

**Repairs made (November 11, uncommitted; 570 project tests pass with 1 skip).**
1. **GeoGrad.** `post/geograd_sensitivity.py` sums both surfaces; runScript installs it at import.
2. **Scenario context.** `post/dafoam_context.py` wraps DAFoam's function products, `apply_linear` and
   `solve_linear` so that each first assigns its own scenario's solver inputs (and states, for the linear
   solve).
3. **Skewness.** `ENABLE_SKEWNESS_CONSTRAINT` defaults to 0. The strict validation result now records
   `mesh_skewness`/`mesh_nonortho`, and `post/analyze_validation.py` gates them against their limits.
4. **IDWarp.** `IDWARP_USE_ROTATIONS` defaults to 0 (set to 1 to restore the old warp), and runs record it.
5. **FFD.** `cad/generate_geometry.py` builds lattices whose neighbour-facing edge is a straight sloped
   line and raises if it cannot separate the elements. `--ffd-only` regenerates only the FFD.
   - Seed FFD: `studies/adaptive_topology/ffd/twoElementFFD_separated_snappy_control_20261005.xyz`
     (sha `0533210d…`, with a provenance JSON).
   - Main lower edge: slope 0.0484, 16.0 mm from both elements. Flap upper edge: upstream bound tightened
     to −9.1 mm local, slope 0.0257, 3.7 mm from both elements.
   - The task 3.1 packages keep fixed-point profiles; their pre-separation lattice is superseded (test
     updated).

**Repaired-configuration check** (copy of the October 5 seed with this source tree, the separated FFD and
rotations off; 16 and 1 ranks; no solve):

| Check | Result |
| --- | --- |
| Installed repairs | GeoGrad accumulation, scenario context, rotations off, skewness monitor-only |
| IDWarp derivative vs FD of the warp | 1e-11 to 1e-13 for all directions |
| Full reverse chain vs chained FD | 1e-9 to 1e-12 |
| nonOrtho total vs chained FD | 2.5e-9 to 2e-7 (main10 −94.436; flap y-translation 329.196). Values change because the FFD changed; identical on 1 and 16 ranks. |
| FFD membership, every DVGeo point set | 0 points with the wrong volume, 0 inside both boxes |
| 1-rank vs 16-rank deformed meshes | identical (difference 0.0) |
| Scenario-context fix | leaked products differ by 1.02% (dCL/dW) and 1.66% (dCL/dXv); fixed products match the reference exactly. The residual dR/dXv^T·ψ leak is 1.9e-7. |
| Geometry rows | all match except roundoff on exactly-zero rows and `flapCumulativeFairness[1]`. That row is a pre-existing near-kink (also present with the old FFD), from the 1e-6 absolute smoothing; it is exact at h=1e-6 and inactive (1.39 against 3.5). |
| Skewness KS | still not differentiable (expected); monitor only |

**Rotation audit (no CFD, pre-registered).** Criterion: every trust-window design must give checkMesh
meshOK=1 and nonOrtho/skewness KS within 74/7.5 with rotations off.
- 44 trust-window designs, all pass, as do 18 stress designs (flap ±5° and ±10°, 3× the shape bounds).
- Worst trust-window nonOrtho KS: 41.43 with rotations off against 41.08 with rotations on; the largest
  increase is 0.58°.
- With rotations on, the mesh moves far more than the surface: 82 mm for a 7 mm surface motion (flap
  ±1.5°), 24 mm for 2.4 mm (wavy main), 564 mm for 50 mm (flap −10°). With rotations off, the largest mesh
  motion equals the surface motion.
- The verdict is acceptable, so the default is now off (user decision 1).

**Consequence for the T09 farfield decision.** With rotations off, the adjoint differentiates the
production warp, which restores the premise of "keep warp, amend gate" for the repaired configuration. The
farfield still moves by IDW interpolation, but much less (main10: 0.043 per unit DV against a surface
maximum of 0.269), so the recorded-bounded farfield clause remains necessary.

**Not yet done.**
- The CL effect of the old warp derivative is unmeasured (it needs an adjoint).
- The T07 derivative design must be re-prepared with the separated FFD, rotations off, skewness
  monitored, the `u_CL_path` policy bump and the 1e-8 diagnostic residual.
- The main10 pilot and every CFD step come after a user go-ahead.

## 27. December 2026: incompressible flow model (`DASimpleFoam`) by default

**Decision (user).** The production chain moves from compressible `DARhoSimpleFoam` to incompressible
`DASimpleFoam` at the same Reynolds number (`nu = mu/rho0 = 1.7894e-5/1.22523 = 1.4605e-5` m²/s; M = 0.15).
`FLOW_MODEL=compressible` reproduces the previous model with byte-identical dictionaries
(`flow_models/compressible/`). All results before this section are compressible; incompressible CLs are a
separate result family and are not compared with them as if equal. No global-maximum claim follows from
either model.

**Verified in the solver image** (`dafoam/opt-packages:v5.1.0-geograd-stallguard-gmsh`, id 9ad739b9ae4c,
sources `/home/dafoamuser/dafoam/repos/dafoam`):
- `DATurbulenceModel::rho()` returns one for incompressible models and `devRhoReff = -rho*nuEff*dev(twoSymm(grad U))`
  (`DAModel/DATurbulenceModel/DATurbulenceModel.C` ~284-376). `DAFunctionForce::calcFunction` integrates
  `p*Sf + Sf & devRhoReff` (`DAFunction/DAFunctionForce.C` ~120-140), so with kinematic p the force is F/rho:
  CL/CD scale `1/(0.5*U0²*A_ref)` (= 0.008).
- The custom `DAFunctionWallShearStressSoftplus` uses `n & devRhoReff` divided by `tauRef` (lines ~136-154,
  identical to `docker/separation_constraint/`): wall shear is kinematic (m²/s²) in incompressible mode.
  `SEPARATION_TAU_REF` stays in Pa; DAFoam receives `tauRef = SEPARATION_TAU_REF/RHO0` (0.81618), so the
  softplus argument and the separation measure are unchanged.
- `DAInputPatchVelocity` only sets the inletOutlet `refValue` of U (model independent). pyDAFoam widens the
  default `primalVarBounds` p limits to ±50000 for incompressible solvers (`pyDAFoam.py` ~1135); farfield
  `primalBC` p = 0, no T. `normalizeStates` p = 0.5*U0² = 1250; unknown keys are ignored (`DAPartDeriv.C`).
- `DASimpleFoam` solves an energy equation whenever `0/T` is readable (`hasTField_`, `DASimpleFoam.C` ~62,
  `createFieldsSimple.H`), so stale `T`/`alphat` are refused by `post/flow_model.py verify`.
  `constant/transportProperties` needs `nu` and `Pr` (`Prt` only with alphat; `DATurbulenceModel.C` ~116-131).
- fvSchemes needs `div((nuEff*dev2(T(grad(U)))))` and `div(pc)`: the adjoint preconditioner uses `div(pc)`
  (`DAResidualSimpleFoam.C` ~131, `DASpalartAllmarasFv3.C` ~463); its absence only fails at the first adjoint.
- DAFoam rejects a true 2-D mesh: with patch `sym` of type `empty` the solver aborts in its mesh check,
  "Mesh geometric directions is less than 3 and not supported!" (`DACheckMesh/DACheckGeometry.C` 278), before
  the primal. The symmetry-plane one-cell-span mesh stays.

**Smoke test, jony1, 6 ranks** (`/home/jony/dafoamRuns/codex_incomp_smoke_20261204T234816Z/`; Mantle
+1 ±100 m mesh `m_d100_p1`, 63,475 cells; AOA 8°; `PRIMAL_STOP_POLICY=residual`; cold start from `0.orig`;
relaxation p 0.3 / U 0.7 / nuTilda 0.7):

| Item | Incompressible | Compressible reference, same mesh (`conv_m_d100_p1_a8_v0`, mapped Oct 5 seed) |
|---|---|---|
| high_lift iterations to 1e-7 | 3,984 | 9,578 |
| stall probe (7°) iterations | 2,107 | 7,163 |
| CL (8°) | 3.10979 | 3.12638 (−0.53%) |
| CL (7°) | 3.05800 | 3.08649 |
| lift-slope margin | 0.05179 | 0.03989 |
| main / flap separation | 0.00278 / 0.02543 | 0.00293 / 0.01210 |
| wall time `run_model` | 582 s (6 ranks) | 3,181 s |

Both solves ended on the residual criterion (9.99e-8, 9.94e-8). As in the compressible model, the vector
residual uses the median component, so the symmetry-plane Uz residual (2.8e-4) does not enter.
CL adjoint (`compute_validation_adjoint`, high_lift only, seeded with the 7° state, 2,497 primal
iterations): GMRES 505 iterations, PETSc reason 2, 596 s including coloring; finite totals for all 28
design variables (driver-scaled, e.g. 0.0377 for the AOA entry with `AOA_DV_SCALER` 0.2). This shows that
the incompressible adjoint runs; it is not a derivative verification (no check_totals or FD was run).
The first adjoint attempt failed because `div(pc)` had been removed from the incompressible schemes; fixed.

**Not yet done.** No incompressible validation/acceptance certificate, optimization or reference exists.
The iteration cap in `system/controlDict` (4000) is shared; a cold incompressible high-lift solve needed
3,984 iterations here, so larger meshes may need a higher cap. `post/check_continuation_seed.py` (owned by
the mesher work) still requires T/alphat in a seed record, and `mesh/structured/run_trial.sh` copies
`thermophysicalProperties` (historical Gmsh path).
