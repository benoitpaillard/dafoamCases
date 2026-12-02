#!/usr/bin/env python3
"""Plan/status queries for tasks/run_task.sh: current task, validation, next pick.

Validation never launches anything. For a remote CFD task it reads the
resource monitor record over SSH and updates the local launch record.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLAN = ROOT / "tasks/plan.json"
STATUS = ROOT / "logs/tasks/status.json"
NOTES = ROOT / "logs/tasks"

sys.path.insert(0, str(ROOT / "migration"))


def host_ssh_args(host):
    """ssh options + target for a registry host (migration/hosts.json); bare host otherwise."""
    try:
        import solver_hosts
        registry = solver_hosts.load_registry()
        if host in registry["hosts"]:
            return solver_hosts.ssh_args(registry, host)
    except (ImportError, OSError, KeyError, ValueError):
        pass
    return [host]


STILL_RUNNING = 75  # EX_TEMPFAIL: nothing wrong, try again later
NOT_LAUNCHED = 76   # the launch command never produced its record; re-run it


def load_plan():
    return json.loads(PLAN.read_text())


def tasks_by_id(plan=None):
    plan = plan or load_plan()
    return {t["id"]: t for t in plan["tasks"]}


def load_status():
    if not STATUS.exists():
        return {"done": {}}
    state = json.loads(STATUS.read_text())
    state.setdefault("done", {})
    return state


def save_status(state):
    STATUS.parent.mkdir(parents=True, exist_ok=True)
    STATUS.write_text(json.dumps(state, indent=2) + "\n")


def now():
    return datetime.now(timezone.utc).isoformat()


def ready_tasks(plan, state):
    done = state["done"]
    return [t for t in plan["tasks"]
            if t["id"] not in done and all(d in done for d in t["depends_on"])]


def current_task(plan, state):
    """The task launched last and not finished; inferred from logs when unset."""
    current = state.get("current")
    if current and current.get("id") not in state["done"] and current.get("id") in tasks_by_id(plan):
        return current["id"]
    newest = None
    for path in NOTES.glob("*-*Z.*"):
        task_id = path.name.split("-", 1)[0]
        if task_id in state["done"] or task_id not in tasks_by_id(plan):
            continue
        stamp = path.stat().st_mtime
        if newest is None or stamp > newest[1]:
            newest = (task_id, stamp)
    return newest[0] if newest else None


def pick_next(plan, state, prefer_critical=True):
    ready = ready_tasks(plan, state)
    if not ready:
        return None
    if prefer_critical:
        critical = [t for t in ready if t.get("critical")]
        if critical:
            return critical[0]["id"]
    return ready[0]["id"]


def run_shell(command, timeout=900):
    return subprocess.run(["bash", "-c", command], cwd=ROOT, capture_output=True, text=True, timeout=timeout)


def validate_agent(task):
    checks = []
    note = NOTES / f"{task['id']}.md"
    checks.append(("completion note logs/tasks/%s.md" % task["id"], note.is_file() and note.stat().st_size > 0, ""))
    result = run_shell("bash migration/check_project.sh")
    checks.append(("migration/check_project.sh", result.returncode == 0, (result.stdout + result.stderr).strip()[-600:]))
    if task.get("validate"):
        result = run_shell(task["validate"])
        checks.append((f"task check: {task['validate']}", result.returncode == 0, (result.stdout + result.stderr).strip()[-600:]))
    return checks, 0


def validate_commit(task):
    result = run_shell("git status --porcelain -- . | grep -q . && exit 1 || exit 0")
    checks = [("scoped working tree clean (committed)", result.returncode == 0, "")]
    if task.get("validate"):
        extra = run_shell(task["validate"])
        checks.append((f"task check: {task['validate']}", extra.returncode == 0, (extra.stdout + extra.stderr).strip()[-600:]))
    return checks, 0


def validate_cfd(task):
    record_path = ROOT / task["launch_record"]
    if not record_path.is_file():
        return [(f"launch record {task['launch_record']}", False,
                 "missing: the launch did not complete (see its logs/tasks/<id>-*.log)")], NOT_LAUNCHED
    record = json.loads(record_path.read_text())
    host, remote = record["remote_host"], record["remote_directory"]
    probe = subprocess.run(
        ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=20", *host_ssh_args(host),
         f"cat {remote}/logs/resource_watchdog.json; echo ---; "
         f"docker inspect --format '{{{{.State.Status}}}} {{{{.State.ExitCode}}}} {{{{.State.OOMKilled}}}}' "
         f"$(cat {remote}/logs/container.id) 2>/dev/null || echo 'container absent'"],
        capture_output=True, text=True, timeout=60)
    if probe.returncode != 0:
        return [(f"ssh {host}", False, probe.stderr.strip()[-400:])], 0
    watchdog_text, _, container_line = probe.stdout.partition("---")
    watchdog = json.loads(watchdog_text)
    status = watchdog.get("status")
    if status in ("monitoring", "running", None):
        return [("resource monitor", False, f"status={status}: still running on {host}")], STILL_RUNNING
    # Diagnostic runs (perturbation/cold-start tests) may declare that a policy
    # rejection is a legitimate outcome, e.g. exit 4 = "remeshed baseline failed
    # robust validation"; the evidence is complete and the analysis task reads it.
    accepted = [int(c) for c in task.get("accept_exit_codes", [0])]
    exit_code = watchdog.get("exit_code")
    container_state = container_line.strip().split()
    checks = [
        ("monitor finished", status == "finished", f"status={status}"),
        (f"exit code in {accepted}", exit_code in accepted,
         f"exit_code={exit_code}" + (" (4 = policy rejection of the remeshed baseline)" if exit_code == 4 else "")),
        ("not OOM-killed", watchdog.get("oom_killed") is False, f"oom_killed={watchdog.get('oom_killed')}"),
        ("container state", "container absent" in container_line
         or (container_state[:1] == ["exited"] and container_state[1:2] and int(container_state[1]) in accepted),
         container_line.strip()),
    ]
    if exit_code in accepted and exit_code != 0:
        print(f"  note: exit {exit_code} accepted as a diagnostic outcome (policy rejection), recorded as policy_rejected")
    record.update({"status": status, "exit_code": exit_code, "oom_killed": watchdog.get("oom_killed"),
                   "policy_rejected": exit_code == 4,
                   "finished_at": watchdog.get("finished_at"), "validated_at": now(),
                   "resources": {k: watchdog.get(k) for k in ("duration_seconds", "samples", "sampled_peak_memory_gib",
                                                              "minimum_free_disk_gib", "minimum_free_inodes") if k in watchdog}})
    record_path.write_text(json.dumps(record, indent=2) + "\n")
    return checks, 0


def validate(task_id):
    task = tasks_by_id()[task_id]
    kind = task["kind"]
    if kind in ("agent", "decision"):
        checks, code = validate_agent(task)
    elif kind == "shell" and task.get("launch_record"):
        checks, code = validate_cfd(task)
    elif kind == "shell":
        checks, code = validate_commit(task)
    else:
        raise SystemExit(f"Unknown task kind: {kind}")
    for name, ok, detail in checks:
        print(f"  [{'ok' if ok else 'FAIL'}] {name}" + (f" -- {detail}" if detail and not ok else ""))
    if code in (STILL_RUNNING, NOT_LAUNCHED):
        return code
    return 0 if all(ok for _, ok, _ in checks) else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("current")
    pick = sub.add_parser("pick-next")
    pick.add_argument("--no-critical", action="store_true")
    pick.add_argument("--assume-done", metavar="ID", help="treat this task as done (dry runs)")
    val = sub.add_parser("validate")
    val.add_argument("task_id")
    setcur = sub.add_parser("set-current")
    setcur.add_argument("task_id")
    sub.add_parser("clear-current")
    args = parser.parse_args()
    plan, state = load_plan(), load_status()
    if args.command == "current":
        current = current_task(plan, state)
        print(current or "")
    elif args.command == "pick-next":
        if args.assume_done:
            state["done"][args.assume_done] = {"at": now(), "note": "assumed"}
        print(pick_next(plan, state, not args.no_critical) or "")
    elif args.command == "validate":
        if args.task_id not in tasks_by_id(plan):
            raise SystemExit(f"Unknown task id: {args.task_id}")
        sys.exit(validate(args.task_id))
    elif args.command == "set-current":
        state["current"] = {"id": args.task_id, "started_at": now()}
        save_status(state)
    elif args.command == "clear-current":
        state.pop("current", None)
        save_status(state)


if __name__ == "__main__":
    main()
