# Task plan runner

For the October 9 successor plan, use
[`adaptive_topology/README.md`](adaptive_topology/README.md) and
`./tasks/run_adaptive_topology.sh advance`. It contains 36 sequential tasks
for snappy topology exploration, stabilization and validated lift optimization,
with independent progress and evidence gates. Start with `doctor`, `list` and
`advance --dry-run`. The completed October 7 plan below remains available.

`plan.json` is the October 7 task plan (findings sections 17 onward) with one
entry per task: phase, kind, assigned Claude model and effort, dependencies,
and a self-contained prompt or shell command. `run_task.sh` launches them from
the terminal; `logs/tasks/status.json` tracks what you have marked done.

```bash
tasks/run_task.sh list            # every task with ready/blocked/done status
tasks/run_task.sh next            # what can start now
tasks/run_task.sh show 1.3        # read the exact prompt before launching
tasks/run_task.sh run 1.1         # interactive Claude Code session, plan model/effort
tasks/run_task.sh run 1.1 --headless   # non-interactive, logged to logs/tasks/
tasks/run_task.sh run 1.2         # shell task: launches the remote CFD control, then returns
tasks/run_task.sh done 1.2 "CL=... analyzed"   # mark complete to unblock dependents
tasks/run_task.sh validate 1.3    # run only the completion checks
tasks/run_task.sh advance         # validate the task in progress, mark it done, start the next
tasks/run_task.sh advance --headless --pick 4.1   # forward run options; choose the next task
```

`advance` is the one-command loop. Validation depends on the kind: an agent
or decision task needs its `logs/tasks/<id>.md` note, a passing
`migration/check_project.sh` and the task's own `validate` check from
`plan.json` (e.g. findings section 18 exists after 1.3, the continuation
launcher exists after 2.1); the commit task needs a clean scoped tree; a CFD
task needs the remote monitor to report `finished`, exit 0, not OOM-killed —
if it is still running, `advance` exits 75 without marking or starting
anything, so it is safe to call repeatedly. A diagnostic CFD task can declare
`accept_exit_codes` (e.g. `[0, 4]`: exit 4 is the workflow's "remeshed
baseline failed robust validation" rejection); such a rejection then counts
as a completed run, the record gets `policy_rejected: true`, and the
analysis task interprets it. If a CFD task's launch never
completed (no `logs/remote_<label>.json`, e.g. the host was busy), `advance`
re-runs that launch instead of moving on. A failed validation stops with the
failing check; nothing is marked (use `done <id> "reason"` to override).

CFD tasks pick their host automatically among jony1, jony3 and jony4
(`tasks/run_task.sh hosts` shows the live probe; `migration/hosts.json` is the
registry). A host must have the exact solver image, enough RAM/disk/cores,
the seed checkpoint and no running job of this case; the reference host
jony3 is preferred for comparable timings. `REMOTE_HOST=jony4 tasks/run_task.sh
advance` pins a host, `ALLOW_SHARED_HOST=1` allows a host busy with another
project's container (the record then sets `timing_comparable: false`). When
no host is eligible the launch stops and lists each host's blocker; `advance`
re-runs the launch next time. The
next task is the first ready one on the critical path (`"critical": true`),
otherwise the first ready task in plan order.

Kinds:

- `agent`: `claude --model <alias> --effort <level>` with `common_instructions`
  appended to the system prompt and the task prompt as the opening message.
  Interactive by default so you can watch and steer; `--headless` uses
  `claude -p` with `acceptEdits` and a conservative tool allowlist
  (`CLAUDE_ALLOWED_TOOLS`, `CLAUDE_PERMISSION_MODE` override it).
- `decision`: always interactive (Fable), ends with a recorded decision.
- `shell`: a deterministic command — the scoped commit (`commit_scoped.sh`,
  asks before committing) or a remote CFD launch through
  `migration/launch_remote_control.sh`, which pushes a checksummed snapshot to
  jony3, seeds the October 5 checkpoint, starts the bounded detached run and
  returns. Wait for `resource_watchdog.json` to say `finished` before marking
  the task done and launching its analysis task.

Agents never mark tasks done; you do, after reading their `logs/tasks/<id>.md`
note. Dependencies are advisory (`--force` overrides) but the order on the
critical path matters: 0.1 → 1.1 → 1.2 → 1.3 → 1.4 → 1.5 → 1.6 → 1.7 → 2.1 →
2.2 → 2.3. Phase 3 and 4 tasks fill CFD waiting time.

Models: `haiku` for mechanical, fully specified steps; `sonnet` for
implementation against a spec with tests; `opus` for numerical analysis,
workflow-contract changes and go/no-go interpretation; `fable` only for the
cross-cutting policy decision. Override per launch with `--model`/`--effort`.
The runner finds `claude` on `PATH` or in the VS Code extension; set
`CLAUDE_BIN` otherwise.
