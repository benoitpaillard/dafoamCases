# Instructions for every adaptive-topology task

Work only in the codex/ case of dafoamCases. Read AGENTS.md, the current top
of HANDOFF.md, docs/FINDINGS_AND_DECISIONS.md (especially 18–23), the relevant
docs/MIGRATION.md sections, tasks/adaptive_topology/README.md, architecture.md
and policy.json. Read the named predecessor outputs and its completion note
from logs/tasks/adaptive_topology/state.json before editing. Inspect the dirty
worktree; preserve unrelated and sibling-case work. Do not commit or push.

This is one task in a sequential plan, not authorization to execute later tasks.
Agent tasks implement, inspect, analyze and run short local checks. They do NOT
launch CFD, mesh sweeps, optimizations, substantial downloads or builds. Job
tasks launch the separately prepared bounded detached script; confirm its job
and monitor, record it, and return. Never remain active waiting for a job.
Read-only remote collection and brief solver API/import checks are allowed in
agent tasks when specified. Use migration/solver_hosts.py and hosts.json for
remote selection and SSH arguments. Keep one solver job of this case across
hosts. The next explicit job task owns its launch. Missing required tools:
stop affected work, record the real failure and exact setup needed; do not
silently substitute a different solver or mesher.

Keep snappy for exploration and validation and the exact recorded solver
image. Reference CL=3.3946931488 from October 5 remains the historical anchor.
The c1 candidate CL=3.4043072580 is a test geometry, not a promoted reference.
Never restore failed root CAD/fields as a seed. Keep reference/analytic_cad
and handoff/ immutable. Maintain cumulative thickness, volume, translation
and curvature at every local rebase; retain both primary and probe identity.
Separate solver convergence, CL-only reporting, design acceptance, primary
restart qualification and adjoint qualification. Residual/continuity/adjoint
outcomes do not veto the independent CL-only label. Transition solves must
follow the explicit production stopping rule. Derivative experiments use
residual-only convergence. Do not hide topology/model error by increasing the
cap or loosening physics/fairness. Changing a working mesh model requires
re-evaluating base and candidate on the same recipe; it is never a lift gain.

policy.json contains proposed engineering thresholds, with T00 assigned to
freeze their interpretation before implementation. A threshold is not a
universal physical fact. Report measured uncertainty, dimensional units and
inconclusive cases. Do not relax a gate merely to continue the plan. An
inconclusive or failed scientific gate leaves this task blocked/fail and stops
advance. Preserve failed results. Fix the cause, or describe the required
scope change; do not claim the entire objective achieved from partial passes.

Use the smallest coherent modules under post/topology/, mesh/recipes/ and
migration/topology/ as assigned. Keep the current public launchers compatible.
Do not perform a wholesale rewrite of runScript.py or the bash workflows.
Add substantive regression tests in post/test_topology_*.py, discovered by
migration/check_project.sh. New nested Python modules need static-check coverage.
Use saved fixtures before running CFD; freeze a compact reference log/report
with source SHA-256 and provenance. Avoid making tests depend on untracked
analysis directories if a small checked-in fixture suffices.

Every agent task writes completion.md and fills the provided result.json in
the exact attempt directory supplied by the runner. Include changed files,
commands/checks actually run, results, limitations, and next steps. Keep the
identity fields unchanged. Set status to pass, fail or blocked. Set each
required check's passed to a JSON boolean and explain its evidence in detail.
Evidence is an array of {"path": "repo/relative/file", "sha256": "..."}; include
all task expected_files, generated reports and meaningful test logs. Recompute
hashes after writing final output. Do not hash the result itself. A script exit
0, an empty output or a completion note alone is not scientific evidence.
If the task declares scientific_gate in plan.json, that JSON file must contain
top-level "go": true only when the independently calculated acceptance criteria
pass. Include metrics, limits, uncertainty and reasons; false or missing go
blocks the runner even if result.json incorrectly says pass.
Run bash migration/check_project.sh and any task-specific checks before a pass;
the runner independently repeats the required checks. Do not change runner
state or mark your own task done. Update existing durable findings/handoff
only when scientific conclusions change; runtime outputs live under logs/.

Independent-review tasks must check the implementation and raw evidence, not
merely restate the implementation task's claims. The plan assigns a fresh
session for every task; it does not authorize parallel agents or solver jobs.

Do not migrate caches, processor directories, credentials, PID state or large
image archives into Git. Preserve restart meshes/fields remotely and collect
compact checksummed evidence locally. A final result is the best validated
local steady-RANS design under the declared mesh/branch policy, not a global
physical maximum.
