# Adjoint stall guard for high-lift optimization — report, 8–11 December 2026

Case: `codex` two-element section (main + flap), steady RANS, DAFoam.
Status: concluded for now. This folder holds the report, the figures and the
compact evidence; the code stays in its functional locations (section 11).

## 1. Verdict

A differentiable stall constraint based on wall skin friction now exists, its
adjoint gradient is verified, and one bounded optimization used it to raise
maximum lift while keeping the baseline's stall margin, on two mesh levels.

| Mesh | Shape | Design point | CL at design | Maximum CL | Incidence of maximum | Margin |
|---|---|---:|---:|---:|---:|---:|
| Mantle +1 | baseline | 10.5° | 3.1489 | 3.1516 | 11.0° | 0.5° |
| Mantle +1 | optimized | 11.37° | 3.3364 | 3.3391 | 11.87° | 0.5° |
| Mantle +2 | baseline | 10.5° | 3.2278 | 3.2777 | 12.5° | 2.0° |
| Mantle +2 | optimized | 11.35° | 3.3623 | 3.4295 | 13.35° | 2.0° |

- Maximum CL: +0.187 (+5.9 %) on +1, +0.152 (+4.6 %) on +2.
- The optimized shape keeps the same distance between its design point and
  its own maximum lift as the baseline, on each mesh.
- Cost: one flow solution and three adjoint solutions per optimizer iteration.

Scope of this statement: one geometry, one optimization, one design window,
steady RANS with wall functions, incompressible. It is a local result; no
global or physical maximum is claimed. Reservations are in section 9; the
main one is the flap cap.

![Polars of the baseline and of the optimized shape](figures/cf_tool_polars_20261209.png)

## 2. Goal and decisions

Goal stated by the user: a stall constraint with an efficient adjoint, to
optimize multi-element high-lift sections close to stall at their maximum
lift; a functioning tool, not an open-ended qualification.

| Date | Decision (user) |
|---|---|
| 8 Dec | Lift the no-rebuild rule: add options to the existing C++ function, keep its defaults and the historical sensor as witness |
| 8 Dec | Gradient pilot: base state 10.5°, every process from the converged base, pilot caps 0.12 / 0.04 as hypotheses |
| 8 Dec | Finite plan: the pilot is the last gate before one bounded optimization; the physical check is the polar of the optimized shape; one fallback only |
| 8 Dec | Mantle with fixed connectivity is the working mesh; +2 is the check; snappy one final cross-check |
| 9 Dec | Long convergence is acceptable if it secures the adjoint and the optimizer's choices (optimization at 1e-10) |
| 9 Dec | Stop the optimization, do the +2 check; every future optimization must stop itself after six evaluations without improvement |
| 11 Dec | The flap fix is not a precondition for optimizing; conclude, report, commit |

## 3. Why the previous guard could not work

The previous guard combined a lift-slope constraint, `CL(α) − CL(α−1°) ≥ 0`,
and a cap of 0.30 on the area fraction of reversed wall shear.

- The reversed-shear sensor carries no margin information. On the NLR7301
  polar (Mantle +1, linearUpwindV) it stays at 0.003–0.006 for every attached
  state and jumps to 0.47 on a stalled, non-converged state. Its 0.30 cap is
  either inactive with a near-zero gradient or violated where no adjoint can
  be run.
- The lift-slope constraint is a small difference of two lift values whose
  adjoint gradients are biased; in the 5–6 December pilot its gradient had
  the wrong sign on the main shape and was 17–86 % off elsewhere.

## 4. The sensor

For each element, a smoothed area fraction of low skin friction on the
suction side:

```
Cf_t   = (tau_body · t) / q_inf
S_Cf   = sum_f A_f w_f sigmoid((CfThreshold − Cf_t,f) / CfWidth) / sum_f A_f w_f
```

| Parameter | Value used | Reason |
|---|---|---|
| `measureMode` | `cfMargin` | new mode; `separatedAreaFraction` and `reverseIntensity` unchanged |
| `directionMode` | `geometricTangent` | `t = n_solid→fluid × e_span`, leading to trailing edge on the suction side; removes the leading-edge background of the freestream projection |
| `CfThreshold` | 1e-3 | half the attached floor far from stall (1st–5th percentile of suction-side Cf is 0.0020–0.0026 at 6° on NLR7301) |
| `CfWidth` | 3e-4 | state ordering unchanged with ε/2 and 2ε |
| `CfReferencePressure` | U∞²/2 = 1250 m²/s² (kinematic stress) | ρU∞²/2 in the compressible model; U∞ fixed |
| `surfaceMode`, `sideSharpness` | `suction`, 20 | existing smooth suction-side weight `w` |
| `chordwiseMask` | `none` | windows only change the denominator (below) |

`S_Cf` is a smoothed low-friction area fraction. It is not a separated
fraction and not a margin in degrees. Native OpenFOAM `wallShearStress` has
the opposite sign of the body traction used here.

### 4.1 Offline evidence (no CFD)

23 saved incompressible states were compared offline (299 files, hashed):
two codex captures (DASimpleFoam SA-Fv3, 10° and 10.5°), 18 NLR7301 states on
Mantle +1 (three convection schemes), three NLR7301 states on Mantle +2. The
grid (three thresholds × three widths, two windows) was frozen before its
evaluation, with one disclosed exception: the point (1e-3, 3e-4) had already
been looked at on the NLR +1 linearUpwindV polar and the 10° capture.

Main element, retained definition:

| Geometry | Mesh | α | CL | Source label | Reversed-shear witness | S_Cf | Aft H (s 0.90–0.97) |
|---|---|---:|---:|---|---:|---:|---:|
| NLR7301 | +1 | 6° | 2.370 | converged | 0.0026 | 0.0024 | 1.70 |
| NLR7301 | +1 | 10° | 2.793 | converged | 0.0032 | 0.0446 | 1.95 |
| NLR7301 | +1 | 12° | 2.959 | converged | 0.0028 | 0.1178 | 2.23 |
| NLR7301 | +1 | 13.1° | 3.027 | converged | 0.0064 | 0.1712 | 2.49 |
| NLR7301 | +1 | 14.1° | 2.258 | not converged | 0.467 | 0.572 | unresolved |
| NLR7301 | +2 | 6° | 2.345 | converged | 0.0018 | 0.0009 | 1.66 |
| NLR7301 | +2 | 10° | 2.788 | converged | 0.0019 | 0.0141 | 1.84 |
| NLR7301 | +2 | 13.1° | 3.052 | converged | 0.0019 | 0.1121 | 2.20 |
| codex | +1 | 10° | 3.147 | residual stop | 0.0186 | 0.1004 | 2.42 |
| codex | +1 | 10.5° | 3.149 | residual stop | 0.0371 | 0.1184 | 2.62 |

- The pre-stall signal sits on the aft suction side (s = 0.70–0.97); no nose
  contribution, lower-side leakage below 1e-5, at most 9 % of the weighted
  surface saturated before stall.
- The tangent alone removes the background but gives no warning; the
  threshold alone warns with a higher floor. Both are needed.
- Chordwise windows multiply the value exactly as the denominator shrinks:
  no information added, not retained (the option exists in the code).
- No universal stall value: the last converged state before lift loss reads
  0.09 (LUST), 0.17 (linearUpwindV) or 0.29 (cubic) on NLR7301 +1.
- The flap sensor decreases as incidence rises (the flap unloads).

### 4.2 Shape factor H (offline, independent of the Cf threshold)

`studies/cfd_validity/h_factor_offline.py` extracts δ*, θ and H along wall
normals from saved U and p, with the edge found from the inviscid velocity
reconstructed by Bernoulli (Griffin, Fu and Moin 2021).

- Aft-main H rises 1.70 → 2.49 on NLR7301 +1 as stall approaches; 2.42 and
  2.62 on the codex captures.
- Cf = 1e-3 corresponds to H ≈ 2.0–2.1 on every family (Cf = 5e-4 to H ≈ 2.3,
  Cf = 2e-3 to H ≈ 1.8). H does not warn earlier than Cf: the two are tied
  by a nearly single curve, so the wall-only sensor is sufficient.
- H is not usable on the flap with this method (under-resolved upstream,
  merged with the main wake downstream).

![Sensors, aft H and the H–Cf relation](figures/cf_margin_h_20261208.png)

## 5. Implementation

| Item | Location |
|---|---|
| C++ function (options above; absent options reproduce the previous computation) | `docker/separation_constraint/DAFunctionWallShearStressSoftplus.{C,H}` |
| Limited rebuild (8 CPUs, 16 GiB) and commit to a new tag | `docker/separation_constraint/build_in_limited_container.sh`, `studies/cfd_validity/launch_cf_margin_build.py` |
| Run script: responses, constraints, frozen evaluation, restricted adjoints | `runScript.py` |
| Offline reference sensor (comparison target of the C++) | `studies/cfd_validity/cf_margin_sensor.py` |
| Stagnation stop | `post/watch_lift_convergence.py` |

Image: `dafoam/opt-packages:v5.1.0-geograd-stallguard-gmsh-cfmargin-20261208`,
id `sha256:58f9c4090743f977f0d77ce6de05af6fb21675e226fbbb885f4890b2354789db`,
parent `sha256:9ad739b9ae4c…` (reference tag untouched). Original and ADR
libraries rebuilt; ADF not rebuilt (it never carried this function).

Run-script switches (all off or absent by default):

| Variable | Effect |
|---|---|
| `ENABLE_CF_MARGIN_RESPONSE=1`, `CF_MARGIN_THRESHOLD`, `CF_MARGIN_WIDTH` | create `mainCfMargin` and `flapCfMargin`; threshold and width are mandatory |
| `CF_MARGIN_DIRECTION`, `CF_MARGIN_CHORDWISE_MASK`, `CF_MARGIN_WINDOW_*` | projection and optional window |
| `ENABLE_CF_MARGIN_CONSTRAINT=1`, `CF_MARGIN_MAIN_CAP`, `CF_MARGIN_FLAP_CAP` | constrain both responses; caps mandatory |
| `ENABLE_SEPARATION_OPT_CONSTRAINT=0` | keep the reversed-shear witnesses as recorded functions without adjoint |
| `DERIVATIVE_TOTALS_OF` | restrict adjoint right-hand sides of `derivative_totals` to listed outputs |
| task `function_values` | evaluate every function on the state read from disk, original and ADR libraries, no primal |

Frozen-field comparison on the 10° and 10.5° captures, tolerance
`max(1e-8, 1e-6·|reference|)`:

| Check | Values | Failures | Largest error |
|---|---:|---:|---:|
| Old vs new image, historical options, 8 ranks | 12 | 0 | 0 (bit-identical) |
| Original vs ADR library | 144 | 0 | 0 |
| New C++ `cfMargin` vs offline reference (four variants) | 16 | 0 | 6.2e-9 |
| Zero threshold with legacy smoothing vs witness | 4 | 0 | 0 |
| 1 rank vs 8 ranks | 40 | 22 | 5.2e-4 (CL) |

The 1-rank failure is identical in the old image: 1-rank CL 3.146784 against
3.147266. An offline force recomputation from the files gives 3.147266020,
the 8-rank and primal value, so the serial frozen evaluation is the outlier
(about 40 % of the viscous lift). Cause not established. Use
`function_values` on 8 ranks only.

Tests: `post/test_cf_margin.py` (20), `post/test_watch_lift_convergence.py`
(6), `post/test_stall_diagnostics.py` (19). `migration/check_project.sh`
still stops on missing FFD fixtures (`test_apply_ffd_perturbation.py`,
`test_workflow_steps.py`), which predate this work.

## 6. Gradient pilot

Base state: codex Mantle +1 at 10.5°, residual 1e-10; every process restarts
from the converged base fields. 28 processes, 30 primal solves, four adjoints
(586 / 593 / 587 / 558 GMRES iterations, relative tolerance 1e-8), plus four
extension legs. Noise from the returns to the base design: 2.3e-7 (main Cf),
2.1e-7 (flap Cf), 1e-6 (CL); repeats from the same seed are bit-identical.

| Response | Direction | Adjoint | FD smallest step | FD middle | FD largest | Error at smallest step | 5 % contract label |
|---|---|---:|---:|---:|---:|---:|---|
| mainCfMargin | mainShape[10] (/m) | −2.6071 | −2.6070 | −2.6014 | −2.6013 | 0.00 % | inconclusive |
| flapCfMargin | mainShape[10] (/m) | 1.3170 | 1.3191 | 1.3152 | 1.3216 | 0.16 % | inconclusive |
| mainSeparation | mainShape[10] (/m) | −1.6015 | −1.6033 | −1.5979 | −1.6096 | 0.12 % | verified |
| flapSeparation | mainShape[10] (/m) | 0.004515 | 0.004539 | 0.004566 | 0.004810 | 0.53 % | verified |
| mainCfMargin | incidence (/°) | 0.039808 | 0.039662 | 0.038932 | 0.037684 | 0.37 % | inconclusive |
| flapCfMargin | incidence (/°) | −0.025743 | −0.025728 | −0.025788 | −0.025527 | 0.06 % | inconclusive |
| mainSeparation | incidence (/°) | 0.046518 | 0.046226 | 0.045037 | 0.042836 | 0.63 % | inconclusive |
| flapSeparation | incidence (/°) | 0.00032018 | 0.00031999 | 0.00031853 | 0.00031401 | 0.06 % | verified |
| mainCfMargin | flap rotation (/°) | 0.00014299 | 0.0001204 | 0.000178 | 0.00014231 | 18.8 % | fail |
| flapCfMargin | flap rotation (/°) | 0.003215 | 0.0032203 | 0.003155 | 0.0031765 | 0.16 % | inconclusive |
| mainSeparation | flap rotation (/°) | −0.00024744 | −0.00027873 | −0.00020037 | −0.00025003 | 11.2 % | fail |
| flapSeparation | flap rotation (/°) | 0.00045041 | 0.00045047 | 0.00045019 | 0.00045022 | 0.01 % | verified |
| mainCfMargin | flap y-translation (/m) | 0.069567 | 0.094498 | 0.15988 | 0.29672 | 26.4 % | fail |
| flapCfMargin | flap y-translation (/m) | −7.9751 | −7.9760 | −8.0237 | −8.0984 | 0.01 % | inconclusive |
| mainSeparation | flap y-translation (/m) | 0.0058887 | 0.041801 | 0.13204 | 0.32312 | 85.9 % | fail |
| flapSeparation | flap y-translation (/m) | −0.037214 | −0.037366 | −0.037968 | −0.039947 | 0.40 % | inconclusive |

Steps: mainShape[10] 0.75 / 1.5 / 3 mm, incidence 0.05 / 0.1 / 0.2°, flap
rotation 0.0625 / 0.125 / 0.25°, flap y-translation 0.125 / 0.25 / 0.5 mm.

- Both Cf-margin gradients agree with central differences within 0.4 % at
  the smallest step wherever the sensitivity is material.
- The `inconclusive` contract labels are formal (no truncation estimate at
  the smallest step, Taylor band left when both values nearly coincide), not
  disagreement.
- Main responses along flap rotation: near-zero sensitivity (1.4e-4 per
  degree); the absolute difference of 2e-5 per degree has no effect.
- Main Cf margin along flap y-translation: the go rule first returned no-go
  on this row. The finite differences fall towards the adjoint roughly as h²
  (Richardson of the two smallest steps: 0.0727 against 0.0696). Four legs
  were added with the expectation written first: **0.0728 at 0.0625 mm (4.4 %
  from the adjoint)**, as expected; 0.033 at 0.03125 mm, noise-dominated, so
  the second expectation (0.071) was not met and the noise estimate above
  probably understates leg-to-leg scatter. With the unchanged rule the
  decision was go. This sensitivity moves the sensor by 2e-4 over the whole
  ±3 mm window (0.2 % of the cap).
- CL (measured, no adjoint in this pilot): along incidence the central
  differences are −0.0087 / −0.0048 / +0.0020 per degree for 0.05 / 0.1 /
  0.2° while the polar rises to 11°. CL ripples at the tenth-of-a-degree
  scale with an amplitude near 1e-3; the two Cf constraints do not.

Go rule (fixed before any pilot derivative was seen): no-go only if the
main-element gradient has a wrong sign or is off by more than 20 % at every
resolved step in a direction that was run.

## 7. Calibration and optimization

Calibration polar of the baseline on the working mesh (each incidence from
the 10.5° state, residual 1e-8):

| α | CL | Main Cf margin | Flap Cf margin | Main reversed shear |
|---:|---:|---:|---:|---:|
| 10.0° | 3.14720 | 0.1004 | 0.0388 | 0.0186 |
| 10.5° | 3.14890 | 0.1184 | 0.0242 | 0.0371 |
| 10.75° | 3.15018 | 0.1278 | 0.0183 | 0.0479 |
| 11.0° | 3.15165 | 0.1376 | 0.0133 | 0.0580 |
| 11.25° | 3.15076 | 0.1482 | 0.0093 | 0.0698 |
| 11.5° | 3.14323 | 0.1608 | 0.0061 | 0.0837 |
| 12.0° | 3.12931 | 0.1880 | 0.0026 | 0.1116 |

Cap rule: the sensor value the baseline has 0.5° before the incidence of its
largest converged CL, i.e. **0.11836**. The flap cannot be calibrated by an
incidence polar (its sensor decreases with incidence); it received the same
value by assumption.

Optimization: `run_driver`, Uno (filter SQP, trust region), maximize CL;
variables incidence, flap rotation and translation, 14 main and 10 flap FFD
control points; constraints `mainCfMargin ≤ 0.11836`, `flapCfMargin ≤ 0.11836`
plus the existing thickness, volume, fairness, slot-clearance and
non-orthogonality constraints; residual 1e-10, iteration cap 12000; window
±1.5°, ±3° flap rotation, ±3 mm flap translation, ±9 mm main and ±6 mm flap
control points; 8 ranks, 32 GiB.

| Evaluation | CL | α | Main Cf margin | Flap Cf margin | Worst scaled violation | Feasible (2e-3) |
|---:|---:|---:|---:|---:|---:|---|
| 0 | 3.14890 | 10.500° | 0.1184 | 0.0242 | 0.0000 | yes |
| 1 | 3.20354 | 10.255° | 0.0903 | 0.1726 | 0.4586 | no |
| 2 | 3.26220 | 10.574° | 0.0976 | 0.1209 | 0.0216 | no |
| 3 | 3.31768 | 11.181° | 0.1274 | 0.1200 | 0.0763 | no |
| 4 | 3.33653 | 11.463° | 0.1206 | 0.1163 | 0.0192 | no |
| 5 | 3.33617 | 11.545° | 0.1188 | 0.1181 | 0.0039 | no |
| 6 | 3.33631 | 11.533° | 0.1184 | 0.1184 | 0.0003 | yes |
| 7 | 3.33627 | 11.426° | 0.1186 | 0.1183 | 0.0019 | yes |
| 8 | 3.33640 | 11.478° | 0.1184 | 0.1184 | 0.0005 | yes |
| 9 | 3.33640 | 11.370° | 0.1186 | 0.1182 | 0.0016 | yes |
| 10 | 3.33321 | 11.037° | 0.1188 | 0.1080 | 0.0038 | no |
| 11 | 3.33478 | 11.203° | 0.1195 | 0.1166 | 0.0095 | no |
| 12 | 3.33580 | 11.287° | 0.1188 | 0.1176 | 0.0039 | no |
| 13 | 3.33636 | 11.336° | 0.1185 | 0.1181 | 0.0011 | yes |
| 14 | 3.33649 | 11.353° | 0.1184 | 0.1183 | 0.0003 | yes |
| 15 | 3.33651 | 11.353° | 0.1184 | 0.1184 | 0.0000 | yes |

- 16 evaluations, 10 optimizer iterations, 15 gradient evaluations, 7.8 h;
  every solve converged to 1e-10; no stalled trial step.
- The first trial overshot the flap cap (0.173) and was corrected; from
  evaluation 6 both constraints are held within 0.2 % of the cap.
- Lift is flat from evaluation 4. The design sits on its window bounds: flap
  rotation +3.0°, flap translation (+3.0, −2.97) mm, seven of 14 main control
  points at ±9 mm, six of 10 flap control points at ±6 mm.
- Stopped by the user at iteration 10 (clean stop). Final design: evaluation
  15, `data/optimization_best_design.json`.

Stagnation stop added afterwards (user rule): `watch_lift_convergence.py
--stagnation-evaluations 6` ends a run when the best feasible lift has not
improved by more than 5e-4 over six distinct evaluations, accepted or
rejected. On this history it would have stopped after evaluation 12. It is
tested on this history but has not yet run live.

## 8. Validation polars

- +1, optimized shape (evaluation 9, CL within 1e-4 of the final design):
  nine incidences, each from the baseline flow, residual 1e-8. The design
  point gives 3.33636 against 3.33640 in the optimization: the result does
  not depend on the optimizer's path.
- +2, both shapes: Mantle +2 mesh of the same geometry (173,375 cells), the
  optimized shape obtained by the same FFD/IDWarp deformation; one upward
  sweep per shape, cold start then each incidence from the previous one,
  residual 1e-7, about 10 h per sweep. All points reached the residual stop
  except the last optimized one (14.35°): 12000-iteration cap, CL oscillating
  between 3.36 and 3.47, past the maximum.
- Incidence step: 0.25° on +1, 0.5° on +2; margins are known to about half
  a step.

Sensors at the design points:

| Mesh | Shape | Main Cf margin | Flap Cf margin | Flap reversed-shear area |
|---|---|---:|---:|---:|
| +1 | baseline | 0.118 | 0.024 | 0.002 |
| +1 | optimized | 0.119 | 0.118 | 0.032 |
| +2 | baseline | 0.090 | 0.143 | 0.068 |
| +2 | optimized | 0.069 | 0.305 | 0.211 |

Full table of the 31 points: `data/tool_polars_table.md`.

## 9. Reservations

1. **Flap cap.** It is an assumption (same value as the main element) and
   it does not transfer across meshes: on +2 at the design point the
   optimized flap reads 0.31 against the 0.118 cap, with 21 % reversed-shear
   area (7 % for the baseline). The lift gain and the margin on +2 were
   obtained with the flap as it is; the concern is drag, lower incidences
   and confidence in steady RANS on a partly separated flap.
2. **Off-design flap loading.** Below the design incidence the flap sensor
   exceeds its cap on +1 as well (0.19 at 10.37°).
3. **Mesh dependence of absolute values.** The baseline alone moves from
   3.152 to 3.278 in maximum CL and from 0.5° to 2.0° in margin between +1
   and +2. The ranking of the shapes and the equality of their margins are
   preserved; the numbers are not.
4. **Window-limited design.** Half of the variables are on their bounds;
   this run cannot show what lies beyond.
5. **CL gradient.** Its adjoint was not qualified here (earlier bias: about
   5 % on shape, 25 % on incidence) and CL ripples at the 1e-3 level.
   Accepted as a known risk; the constraints are not affected.
6. **Not done:** the single snappy cross-check; 3-D walls (the tangent
   projection refuses non-extruded walls); a like-for-like optimization with
   the previous guard.
7. **Single evidence base:** one geometry, one optimization, one start.

## 10. Incidents (for whoever reruns this)

| Incident | Consequence | Fix |
|---|---|---|
| Vendor `loadDAFoam.sh` sourced under `errexit` | first build attempt exited before compiling | source it before `set -e` |
| Frozen evaluation right after DAFoam initialisation | values matched neither ranks nor the primal | `updateStateBoundaryConditions()` after reading |
| Adjoint task at 16 GiB | out-of-memory kill while forming the mesh-coordinate product | 32 GiB container limit |
| Analysis script default path | chain reported a no-go that was a crash | fixed; `stopped_analysis_failed` is now distinct |
| Go rule written as relative error per step | false no-go on a strongly curved, near-zero sensitivity | smaller steps added; rule unchanged |
| New image keeps `bash` as entrypoint | `docker run image cmd` fails | pass `--entrypoint` explicitly |
| SIGUSR1 stop | Uno ended after the current evaluation plus one final evaluation (about 3 min) | none needed; the watcher uses MPI termination |

## 11. Where things are

| What | Where |
|---|---|
| This report, figures, compact evidence | `studies/stall_guard/` |
| Detailed lab report in French (same content, written as the work progressed) | `studies/cfd_validity/CF_MARGIN_AND_H_20261208.md` |
| Brief that started the work | `docs/BRIEF_20261208_CF_MARGIN_AND_OFFLINE_H.md` |
| Chronology with every command | `HANDOFF.md` (entries of 8–11 December) |
| Plans (frozen JSON) | `studies/cfd_validity/cf_pilot_plan.json`, `cf_polar_plan.json`, `cf_chain_plan.json`, `cf_margin_grid.json` |
| Offline tools | `studies/cfd_validity/collect_cf_margin_inputs.py`, `cf_margin_offline.py`, `h_factor_offline.py`, `summarize_cf_margin.py`, `summarize_cf_tool_result.py` |
| Runner and analysis | `studies/cfd_validity/cf_pilot_job.py`, `cf_pilot_analysis.py`, `cf_caps_from_polar.py`, `cf_opt_best.py`, `cf_opt_job.sh` |
| Launchers (jony3) | `studies/cfd_validity/launch_cf_margin_build.py`, `launch_function_equivalence.py`, `launch_cf_pilot.py`, `launch_cf_tool_chain.py`, `launch_cf_interim_polar.py`, `launch_cf_plus2_check.py` |
| One-off recovery scripts (kept as records) | `studies/cfd_validity/rearm_cf_tool_chain.py`, `extend_cf_pilot.py`, `arm_cf_validation.py` |
| Full local results (git-ignored) | `studies/cfd_validity/results/cf_margin_20261208/` |

Remote roots on jony3 (`/home/jony/dafoamRuns/`): `codex_stall_capture_20261208T133421Z`
(10.5° base state), `codex_cf_margin_build_20261208T150205Z`,
`codex_cf_equivalence_20261208T152106Z`, `codex_cf_pilot_20261208T172952Z`,
`codex_cf_pilot_ext_20261209T093031Z`, `codex_cf_chain_20261208T180001Z`
(`polar/`, `opt/case/`, `optpolar_interim_20261209T150026Z/`, `plus2/`).

Files in `data/`:

| File | Content |
|---|---|
| `c01_sensors.csv`, `c01_inventory.json`, `c01_cf_distributions.json`, `c01_frames.json` | offline sensor comparison (1,748 rows), state inventory, Cf distributions, chord frames |
| `h01_summary.json` | shape-factor summary per state |
| `equivalence_comparison.json`, `image.json` | frozen-field comparison, image identity |
| `merged_plan.json`, `pilot_analysis.json`, `pilot_decision.json` | pilot plan with the extension, classification, go decision |
| `chain_plan.json`, `caps.json` | chain plan with amendments, calibrated caps |
| `optimization_settings.json`, `optimization_opt_Uno.txt`, `optimization_best_design.json` | optimizer settings, log, history table and final design |
| `tool_polars_summary.json`, `tool_polars_table.md` | the four polars |

## 12. How the tool is run today

The chain is specific to this case: the plans and launchers point at the
10.5° capture, the Mantle +1 mesh and the image above.

1. Converged baseline at the design incidence, residual 1e-10
   (`launch_stall_capture.py --aoa`), saved with its fields.
2. `make_cf_chain_plan.py` writes `cf_polar_plan.json` and `cf_chain_plan.json`
   (base state, environment, window, limits).
3. `launch_cf_tool_chain.py` prepares the templates, checks that the
   optimization model builds, and arms a host driver: calibration polar →
   `cf_caps_from_polar.py` → `cf_opt_job.sh` (with the stagnation watcher).
4. `cf_opt_best.py` selects the best feasible design from `OptView.hst`;
   `launch_cf_interim_polar.py` or `arm_cf_validation.py` runs its polar.
5. `launch_cf_plus2_check.py` runs both shapes on the +2 mesh;
   `summarize_cf_tool_result.py` builds the table and the figure.

History values in `OptView.hst` are driver-scaled: incidence ×0.2, flap
rotation ×0.2, translation ×100, main control points ×20, flap ×30, objective
−CL, Cf margins divided by the cap.

## 13. Future steps

Ordered by what they unlock. Each item states what to change, where, and the
expected cost from the timings measured here (Mantle +1, 8 ranks: about
0.4 s per iteration; a warm solve to 1e-10 takes 4 to 45 minutes; an adjoint
about 7 minutes after a 13-minute colouring; +2: about 0.7 s per iteration).

### 13.1 Second round on this section (rebase)

Purpose: look for lift beyond the current window.

1. Export the optimized geometry from `data/optimization_best_design.json`
   (design vector in physical units). `post/export_best_design.py` and
   `post/export_shapes.py` exist for the earlier workflow; their interface
   with this history has not been checked.
2. Remesh that geometry with Mantle +1 (`studies/mesh_study/mesh_mantle.py`,
   `mantle_family.py`, ±100 m ring). `studies/mesh_study/` is not tracked.
3. Solve the new baseline at 11.35° to 1e-10 and save its fields (adapt
   `launch_stall_capture.py`: it pins the old image and the C2 sources).
4. Regenerate the plans with the new base state (`make_cf_chain_plan.py`:
   `BASE`, `BASELINE_AOA`) and launch the chain. The calibration polar must
   be rerun: the cap is defined on the mesh and shape at hand.
5. Keep the immutable analytic fairness reference and the cumulative
   thickness, volume and curvature limits across the rebase (`AGENTS.md`).
6. Judge by polars as in section 8. Expected cost: about half a day of
   set-up, then 5–8 h of optimization and 2 h of polar on +1.

Cheaper alternative, not a rebase: widen the window from the same baseline
(`LOCAL_*_TRUST_*`, `MAIN_SHAPE_BOUND`, `FLAP_SHAPE_BOUND` in the chain
plan). The optimizer retraces the first four iterations (about 2 h) and the
fixed-connectivity mesh is deformed further; mesh quality beyond the present
window is not verified.

### 13.2 Flap constraint

Not a precondition for optimizing (user decision), but the known weak point.
Options, from cheapest to most thorough:

1. Lower `CF_MARGIN_FLAP_CAP`. The baseline flap reads at most 0.039 over
   its polar on +1; a cap in the 0.04–0.06 range keeps the flap near its
   baseline loading. One parameter; the lift cost is unknown and is what the
   run would measure.
2. Calibrate the flap cap on its own stall: a flap-deflection sweep of the
   baseline at fixed incidence up to flap lift loss, cap taken a fixed
   margin before it. About seven solves.
3. Add a second constraint point at a lower incidence, where the flap is
   most loaded (one more flow solution and one more adjoint per iteration).
4. Calibrate the caps on the +2 mesh, since the flap sensor is strongly
   mesh dependent (baseline 0.024 on +1, 0.143 on +2 at 10.5°).

### 13.3 Make the chain a tool

1. Replace the hard-coded base state, mesh and image in
   `make_cf_chain_plan.py`, `launch_cf_tool_chain.py` and
   `launch_cf_plus2_check.py` by arguments.
2. Fold the validation polar and the +2 check into the host driver, with
   the same slot rule (never more than two project containers).
3. Retire the one-off scripts (`rearm_cf_tool_chain.py`, `extend_cf_pilot.py`,
   `arm_cf_validation.py`) once the driver covers their cases.
4. Default container memory 32 GiB for any task with adjoints.
5. Exercise the stagnation watcher live on the next run and check
   `opt/status.json = stopped_no_improvement`.

### 13.4 Optimizing on the finer mesh

The +2 mesh changes maximum CL by 3–4 % and the margin by 1.5°. Options:
optimize on +2 directly (flow solves about 3× slower; adjoint memory at
173,375 cells not measured), or keep +1 for the optimization and calibrate
the caps on +2. Decide after 13.2, since the flap is where the meshes
disagree most.

### 13.5 Three-dimensional walls

1. Add a direction mode that projects the freestream onto the wall
   (`t = (U∞ − (U∞·n) n)/|…|`); `geometricTangent` only exists for extruded
   walls. Expect a small leading-edge background (0.005–0.008 on NLR7301 with
   the freestream projection and the threshold).
2. The area-moment chord frame is per patch and has no meaning on a swept
   or tapered wing; keep `chordwiseMask=none`.
3. Update `cf_margin_sensor.py` identically, rebuild (incremental, under a
   minute), repeat the frozen-field comparison on 8 ranks.

### 13.6 Remaining checks

1. Snappy cross-check: one polar of each shape on a snappy mesh of the same
   domain; the optimized geometry must be exported first (13.1, step 1).
2. Like-for-like optimization with the previous guard, if a demonstration is
   wanted (about 5 h with the stagnation stop).
3. Guard at a second incidence (same sensor at +0.5°): the single fallback
   agreed if a future case loses margin; not needed here.

### 13.7 Open numerical items

1. Serial frozen evaluation: dump wall shear and pressure per face from a
   1-rank `function_values` run and compare with the files, to locate the
   0.05 % CL difference (candidate: wall `nut` after initialisation).
2. CL adjoint bias and CL ripple (suspected source: the `linearUpwindV`
   limiter): unchanged by this work; relevant to how tightly an optimizer
   can converge, not to the constraints.
3. Noise estimate of the pilot: the x0-return range (2.3e-7) understates
   leg-to-leg scatter at very small steps.
4. NLR7301 +2 at 14.1°: finished at the 30000-iteration cap, not converged
   (CL between 0.15 and 2.98); not analysed.

### 13.8 Housekeeping on jony3

- Stopped containers that can be removed once the evidence is no longer
  needed: `codex-cf-margin-build-20261208t150102z` (failed attempt),
  `codex-cf-margin-build-20261208t150205z` (source of the committed image),
  `codex-cf-pilot-20261208t172952z`.
- Keep the image tag `…-gmsh-cfmargin-20261208` and the 10.5° capture; every
  result here depends on them.
