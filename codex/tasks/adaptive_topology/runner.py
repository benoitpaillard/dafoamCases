#!/usr/bin/env python3
"""Run one adaptive-topology task at a time, with explicit scientific gates."""
from __future__ import annotations

import argparse
import contextlib
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
from datetime import datetime, timezone
import uuid

ROOT = Path(__file__).resolve().parents[2]
PACKAGE = Path("tasks/adaptive_topology")
RUNNING = 75
UNCONFIRMED = 76


class TaskError(Exception):
    def __init__(self, message, code=1):
        super().__init__(message)
        self.code = code


def now():
    return datetime.now(timezone.utc).isoformat()


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def atomic_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    temporary.write_text(json.dumps(value, indent=2, allow_nan=False) + "\n")
    temporary.replace(path)


def within(root, relative):
    path = Path(relative)
    if path.is_absolute() or ".." in path.parts:
        raise TaskError(f"Expected a repository-relative path: {relative}")
    resolved = (root / path).resolve()
    if not resolved.is_relative_to(root.resolve()):
        raise TaskError(f"Path escapes workspace: {relative}")
    return resolved


def find_claude():
    configured = os.environ.get("CLAUDE_BIN")
    if configured:
        candidate = shutil.which(configured)
        if not candidate:
            raise TaskError("CLAUDE_BIN is not executable; correct its path.", 3)
        return candidate
    found = shutil.which("claude")
    if found:
        return found
    candidates = sorted(Path.home().glob(".vscode/extensions/anthropic.claude-code-*/resources/native-binary/claude"))
    if candidates and os.access(candidates[-1], os.X_OK):
        return str(candidates[-1])
    raise TaskError("Claude Code CLI unavailable. Install https://code.claude.com/docs/en/setup or set CLAUDE_BIN. No task started.", 3)


class Runner:
    def __init__(self, root=ROOT):
        self.root = Path(root).resolve()
        self.package = self.root / PACKAGE
        self.plan_path = self.package / "plan.json"
        self.plan = json.loads(self.plan_path.read_text())
        self.tasks = {task["id"]: task for task in self.plan["tasks"]}
        self.log_root = within(self.root, self.plan["state_directory"])
        self.state_path = self.log_root / "state.json"

    def state(self):
        if not self.state_path.exists():
            return {"schema_version": 1, "plan_id": self.plan["id"], "done": {}, "history": []}
        state = json.loads(self.state_path.read_text())
        if state.get("plan_id") != self.plan["id"]:
            raise TaskError("State belongs to a different plan; refusing to reuse it.")
        return state

    def save(self, state):
        atomic_json(self.state_path, state)

    @contextlib.contextmanager
    def lock(self):
        self.log_root.mkdir(parents=True, exist_ok=True)
        with (self.log_root / ".runner.lock").open("a") as stream:
            try:
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise TaskError("Another task runner is active; no second task started.", RUNNING) from exc
            yield

    def task(self, task_id):
        if task_id not in self.tasks:
            raise TaskError(f"Unknown task: {task_id}", 2)
        return self.tasks[task_id]

    def ready(self, state):
        return [t for t in self.plan["tasks"] if t["id"] not in state["done"]
                and all(dep in state["done"] for dep in t["depends_on"])]

    def signature(self, task):
        data = {"task": task, "common": (self.package / "common.md").read_text(),
                "policy": (self.package / "policy.json").read_text()}
        if task.get("prompt_file"):
            data["prompt"] = within(self.root, task["prompt_file"]).read_text()
        return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()

    def lint(self):
        seen = set()
        produced = set()
        if self.plan.get("schema_version") != 1:
            raise TaskError("Unsupported plan schema")
        if len(self.tasks) != len(self.plan["tasks"]):
            raise TaskError("Duplicate task IDs")
        for task in self.plan["tasks"]:
            if not re.fullmatch(r"T\d{2}", task["id"]):
                raise TaskError(f"Invalid task ID: {task['id']}")
            if any(d not in seen for d in task["depends_on"]):
                raise TaskError(f"Unknown, forward or cyclic dependency: {task['id']}")
            if task["kind"] not in ("agent", "job"):
                raise TaskError(f"Invalid task kind: {task['id']}")
            if not task.get("acceptance"):
                raise TaskError(f"Missing acceptance criteria: {task['id']}")
            ids = [c["id"] for c in task["acceptance"]]
            if len(set(ids)) != len(ids):
                raise TaskError(f"Duplicate acceptance IDs: {task['id']}")
            if task["kind"] == "agent":
                if not task.get("model") or task.get("effort") not in ("low", "medium", "high", "xhigh", "max"):
                    raise TaskError(f"Missing model/effort: {task['id']}")
                if not within(self.root, task["prompt_file"]).is_file():
                    raise TaskError(f"Missing prompt: {task['id']}")
            else:
                if not task.get("command") or not all(isinstance(a, str) for a in task["command"]):
                    raise TaskError(f"Job needs an argv array: {task['id']}")
                if "{label}" not in " ".join(task["command"]):
                    raise TaskError(f"Job must carry its unique label: {task['id']}")
                if task.get("model") is not None or task.get("effort") is not None:
                    raise TaskError(f"A deterministic job should not launch an LLM: {task['id']}")
            for path in task.get("expected_files", []) + task.get("requires_files", []):
                within(self.root, path)
            for path in task.get("requires_files", []):
                if not within(self.root, path).is_file() and path not in produced:
                    raise TaskError(f"Missing prerequisite has no earlier producer: {task['id']}: {path}")
            produced.update(task.get("expected_files", []))
            seen.add(task["id"])
        print(f"Plan valid: {len(seen)} tasks; dependencies, prompts and acceptance IDs checked.")

    def show(self, task_id):
        task = self.task(task_id)
        print(json.dumps(task, indent=2))
        if task.get("prompt_file"):
            print(within(self.root, task["prompt_file"]).read_text())

    def listing(self, only_next=False):
        state = self.state()
        current = state.get("current", {}).get("id")
        for task in self.plan["tasks"]:
            missing = [d for d in task["depends_on"] if d not in state["done"]]
            status = "done" if task["id"] in state["done"] else (
                "active" if task["id"] == current else "blocked" if missing else "ready")
            if only_next and status not in ("ready", "active"):
                continue
            print(f"{task['id']}  {status:7}  {task['kind']:5}  {task.get('model') or '-':7} "
                  f"{task.get('effort') or '-':6}  {task['title']}")
        if current:
            print(f"Active attempt: {state['current']['directory']}; use validate or advance.")

    def build_command(self, task, active, options, prompt="<task prompt>"):
        if task["kind"] == "job":
            return [item.replace("{label}", active["label"]).replace("{record}", active["launch_record"])
                    for item in task["command"]]
        model = options.model or task["model"]
        effort = options.effort or task["effort"]
        executable = "claude" if options.dry_run else find_claude()
        command = [executable, "--model", model, "--effort", effort,
                   "--name", f"adaptive topology {task['id']}",
                   "--append-system-prompt", (self.package / "common.md").read_text()]
        if options.headless:
            allowed = os.environ.get("ADAPTIVE_CLAUDE_ALLOWED_TOOLS",
                "Read,Edit,Write,Glob,Grep,Bash(python3 *),Bash(bash *),Bash(git status *),"
                "Bash(git diff *),Bash(ssh *),Bash(scp *),Bash(rg *),Bash(ls *),Bash(cat *),Bash(tail *)")
            command += ["--print", "--permission-mode", "acceptEdits", "--allowedTools", allowed]
        return command + ["--", prompt]

    def make_active(self, task):
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "_" + uuid.uuid4().hex[:6]
        label = f"at_{task['id'].lower()}_{stamp.lower()}"
        return {"id": task["id"], "attempt_id": stamp, "started_at": now(),
                "directory": str((self.log_root / task["id"] / stamp).relative_to(self.root)),
                "task_signature": self.signature(task), "label": label,
                "launch_record": f"logs/remote_{label}.json", "phase": "starting"}

    def start(self, task_id, options):
        state, task = self.state(), self.task(task_id)
        if state.get("current"):
            raise TaskError("A task is already active; use advance, retry or invalidate.")
        if task_id in state["done"]:
            raise TaskError("Task already complete; invalidate it and dependents to repeat it.")
        missing = [d for d in task["depends_on"] if d not in state["done"]]
        if missing:
            raise TaskError(f"Unfinished dependencies: {', '.join(missing)}")
        active = self.make_active(task)
        if options.dry_run:
            print(f"Would start {task_id}: {task['title']}")
            preview = self.build_command(task, active, options)
            if "--append-system-prompt" in preview:
                preview[preview.index("--append-system-prompt") + 1] = "<tasks/adaptive_topology/common.md>"
            print(shlex.join(preview))
            return 0
        for relative in task.get("requires_files", []):
            if not within(self.root, relative).is_file():
                raise TaskError(f"Required artifact missing: {relative}. Complete its preparation task first.")
        if task["kind"] == "agent":
            find_claude()  # Fail before changing progress when the required CLI is unavailable.
        directory = within(self.root, active["directory"])
        directory.mkdir(parents=True)
        if task["kind"] == "agent":
            template = {"schema_version": 1, "task_id": task_id, "attempt_id": active["attempt_id"],
                        "task_signature": active["task_signature"], "status": "pending", "summary": "",
                        "checks": [{"id": c["id"], "passed": None, "detail": c["description"]}
                                   for c in task["acceptance"]], "evidence": [], "open_questions": []}
            atomic_json(directory / "result.json", template)
            prompt = (within(self.root, task["prompt_file"]).read_text() +
                f"\n\nTHIS ATTEMPT\nTask {task_id}; attempt {active['attempt_id']}.\n"
                f"Write completion.md and fill the existing result.json in {active['directory']}/.\n"
                "Keep task_id, attempt_id and task_signature unchanged. Every required check must be assessed.\n"
                "Evidence entries are {path: repository-relative file, sha256: its SHA-256}.\n"
                "Use status pass/fail/blocked. An unresolved scientific gate must not be marked pass.\n")
            (directory / "prompt.md").write_text(prompt)
        else:
            prompt = ""
        command = self.build_command(task, active, options, prompt)
        active.update({"phase": "executing", "model": options.model or task.get("model"),
                       "effort": options.effort or task.get("effort"), "headless": options.headless})
        atomic_json(directory / "invocation.json", {**active, "argv": command})
        state["current"] = active
        self.save(state)
        print(f"Starting {task_id}; attempt files: {active['directory']}", flush=True)
        try:
            if task["kind"] == "agent" and not options.headless:
                code = subprocess.run(command, cwd=self.root).returncode
            else:
                with (directory / "process.log").open("w") as log:
                    with subprocess.Popen(command, cwd=self.root, stdout=subprocess.PIPE,
                                          stderr=subprocess.STDOUT, text=True, bufsize=1) as process:
                        for line in process.stdout:
                            print(line, end="", flush=True)
                            log.write(line)
                            log.flush()
                        code = process.wait()
        except (OSError, KeyboardInterrupt) as exc:
            active.update({"phase": "interrupted", "error": str(exc), "returned_at": now()})
            self.save(state)
            raise TaskError("Task interrupted. Inspect its attempt; reconcile a possible remote launch before retrying.") from exc
        active.update({"returncode": code, "returned_at": now(),
                       "phase": "awaiting_validation" if code == 0 else "command_failed"})
        self.save(state)
        if code:
            raise TaskError(f"Task command exited {code}; no completion recorded. Inspect {active['directory']}.")
        if task["kind"] == "job":
            if not (self.root / active["launch_record"]).is_file():
                raise TaskError("Launcher returned without its record. Reconcile the remote job; do not blindly relaunch.", UNCONFIRMED)
            print(f"Long job launched. Record: {active['launch_record']}. Stop here; use advance after it finishes.")
        else:
            print("Session returned. Review completion.md; advance validates this task before starting the next.")
        return 0

    def probe_job(self, task, active, require_success=True):
        record_path = within(self.root, active["launch_record"])
        if not record_path.is_file():
            raise TaskError("Launch record missing. Inspect launch log/host; adopt an existing record or retry --confirmed-not-started.", UNCONFIRMED)
        record = json.loads(record_path.read_text())
        if record.get("label") != active["label"]:
            raise TaskError("Launch record label does not match this attempt.")
        registry = json.loads((self.root / "migration/hosts.json").read_text())
        host = registry["hosts"].get(record.get("remote_host"))
        if not host:
            raise TaskError("Launch record must name a registered solver host.")
        remote = record["remote_directory"]
        monitor = record.get("monitor_relative_path", "logs/resource_watchdog.json")
        if not Path(remote).is_absolute() or Path(monitor).is_absolute() or ".." in Path(monitor).parts:
            raise TaskError("Invalid remote monitor path")
        script = "from pathlib import Path; print(Path(" + repr(str(Path(remote) / monitor)) + ").read_text())"
        command = ["ssh", "-oBatchMode=yes", "-oConnectTimeout=15", *host.get("ssh_options", []),
                   host["ssh_target"], "python3 -c " + shlex.quote(script)]
        probe = subprocess.run(command, capture_output=True, text=True, timeout=45)
        if probe.returncode:
            raise TaskError("Cannot inspect the remote monitor: " + probe.stderr[-500:])
        monitor_data = json.loads(probe.stdout)
        if record.get("container_id") and monitor_data.get("container_id") != record["container_id"]:
            raise TaskError("Monitor belongs to another container.")
        if monitor_data.get("label", active["label"]) != active["label"]:
            raise TaskError("Monitor belongs to another study.")
        if monitor_data.get("case_dir", remote) != remote:
            raise TaskError("Monitor belongs to another remote snapshot.")
        atomic_json(within(self.root, active["directory"]) / "monitor_last_read.json", monitor_data)
        status = monitor_data.get("status")
        if status in ("running", "monitoring", "starting"):
            raise TaskError("Job still running. Nothing marked done or launched; try advance later.", RUNNING)
        if status not in ("finished", "resource_stopped") or type(monitor_data.get("exit_code")) is not int or type(monitor_data.get("oom_killed")) is not bool:
            raise TaskError("Remote job has no verified terminal outcome; reconcile it before retry/invalidation.")
        if not require_success:
            return monitor_data
        if status != "finished" or monitor_data.get("oom_killed") is not False:
            raise TaskError(f"Job did not finish normally: {status}; inspect monitor_last_read.json")
        if monitor_data.get("exit_code") not in task.get("accept_exit_codes", [0]):
            raise TaskError(f"Job exited {monitor_data.get('exit_code')}; scientific success has not been established.")
        return monitor_data

    def validate(self, state, *, reconcile_unreturned=False):
        active = state.get("current")
        if not active:
            raise TaskError("No task is active.")
        task = self.task(active["id"])
        if self.signature(task) != active["task_signature"]:
            raise TaskError("Task instructions/policy changed during this attempt; retry against the new contract.")
        directory = within(self.root, active["directory"])
        if task["kind"] == "job":
            data = self.probe_job(task, active)
            return {"kind": "job", "at": now(), "monitor": data,
                    "meaning": "Execution complete; scientific acceptance is the next analysis task."}
        if active.get("returncode") != 0 and not (reconcile_unreturned and "returncode" not in active):
            raise TaskError("Agent did not return successfully; use retry after inspecting the attempt.")
        result = json.loads((directory / "result.json").read_text())
        for key, value in (("schema_version", 1), ("task_id", task["id"]),
                           ("attempt_id", active["attempt_id"]), ("task_signature", active["task_signature"]),
                           ("status", "pass")):
            if result.get(key) != value:
                raise TaskError(f"Result gate failed: {key}={result.get(key)!r}; expected {value!r}.")
        note = directory / "completion.md"
        if not result.get("summary") or not note.is_file() or note.stat().st_size == 0:
            raise TaskError("Missing completion note or result summary.")
        checks = result.get("checks", [])
        check_ids = [check.get("id") for check in checks]
        required = {check["id"] for check in task["acceptance"]}
        if set(check_ids) != required or len(check_ids) != len(required) or any(c.get("passed") is not True or not c.get("detail") for c in checks):
            raise TaskError("Every required acceptance check must appear once, explicitly passed with evidence explained.")
        if not result.get("evidence"):
            raise TaskError("A passing result needs hashed evidence.")
        evidence_paths = set()
        for entry in result["evidence"]:
            path = within(self.root, entry["path"])
            if not path.is_file() or digest(path) != entry["sha256"]:
                raise TaskError(f"Evidence missing or changed: {entry['path']}")
            evidence_paths.add(entry["path"])
        for path in task.get("expected_files", []):
            if path not in evidence_paths:
                raise TaskError(f"Required output must be included in hashed evidence: {path}")
        if task.get("scientific_gate"):
            gate_path = task["scientific_gate"]
            if gate_path not in evidence_paths or json.loads(within(self.root, gate_path).read_text()).get("go") is not True:
                raise TaskError(f"Scientific go/no-go gate is not true: {gate_path}")
        commands = list(task.get("validation_commands", []))
        if task.get("project_checks", True):
            commands.append(["bash", "migration/check_project.sh"])
        for index, command in enumerate(commands):
            with (directory / f"validation_{index}.log").open("w") as log:
                result_code = subprocess.run(command, cwd=self.root, stdout=log, stderr=subprocess.STDOUT, timeout=900).returncode
            if result_code:
                raise TaskError(f"Validation command failed ({result_code}): {shlex.join(command)}; see validation_{index}.log")
        return {"kind": "agent", "at": now(), "result_sha256": digest(directory / "result.json"),
                "checks": check_ids, "validation_commands": commands}

    def finish(self, state):
        verification = self.validate(state)
        self.record_completion(state, verification)

    def record_completion(self, state, verification):
        active = state.pop("current")
        atomic_json(within(self.root, active["directory"]) / "verification.json", verification)
        state["done"][active["id"]] = {**active, "completed_at": now(), "verification": verification}
        self.save(state)
        print(f"Completed {active['id']}; acceptance checks passed.")

    def reconcile_agent(self, attempt_id, reason):
        """Explicitly accept recovered artifacts, without inventing a child-process exit.

        The CLI holds the runner lock, so the original synchronous runner cannot
        still be executing its child. All artifact/scientific/command gates run.
        This completes only this attempt; it never starts a successor.
        """
        state = self.state()
        active = state.get("current")
        if not active or active["attempt_id"] != attempt_id:
            raise TaskError("Reconciliation requires the exact current attempt ID.")
        if self.task(active["id"])["kind"] != "agent" or "returncode" in active:
            raise TaskError("Only an agent with an unrecorded exit can be reconciled; recorded failures require retry.")
        if not reason.strip():
            raise TaskError("Reconciliation needs an explicit reason and authorization context.")
        prior = dict(active)
        verification = self.validate(state, reconcile_unreturned=True)
        receipt = {"schema_version": 1, "kind": "recovered_agent_artifacts", "at": now(),
                   "reason": reason, "original_attempt": prior,
                   "original_process_exit": "unknown; not inferred from artifact acceptance",
                   "verification": verification, "successor_started": False}
        path = within(self.root, active["directory"]) / "reconciliation.json"
        atomic_json(path, receipt)
        verification.update(kind="reconciled_agent", reconciliation_path=str(path.relative_to(self.root)),
                            reconciliation_sha256=digest(path), original_process_exit="unknown")
        active["phase"] = "reconciled"
        self.record_completion(state, verification)

    def advance(self, options):
        state = self.state()
        if options.dry_run and state.get("current"):
            print(f"Would validate {state['current']['id']}; only after success mark it done and start the next ready task.")
            return 0
        if state.get("current"):
            self.finish(state)
        ready = self.ready(self.state())
        if not ready:
            print("All tasks complete." if len(self.state()["done"]) == len(self.tasks) else "No task ready; inspect dependencies.")
            return 0
        return self.start(ready[0]["id"], options)

    def retry(self, options):
        state = self.state()
        active = state.get("current")
        if not active:
            raise TaskError("No active task to retry")
        task = self.task(active["id"])
        if options.dry_run:
            print(f"Would archive attempt and retry {task['id']}; a remote attempt must first be proven finished or not started.")
            return 0
        if task["kind"] == "job":
            if (self.root / active["launch_record"]).exists():
                self.probe_job(task, active, require_success=False)
            elif not options.confirmed_not_started:
                raise TaskError("Unconfirmed launch: inspect the host, then adopt its record or use retry --confirmed-not-started.", UNCONFIRMED)
        state["history"].append({**state.pop("current"), "archived_at": now(), "reason": "explicit retry"})
        self.save(state)
        return self.start(task["id"], options)

    def invalidate(self, task_id, reason):
        state = self.state()
        self.task(task_id)
        if state.get("current") and self.task(state["current"]["id"])["kind"] == "job":
            self.probe_job(self.task(state["current"]["id"]), state["current"], require_success=False)
        affected = {task_id}
        for task in self.plan["tasks"]:
            if any(d in affected for d in task["depends_on"]):
                affected.add(task["id"])
        current = state.get("current")
        if current and current["id"] not in affected:
            raise TaskError("Another independent task is active; finish it first.")
        if current:
            state["history"].append({**state.pop("current"), "invalidated_at": now(), "reason": reason})
        for key in sorted(affected):
            if key in state["done"]:
                state["history"].append({**state["done"].pop(key), "invalidated_at": now(), "reason": reason})
        self.save(state)
        print("Invalidated completion only; artifacts and remote jobs preserved: " + ", ".join(sorted(affected)))

    def adopt(self, record_path):
        state = self.state()
        active = state.get("current")
        if not active or self.task(active["id"])["kind"] != "job":
            raise TaskError("Adoption requires an active job task.")
        relative = str(Path(record_path).resolve().relative_to(self.root)) if Path(record_path).is_absolute() else record_path
        record = json.loads(within(self.root, relative).read_text())
        if record.get("label") != active["label"]:
            raise TaskError(f"Only this attempt's label may be adopted: {active['label']}")
        active.update({"launch_record": relative, "phase": "awaiting_validation", "adopted_at": now()})
        self.save(state)
        print("Record adopted; use validate/advance to inspect the remote monitor. Nothing launched.")

    def doctor(self, remote=False):
        self.lint()
        print("Claude CLI:", find_claude())
        for tool in ("python3", "bash", "ssh", "git"):
            if not shutil.which(tool):
                raise TaskError(f"Required tool unavailable: {tool}; install it before executing tasks.", 3)
        for bundle in ("handoff", "handoff_20261009"):
            command = [sys.executable, "post/restore_handoff.py", "--bundle", bundle]
            result = subprocess.run(command, cwd=self.root, capture_output=True, text=True, timeout=60)
            if result.returncode:
                raise TaskError(result.stderr or result.stdout)
            report = json.loads(result.stdout)
            print(f"{bundle}: {report['verified_files']} files verified")
        print("Local prerequisites pass. No LLM request, solver or host installation was started.")
        if remote:
            return subprocess.run([sys.executable, "migration/solver_hosts.py", "probe"], cwd=self.root).returncode
        return 0


def parser():
    result = argparse.ArgumentParser(description=__doc__)
    sub = result.add_subparsers(dest="command", required=True)
    for name in ("list", "status", "next", "lint", "validate", "complete"):
        sub.add_parser(name)
    sub.add_parser("show").add_argument("task_id")
    doctor = sub.add_parser("doctor")
    doctor.add_argument("--remote", action="store_true")
    for name in ("run", "advance", "retry"):
        cmd = sub.add_parser(name)
        if name == "run":
            cmd.add_argument("task_id")
        cmd.add_argument("--headless", action="store_true")
        cmd.add_argument("--dry-run", action="store_true")
        cmd.add_argument("--model")
        cmd.add_argument("--effort", choices=("low", "medium", "high", "xhigh", "max"))
        if name == "retry":
            cmd.add_argument("--confirmed-not-started", action="store_true")
    inv = sub.add_parser("invalidate")
    inv.add_argument("task_id")
    inv.add_argument("--reason", required=True)
    sub.add_parser("adopt").add_argument("record_path")
    rec = sub.add_parser("reconcile-agent", help="validate recovered artifacts and complete an unreturned agent only")
    rec.add_argument("--attempt-id", required=True)
    rec.add_argument("--reason", required=True)
    return result


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        runner = Runner()
        readonly = args.command in ("list", "status", "next", "lint", "show", "doctor") or getattr(args, "dry_run", False)
        with contextlib.nullcontext() if readonly else runner.lock():
            if args.command in ("list", "status", "next"):
                runner.listing(args.command == "next")
            elif args.command == "lint":
                runner.lint()
            elif args.command == "show":
                runner.show(args.task_id)
            elif args.command == "doctor":
                return runner.doctor(args.remote)
            elif args.command == "run":
                return runner.start(args.task_id, args)
            elif args.command == "advance":
                return runner.advance(args)
            elif args.command == "retry":
                return runner.retry(args)
            elif args.command == "validate":
                print(json.dumps(runner.validate(runner.state()), indent=2))
            elif args.command == "complete":
                runner.finish(runner.state())
            elif args.command == "invalidate":
                runner.invalidate(args.task_id, args.reason)
            elif args.command == "adopt":
                runner.adopt(args.record_path)
            elif args.command == "reconcile-agent":
                runner.reconcile_agent(args.attempt_id, args.reason)
        return 0
    except TaskError as exc:
        print(str(exc), file=sys.stderr)
        return exc.code
    except (OSError, ValueError, KeyError, subprocess.TimeoutExpired) as exc:
        print(f"Task runner stopped without advancing: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
