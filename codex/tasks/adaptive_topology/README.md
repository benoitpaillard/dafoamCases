# Adaptive topology plan and sequential runner

Prepared October 9, 2026. This is the successor to the completed October 7
plan. The original `tasks/plan.json`, `tasks/run_task.sh` and
`logs/tasks/status.json` retain their existing meaning and progress.

**Deliverable now:** a runnable task orchestrator, 36 detailed tasks, model/
effort assignments, acceptance gates, proposed policy and implementation
contracts. The adaptive CFD controller and study tools are **future task
outputs**, not implemented capabilities of this planning package. No CFD or
LLM task was launched while preparing it.

## Start and continue

From the case directory:

```bash
./tasks/run_adaptive_topology.sh doctor
./tasks/run_adaptive_topology.sh list
./tasks/run_adaptive_topology.sh show T00
./tasks/run_adaptive_topology.sh advance --dry-run
./tasks/run_adaptive_topology.sh advance
```

The last command starts T00 in an interactive Claude Code session. Finish that
task, inspect its completion/evidence, then run the same command again:

```bash
./tasks/run_adaptive_topology.sh advance
```

Each invocation validates the active task, marks it complete only on success,
and starts **at most one** next task. After a detached mesh/CFD/optimization
launch it returns immediately. Resume with `advance` when that job finishes.
If it is still running, the runner returns 75 without advancing or waiting.

**Advance can launch the next real job.** To validate/complete a task without
starting its successor:

```bash
./tasks/run_adaptive_topology.sh validate
./tasks/run_adaptive_topology.sh complete
./tasks/run_adaptive_topology.sh next
```

For noninteractive agent tasks, use `advance --headless`. The option applies
only to the next LLM session; deterministic job tasks never use an LLM.
There is deliberately no unattended loop crossing failed scientific gates.
You do not need to manually mark a launched job done.

## Commands

| Command | Behaviour |
| --- | --- |
| `list` / `status` | Show recorded done/active/ready/blocked state; does not poll hosts |
| `next` | Show active/ready tasks |
| `show T07` | Read the full task contract, assigned model and prompt without executing it |
| `run T00` | Start a specific ready task; unfinished dependencies cannot be bypassed |
| `advance` | Validate current task, complete it, start one successor |
| `advance --headless` | Same, with the next agent running in Claude print mode |
| `advance --dry-run` | Show the proposed action without writes, SSH, checks or LLM calls |
| `validate` | Verify active attempt and evidence; does not mark done or launch anything |
| `complete` | Validate and mark active task done; does not start another task |
| `reconcile-agent --attempt-id ID --reason TEXT` | Explicitly validate and complete a recovered agent whose exit was never recorded; preserves the unknown process exit, records a checksummed reconciliation receipt, and starts no successor |
| `retry` | Preserve the active attempt and start a fresh attempt of the same task |
| `adopt logs/remote_<label>.json` | Attach a recovered record with the active attempt's exact label; no launch |
| `invalidate T13 --reason "revise pairing after failed gate"` | Invalidate T13 and dependent completion, retaining all attempts/artifacts |
| `lint` | Check plan IDs, ordered dependencies, prompts, expected outputs and future file producers |
| `doctor` | Check local CLI/tools and both checkpoint manifests; no paid model request or solver |
| `doctor --remote` | Also probe registered solver hosts, read-only |

A specific `run` refuses a second active task. All tasks have a sequential
predecessor so the order is explicit. A process lock prevents two runner
invocations from mutating progress concurrently. Read-only commands do not
create a state directory. `--dry-run` on an active attempt only describes its
next validation; it does not pretend that validation passed.

## Models and effort

The installed Claude Code CLI was inspected: **2.1.295**, with `--model`,
`--effort`, interactive and print modes available. Model authentication,
provider entitlements and paid inference were not tested.

- **Opus / xhigh:** coupled numerical/controller design, derivative verification,
  critical rebase integration and independent scientific audits.
- **Opus / high:** numerical study design, result interpretation and scientific
  gates with well-defined methods.
- **Sonnet / high:** implementation against explicit contracts, reporting,
  infrastructure, integration tests and packaging.
- **Job tasks:** no LLM model or effort; deterministic detached script launch.

These are the existing CLI's aliases, not hard-coded claims about the model
version available on your account. [Claude Code documents model aliases and
effort settings](https://code.claude.com/docs/en/model-config).
The runner records requested model/effort and the exact prompt per attempt;
the CLI session identifies the resolved model. Pin a full model ID when desired:

```bash
./tasks/run_adaptive_topology.sh advance --model <available-full-model-id> --effort high
```

`CLAUDE_BIN=/absolute/path/to/claude` overrides discovery. The runner does not
silently substitute another model after an error. It uses normal CLI
permissions; headless mode uses `acceptEdits` and a tool list for repository
work, tests and SSH. No permission bypass is enabled. If headless permission
denials block required commands, use interactive mode or configure the needed
CLI permission; inspect the attempt before retrying. The optional
`ADAPTIVE_CLAUDE_ALLOWED_TOOLS` variable supplies a comma-separated tool list.

## Task schedule

Each agent has a full prompt in `prompts/Txx.md`; the machine-readable plan
contains the same required outputs and acceptance IDs. Estimates are rough
work budgets, not guaranteed LLM wall times. The nine job wall caps total
**70 hours** if every job consumes its maximum; most controls should be much
shorter. Retries and explicit scope extensions are additional. No resources
are reserved by preparing this plan.

| ID | Task | Model / effort | Work estimate / job cap |
| --- | --- | --- | --- |
| T00 | Freeze inputs, policy interpretation and evidence inventory | opus / high | 1–2 h agent |
| T01 | Launch the required workflow-refactor confirmation | Shell / no LLM | Launch minutes; ~5–15 min CFD |
| T02 | Analyze the refactor confirmation and qualify the control | opus / high | 1–2 h agent |
| T03 | Track transition solves and enforce iteration-budget semantics | opus / high | 3–5 h agent |
| T04 | Add model identity, topology fingerprints and cache qualification | sonnet / high | 3–5 h agent |
| T05 | Make CL-only diagnostics independent of print cadence | sonnet / high | 2–4 h agent |
| T06 | Build bounded study launch, resume and collection tooling | sonnet / high | 4–6 h agent |
| T07 | Prepare scaled fixed-connectivity derivative experiments | opus / xhigh | 4–6 h agent |
| T08 | Launch fixed-connectivity derivative study | Shell / no LLM | Launch minutes; up to 6 h CFD |
| T09 | Independently assess derivative accuracy | opus / xhigh | 2–4 h agent |
| T10 | Implement a small deterministic snappy recipe library | opus / high | 3–5 h agent |
| T11 | Launch mesh-only topology perturbation sweep | Shell / no LLM | Launch minutes; up to 2 h meshing |
| T12 | Analyze mesh stability and shortlist recipes | opus / high | 2–3 h agent |
| T13 | Prepare paired baseline/candidate evaluations | opus / high | 3–5 h agent |
| T14 | Launch paired mesh-recipe CFD study | Shell / no LLM | Launch minutes; up to 6 h CFD |
| T15 | Choose a locally reliable working mesh policy | opus / xhigh | 3–4 h agent |
| T16 | Implement the pure recovery and trust controller | opus / xhigh | 4–6 h agent |
| T17 | Integrate transactional recovery into the workflows | opus / xhigh | 5–8 h agent |
| T18 | Exercise workflow failures, interruption and restart locally | sonnet / high | 3–5 h agent |
| T19 | Independently review implementation and prepare the pilot | opus / xhigh | 3–5 h agent |
| T20 | Launch baseline, topology-recovery challenge and one-cycle pilot | Shell / no LLM | Launch minutes; up to 12 h CFD |
| T21 | Analyze the adaptive pilot and decide continuation readiness | opus / high | 3–4 h agent |
| T22 | Prepare repeated cycles and an interrupted/resumed comparison | opus / high | 2–4 h agent |
| T23 | Launch repeated cycles and the restart comparison | Shell / no LLM | Launch minutes; up to 12 h CFD |
| T24 | Verify repeated optimization and restart equivalence | opus / high | 3–4 h agent |
| T25 | Prepare paired base/best mesh-sensitivity study | opus / high | 2–4 h agent |
| T26 | Launch paired base/best refinement study | Shell / no LLM | Launch minutes; up to 6 h CFD |
| T27 | Assess mesh sensitivity of the actual lift improvement | opus / high | 3–4 h agent |
| T28 | Prepare branch and incidence-continuation diagnostics | opus / high | 2–4 h agent |
| T29 | Launch branch and angle-continuation study | Shell / no LLM | Launch minutes; up to 12 h CFD |
| T30 | Assess branch dependence and the usable lift envelope | opus / xhigh | 3–5 h agent |
| T31 | Prepare multiple starts under the verified adaptive policy | opus / high | 2–4 h agent |
| T32 | Launch bounded adaptive multistart optimization | Shell / no LLM | Launch minutes; up to 12 h CFD |
| T33 | Compare final designs and state the achieved optimum scope | opus / xhigh | 3–5 h agent |
| T34 | Package the validated optimizer workflow and restart capsule | sonnet / high | 3–5 h agent |
| T35 | Independent final acceptance audit | opus / xhigh | 3–5 h agent |

All steps are deliberately sequential. Mesh/CFD jobs use one selected host at
a time; the plan does not introduce agent delegation or concurrent campaigns.

## Gates and what "complete" means

The task result template is created per attempt:

```json
{
  "schema_version": 1,
  "task_id": "T02",
  "attempt_id": "<runner generated>",
  "task_signature": "<runner generated>",
  "status": "pass",
  "summary": "Concrete outcome",
  "checks": [
    {"id": "<required acceptance ID>", "passed": true, "detail": "Measured evidence"}
  ],
  "evidence": [
    {"path": "logs/analysis/adaptive_topology/control/summary.json", "sha256": "<digest>"}
  ],
  "open_questions": []
}
```

The real template includes **every** task-specific check, initially unset.
The agent also writes `completion.md`. The runner requires:

1. Successful agent process exit and unchanged task/common/policy contract.
2. Status `pass`, all listed acceptance checks explicitly true, and a nonempty
   completion note and summary.
3. Existing SHA-256-matching evidence including every required output.
4. For scientific review tasks, the separate declared gate JSON contains
   top-level `"go": true`. Missing/false go blocks even a passing task result.
5. Passing task commands and `migration/check_project.sh`.

This verifies the completion contract. Numerical analysis tasks must compute
their gates from raw evidence; the runner itself does not judge aerodynamic
truth. Independent reviews are T09, T15, T19, T21/T24/T27/T30/T33 and T35.

For a job task, completion means the matching remote monitor is terminal,
the container/study identity matches, the exit is allowed and it was not
OOM-killed. Exit 4 is allowed only where explicitly listed as a **completed
diagnostic rejection**. It is never scientific success. The next agent task
must collect and interpret the evidence. Resource stops and unknown monitor
states block advancement.

Main milestones:

| Gate | Required evidence |
| --- | --- |
| T02 | Refactor control reproduces primary/probe/capture/adjoint checks |
| T09 | Objective and critical constraint derivatives verified independently |
| T15 | A locally reliable mesh policy justified by matched paired gains |
| T19 | Controller, workflow and failure tests independently reviewed |
| T21 | Real topology recovery plus one bounded cycle qualified |
| T24 | Repeated remeshing and interrupted/resumed operation verified |
| T27 | Lift gain survives the declared refinement comparisons |
| T30 | Branch and incidence dependence support the declared objective |
| T33 | Completed starts compared on one qualified numerical model |
| T35 | Final source, scientific results and portable checkpoint audited |

## Failure, retry and recovery

If a code/analysis task fails, `advance` stops. Read its attempt directory,
repair within its scope, and use `retry` for a new session. Old prompt/result/
logs remain. A no-go scientific result is not a reason to weaken thresholds.

If the experiment must change, first finish/reconcile any active remote job,
then invalidate its preparation task, for example:

```bash
./tasks/run_adaptive_topology.sh invalidate T13 --reason "paired study requires an additional resolved perturbation"
./tasks/run_adaptive_topology.sh advance
```

This invalidates dependent **completion records only**. It does not delete
source, evidence or snapshots, stop remote work, or erase the valid checkpoint.
A running or unreachable remote job prevents invalidation/retry. A verified
terminal failed job can be invalidated or retried.

A launch interrupted before its local record is confirmed is **uncertain**.
The runner returns 76 and never automatically starts a replacement. Inspect
the saved invocation/launch log and the host through the registry. Recover
the original record using `adopt` when it exists. Only after establishing no
job started may you use:

```bash
./tasks/run_adaptive_topology.sh retry --confirmed-not-started
```

Confirmed retries use a new label and attempt directory. Resuming an existing
study is a separate operation through the T06 launcher's `--resume-record`
contract; do not call a fresh launch a resume. All late/source/policy changes
must invalidate the affected scientific qualification.

Exit codes: 0 means the requested runner action succeeded (which can mean
"launched", not "science passed"); 75 means still running/runner busy;
76 means uncertain or missing launch record; 3 means missing required local
tool; 1/2 mean gate/configuration/command errors.

## Encapsulation and artifact locations

```text
tasks/
  run_adaptive_topology.sh       # the user command
  adaptive_topology/
    README.md                   # usage and complete schedule
    architecture.md             # controller, comparison and study contracts
    common.md                   # instructions attached to every agent session
    policy.json                 # proposed limits; T00 freezes a separate copy
    plan.json                   # ordered tasks, models, outputs and checks
    runner.py                   # independent task executor
    prompts/T00.md ... T35.md    # 27 agent prompts; job argv live in plan.json
logs/
  tasks/adaptive_topology/
    state.json                  # new plan only, not the old task status
    Txx/<timestamp_unique-id>/
      invocation.json           # model, effort, argv, task identity
      prompt.md                 # exact agent prompt
      result.json               # task checks and hashed evidence
      completion.md             # human-readable result
      process.log               # jobs and headless agents
      validation_*.log
      monitor_last_read.json    # jobs
      verification.json         # saved only when completed
  analysis/adaptive_topology/    # compact scientific reports, created by tasks
studies/adaptive_topology/       # future frozen study manifests, created by tasks
post/topology/                  # future pure scientific/controller modules
mesh/recipes/                   # future versioned snappy recipes
migration/topology/             # future detached study implementation
```

Interactive Claude transcripts remain in the CLI's own session history; the
runner always saves its prompt and invocation. It never packages credentials.
Existing solver/postprocessing files stay in place; new modules use adapters.
The logs directory is ignored by Git; preserve/transfer it deliberately when
moving task progress to another workstation. Source plan/prompts are small
versionable files, while runtime records and CFD fields are separate.

## First scientific experiment and limits

T01 runs the already required unchanged-geometry control after T00 inventories
the reference. The next CFD experiment is fixed-connectivity derivative
verification; mesh recipes are explored only after gradients are credible.
Controller recovery is tested on the actual c1 topology cliff, and candidate
and baseline are re-evaluated together whenever the numerical model changes.

The proposed 0.0005 stabilization tolerance and 0.8 trust-utilization gate need
evidence; T00 freezes their interpretation before implementation. The
historical 0.002 gain rule and physical/fairness constraints are retained.
No plan task may choose the highest-CL topology to manufacture lift gains.
If a gate remains unresolved, preserve the best qualified checkpoint and stop
the affected campaign. Unsteady/experimental validation is a conditional
extension when steady branch evidence cannot support the claim, not an
automatic new physics/model change.

## Package verification

Preparation checks are recorded in
`logs/analysis/adaptive_topology_plan_20261009/`.
All 250 project unit tests passed, including 28 new runner tests, along with
the project static checks. Both checkpoint bundles verified (2,334 and 37
files). Local `doctor`, plan lint and the dry run passed; the package is
included by the existing source snapshot tool. No new task state was created.
`verification.json` records these results and package hashes.
The runner's regression tests use temporary workspaces, a fake CLI and mocked
SSH; no paid model calls or solver jobs are involved:

```bash
python3 post/test_adaptive_task_runner.py
bash migration/check_project.sh
```

The plan uses existing Claude Code interfaces documented in the
[CLI reference](https://code.claude.com/docs/en/cli-reference).
The local CLI help was checked; individual model access remains a runtime
account property. Nothing in this package changes the solver's current policy.
