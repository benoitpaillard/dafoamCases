# Adaptive snappy optimization: implementation contract

This is the proposed implementation target. The task runner is implemented;
the scientific controller and study launcher below are future task outputs.

## Separation of responsibilities

| Location | Owns | Must not own |
| --- | --- | --- |
| tasks/adaptive_topology/ | Plan, prompts, proposed policy, task execution | CFD acceptance decisions hidden inside the task runner |
| post/topology/ | Pure fingerprints, uncertainty, paired gain, controller decisions, reports | SSH, Docker, destructive cleanup |
| mesh/recipes/ | Versioned snappy recipe descriptors and bounded transformations | Per-candidate tuning to maximize reported CL |
| studies/adaptive_topology/ | Versioned experiment descriptions, exact inputs and limits | Live job status, credentials, machine-specific PIDs |
| migration/launch_topology_study.py | Host selection, snapshot transfer, detached launch, confirmation | Scientific selection based on container exit alone |
| migration/topology/ | Remote study execution, atomic progress, resume, compact collection | Deleting the last validated checkpoint |
| Existing runScript.py and workflows | Primal/adjoint solves and existing acceptance/restore mechanics | Re-implementing the pure controller in bash |
| logs/tasks/adaptive_topology/ | Runner state and immutable task attempts | Source or reusable experiment configurations |
| logs/analysis/adaptive_topology/ | Collected compact evidence and scientific analysis | Canonical source code |
| Remote snapshot/studies/ | Meshes, flow fields, study progress and selected working checkpoints | Changing historical reference or resetting fairness |

Do not move existing files merely to match this layout. Add narrow adapters;
preserve tested public commands. Add root-level post/test_topology_*.py entry
points so the project suite discovers tests for the nested package.

## State transitions

```mermaid
flowchart LR
    O[OPTIMIZE] -->|gain mismatch or repeated unexplained failures| S[SUSPECT]
    S -->|mesh evidence supports investigation| E[EXPLORE]
    S -->|solver or derivative issue| H[HOLD]
    E -->|quality shortlist| T[STABILIZE]
    T -->|paired gains and perturbation checks pass| R[REBASE]
    T -->|budget exhausted or inconclusive| H
    R -->|validated primary checkpoint and refreshed derivatives| O
    R -->|transaction failed| H
```

Record the reason for every transition and the numerical model identity.
Ordinary validated steps may remain in OPTIMIZE. Every hard failure preserves
the last valid checkpoint. HOLD is an honest outcome, not local optimality.
SUSPECT distinguishes topology, layer loss/poor quality, flow-branch change,
unfinished convergence, wrong state capture, derivative error and infrastructure
failure. A residual cap alone is not proof that mesh topology caused failure.

## Mesh and model identity

Separate exact provenance from a coarse mesh-family fingerprint:

- Exact hashes: CAD/FFD, point coordinates, connectivity, boundary types,
  decomposition, solver image, recipe/effective dictionary, flow settings,
  primary seed and acceptance policy. A cache certificate matches all of the
  inputs relevant to that certificate. A usable initial field is not a valid
  acceptance certificate under a changed numerical model.
- Family diagnostics: main/flap wall faces, local refinement distributions at
  main TE/flap TE/slot, cell types, layers and coverage, quality statistics,
  CAD-to-wall deviation. Counts can flag a switch but cannot prove equivalence.
- A 1e-12 coordinate difference changes an exact hash but need not trigger
  mesh recovery. Record why a tolerance-based diagnostic is comparable without
  weakening exact checkpoint verification.

## Trust and paired comparisons

Use physically consistent baseline/candidate pairs for each recipe j:
`gain_j = CL(candidate,j) - CL(base,j)`. Compare this with fixed-connectivity
gain from the optimization mesh. The ratio is informative only when predicted
gain is positive and larger than measured noise. Topology change alone is not
a rejection, and a good ratio from one interior point does not justify expansion.
Normalized trust utilization is max_i(abs(step_i)/radius_i), using the actually
selected interpolated point and each variable's physical units.

Choose recipes by resolution, quality, convergence, perturbation smoothness
and consistency of paired gains. Do not maximize CL over mesh recipes. Retain
all trials, including negative gains. If credible recipes disagree on sign or
the mismatch cannot be separated from solver/branch uncertainty, return HOLD.
The 0.0005 stabilization target is provisional; do not replace it by a looser
value after seeing an attractive candidate. Freeze the policy before a batch.

When switching recipe, evaluate the accepted base under the new recipe first.
Record old/new base CL as a model offset, not geometric improvement. A
transactional rebase creates a new working checkpoint, recomputes derivatives,
invalidates coloring/preconditioner and optimizer quasi-Newton history where
appropriate, and resets conservative local trust windows. Roll back completely
if primary capture or adjoint verification fails. Preserve the immutable
reference and cumulative geometry metadata. For cumulative gain claims,
re-evaluate the original anchor geometry on the final recipe; never add gains
across incompatible numerical models without an explicit common comparison.

## Stopping and derivative checks

Record requested angle, geometry/mesh revision, mapping/restoration events and
which scenario owns the state. Geometry-only and same-angle mapped changes
require residual convergence. Unknown state is conservative. A true unchanged
warm solve may use the existing native CL policy. This concerns solve acceptance;
the separate CL-only report keeps non-required residual/continuity/adjoint statuses.

Make the cumulative iteration cap explicit. The confirmed synthetic 3900+500
case must not silently pass as an in-budget 4000 solve. If native APIs cannot
enforce an exact remaining budget without rebuilding, report bounded overshoot
and reject budget eligibility; preserve independently observed residual convergence.
Do not rebuild the image as an incidental optimization.

Directional derivative checks restore equivalent seeds for plus/minus cases,
use residual-only solves, and retain actual physical DV increments. Start with
mainShape[10]; expand to flap shape, AOA, flap rotation, both translations and
the c1 direction. Test CL, probe margin, custom separation and active geometric
constraints. Check convergence of finite differences with step halving and the
Taylor remainder until numerical noise dominates. A successful adjoint linear
solve or agreement between two adjoint runs is not independent verification.

## Study launcher protocol (implemented by T06)

Entry point:

```bash
python3 migration/launch_topology_study.py \
  --study studies/adaptive_topology/<name>.json \
  --label <unique-label> --record logs/remote_<unique-label>.json
```

Also provide `--dry-run` (no mesh/solve), `--resume-record <path>` (same
identified snapshot and frozen study; never an unrelated generated root), and
a read-only collector. The task runner owns unique labels and does not pass
shell strings to this launcher. The launcher must write an early launch-intent
record before external mutation and atomically enrich it after confirmation,
so a local disconnect does not invite duplicate launches. Report uncertain
launches for reconciliation. Use an atomic per-case host-selection lease to
avoid concurrent launch races; exercise stale-lease recovery without killing
unrelated jobs.

The final local record must include label, remote_host (registry key),
remote_directory, monitor_relative_path (default logs/resource_watchdog.json),
container_id when applicable, resource unit, selected limits, exact source/image/
study hashes, seed record, timing comparability and monitor commands.
The remote JSON monitor must contain status `starting|monitoring|finished`,
exit_code, oom_killed (explicit false even for a successful mesh-only job),
case_dir, label, and matching container_id when present. Nonterminal or absent
records never count as completion. Exit 4 may mean a completed numerical
diagnostic; its succeeding analysis task decides whether the scientific gate
passes. Timeouts, disk stops and OOM are failures, never numerical conclusions.

Each study manifest defines version, role, checkpoint references, policy hash,
ordered cases, phases, retries, ranks, wall/memory/storage caps, per-solve cap,
stop conditions and evidence outputs. Each case is keyed by input hashes and
has pending/running/complete/rejected/failed status written atomically. Resume
only completed matching cases; keep a failed attempt's evidence and start a
new isolated attempt when its mutable state is untrusted. Use immutable source
snapshots. A running script must not source files later edited by another task.

No study can expand silently beyond its declared case count or budget. Study
scripts can perform their authorized sequence independently; the chat agent
returns after launch. Mesh generation and CFD remain on the selected solver
host. Collect small JSON/CSV/log tails, plots and source manifests locally;
large fields stay with named restart checkpoints remotely.

## Completion and failure handling

The task runner checks every listed acceptance boolean, hashed evidence and
required commands. It does not infer physical correctness from an LLM report.
Scientific analysis tasks must independently recompute numerical gates; code
reviews and the final audit use fresh sessions and raw evidence.

If a gate fails, do not execute later jobs. Repair/retry the current task, or
invalidate its preparation task and descendants to revise the experiment
within scope. Changing the physical model, mesher family, fairness bounds or
definition of successful lift optimization requires an explicit scope decision.
Do not automatically proceed to costly multi-start searches while mesh/branch
comparisons remain unreliable.
