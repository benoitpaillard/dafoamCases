#!/usr/bin/env python3
"""Offline task-runner regression tests. No real LLM, SSH, Docker or CFD calls."""
import contextlib
import copy
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("adaptive_task_runner", ROOT / "tasks/adaptive_topology/runner.py")
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)


class RunnerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.package = self.root / runner.PACKAGE
        self.package.mkdir(parents=True)
        (self.package / "common.md").write_text("Common instructions\n")
        (self.package / "policy.json").write_text("{}\n")
        (self.package / "prompt.md").write_text("Implement and verify the task.\n")
        task = {"id": "T00", "phase": "test", "title": "fixture agent", "kind": "agent",
                "model": "opus", "effort": "high", "depends_on": [],
                "prompt_file": str(runner.PACKAGE / "prompt.md"), "project_checks": False,
                "expected_files": ["artifact.txt"],
                "acceptance": [{"id": "science", "description": "Independent result passes"}]}
        second = {"id": "T01", "title": "fixture job", "kind": "job", "model": None, "effort": None,
                  "depends_on": ["T00"], "command": ["launcher", "{label}", "{record}"],
                  "accept_exit_codes": [0, 4], "acceptance": [{"id": "finished", "description": "Execution complete"}]}
        self.plan = {"id": "test_plan", "schema_version": 1, "state_directory": "logs/tasks/adaptive_topology",
                     "tasks": [task, second]}
        self.write_plan()
        registry = self.root / "migration/hosts.json"
        registry.parent.mkdir()
        registry.write_text(json.dumps({"hosts": {"h": {"ssh_target": "registered-alias", "ssh_options": ["-p", "2202"]}}}))

    def write_plan(self):
        (self.package / "plan.json").write_text(json.dumps(self.plan))
        self.r = runner.Runner(self.root)

    def options(self, *argv):
        return runner.parser().parse_args(["advance", *argv])

    def setup_agent_result(self, status="pass"):
        active = self.r.make_active(self.r.tasks["T00"])
        active["returncode"] = 0
        active["phase"] = "awaiting_validation"
        directory = self.root / active["directory"]
        directory.mkdir(parents=True)
        (self.root / "artifact.txt").write_text("verified data\n")
        (directory / "completion.md").write_text("Checks and evidence reviewed.\n")
        result = {"schema_version": 1, "task_id": "T00", "attempt_id": active["attempt_id"],
                  "task_signature": active["task_signature"], "status": status, "summary": "Analysis result",
                  "checks": [{"id": "science", "passed": True, "detail": "Recomputed independently"}],
                  "evidence": [{"path": "artifact.txt", "sha256": runner.digest(self.root / "artifact.txt")}]}
        runner.atomic_json(directory / "result.json", result)
        state = self.r.state()
        state["current"] = active
        self.r.save(state)
        return state, result, directory

    def setup_job(self):
        task = self.r.tasks["T01"]
        active = self.r.make_active(task)
        state = self.r.state()
        state["done"]["T00"] = {"completed_at": "fixture"}
        state["current"] = active
        self.r.save(state)
        record = {"label": active["label"], "remote_host": "h", "remote_directory": "/runs/case with spaces",
                  "container_id": "specific-container"}
        runner.atomic_json(self.root / active["launch_record"], record)
        watch = {"status": "finished", "exit_code": 0, "oom_killed": False,
                 "container_id": "specific-container", "case_dir": record["remote_directory"]}
        return task, active, state, watch

    def probe_response(self, watch):
        return subprocess.CompletedProcess([], 0, json.dumps(watch), "")

    def test_production_plan_is_complete_and_sequential(self):
        real = runner.Runner(ROOT)
        with contextlib.redirect_stdout(io.StringIO()):
            real.lint()
        self.assertEqual(len(real.tasks), 36)
        self.assertEqual(sum(t["kind"] == "job" for t in real.tasks.values()), 9)
        for i, task in enumerate(real.plan["tasks"]):
            self.assertEqual(task["depends_on"], [] if i == 0 else [f"T{i-1:02d}"])

    def test_lint_rejects_cycle_or_forward_dependency(self):
        self.plan["tasks"][0]["depends_on"] = ["T01"]
        self.write_plan()
        with self.assertRaises(runner.TaskError):
            self.r.lint()

    def test_missing_future_file_needs_a_producer(self):
        self.plan["tasks"][1]["requires_files"] = ["unassigned.py"]
        self.write_plan()
        with self.assertRaises(runner.TaskError):
            self.r.lint()

    def test_dry_run_never_writes_or_calls_cli(self):
        with patch.object(runner, "find_claude", side_effect=AssertionError("No CLI in dry run")), contextlib.redirect_stdout(io.StringIO()):
            self.r.start("T00", self.options("--dry-run", "--headless"))
        self.assertFalse(self.r.log_root.exists())

    def test_dry_advance_does_not_validate_or_mutate(self):
        self.setup_agent_result()
        before = self.r.state_path.read_bytes()
        with patch.object(self.r, "validate", side_effect=AssertionError("No validation in dry run")), contextlib.redirect_stdout(io.StringIO()):
            self.r.advance(self.options("--dry-run"))
        self.assertEqual(self.r.state_path.read_bytes(), before)

    def test_dependencies_cannot_be_bypassed(self):
        with self.assertRaises(runner.TaskError):
            self.r.start("T01", self.options("--dry-run"))

    def test_no_go_blocks_advance_and_next_job(self):
        self.setup_agent_result("blocked")
        with patch.object(self.r, "start") as start:
            with self.assertRaises(runner.TaskError):
                self.r.advance(self.options())
        start.assert_not_called()
        self.assertEqual(self.r.state()["done"], {})

    def test_incomplete_checks_block(self):
        state, result, directory = self.setup_agent_result()
        result["checks"][0]["passed"] = None
        runner.atomic_json(directory / "result.json", result)
        with self.assertRaises(runner.TaskError):
            self.r.validate(state)

    def test_duplicate_checks_do_not_hide_missing_evidence(self):
        state, result, directory = self.setup_agent_result()
        result["checks"].append(copy.deepcopy(result["checks"][0]))
        runner.atomic_json(directory / "result.json", result)
        with self.assertRaises(runner.TaskError):
            self.r.validate(state)

    def test_changed_evidence_blocks(self):
        state, _, _ = self.setup_agent_result()
        (self.root / "artifact.txt").write_text("changed")
        with self.assertRaises(runner.TaskError):
            self.r.validate(state)

    def test_scientific_no_go_overrides_passing_completion(self):
        self.plan["tasks"][0]["scientific_gate"] = "artifact.txt"
        self.write_plan()
        state, result, directory = self.setup_agent_result()
        (self.root / "artifact.txt").write_text(json.dumps({"go": False, "reason": "uncertain mesh gain"}))
        result["evidence"][0]["sha256"] = runner.digest(self.root / "artifact.txt")
        runner.atomic_json(directory / "result.json", result)
        with self.assertRaisesRegex(runner.TaskError, "Scientific go/no-go"):
            self.r.validate(state)

    def test_changed_prompt_requires_new_attempt(self):
        state, _, _ = self.setup_agent_result()
        (self.package / "prompt.md").write_text("New contract")
        with self.assertRaises(runner.TaskError):
            self.r.validate(state)

    def test_old_attempt_result_cannot_be_reused(self):
        state, result, directory = self.setup_agent_result()
        result["attempt_id"] = "old-attempt"
        runner.atomic_json(directory / "result.json", result)
        with self.assertRaises(runner.TaskError):
            self.r.validate(state)

    def test_shell_checks_are_enforced(self):
        self.plan["tasks"][0]["validation_commands"] = [[sys.executable, "-c", "raise SystemExit(8)"]]
        self.write_plan()
        state, _, _ = self.setup_agent_result()
        with self.assertRaisesRegex(runner.TaskError, "Validation command failed"):
            self.r.validate(state)

    def test_successful_advance_starts_only_one_next_task(self):
        self.setup_agent_result()
        with patch.object(self.r, "start", return_value=0) as start, contextlib.redirect_stdout(io.StringIO()):
            self.r.advance(self.options())
        self.assertEqual(start.call_count, 1)
        self.assertEqual(start.call_args.args[0], "T01")
        self.assertIn("T00", self.r.state()["done"])

    def unreturned_agent(self):
        state, result, directory = self.setup_agent_result()
        state["current"].pop("returncode")
        state["current"]["phase"] = "executing"
        self.r.save(state)
        return state, result, directory

    def test_reconciliation_preserves_unknown_exit_and_starts_no_successor(self):
        state, _, directory = self.unreturned_agent()
        with patch.object(self.r, "start") as start, contextlib.redirect_stdout(io.StringIO()):
            self.r.reconcile_agent(state["current"]["attempt_id"], "User requested completion of recovered work")
        start.assert_not_called()
        final = self.r.state()
        self.assertNotIn("current", final)
        done = final["done"]["T00"]
        self.assertNotIn("returncode", done)
        self.assertEqual(done["verification"]["kind"], "reconciled_agent")
        receipt = json.loads((directory / "reconciliation.json").read_text())
        self.assertEqual(receipt["original_attempt"], state["current"])
        self.assertFalse(receipt["successor_started"])
        self.assertEqual(done["verification"]["reconciliation_sha256"], runner.digest(directory / "reconciliation.json"))

    def test_reconciliation_does_not_bypass_evidence_or_command_gates(self):
        for bad_gate in ("hash", "command", "checks"):
            with self.subTest(gate=bad_gate):
                state, result, directory = self.unreturned_agent()
                if bad_gate == "hash":
                    (self.root / "artifact.txt").write_text("tampered")
                elif bad_gate == "command":
                    self.plan["tasks"][0]["validation_commands"] = [[sys.executable, "-c", "raise SystemExit(8)"]]
                    self.write_plan()
                    state["current"]["task_signature"] = self.r.signature(self.r.task("T00"))
                    result["task_signature"] = state["current"]["task_signature"]
                    runner.atomic_json(directory / "result.json", result)
                    self.r.save(state)
                else:
                    result["checks"][0]["passed"] = False
                    runner.atomic_json(directory / "result.json", result)
                before = self.r.state_path.read_bytes()
                with self.assertRaises(runner.TaskError):
                    self.r.reconcile_agent(state["current"]["attempt_id"], "Authorized recovery")
                self.assertEqual(self.r.state_path.read_bytes(), before)
                self.assertFalse((directory / "reconciliation.json").exists())

    def test_reconciliation_refuses_recorded_failure_wrong_attempt_or_empty_reason(self):
        state, _, _ = self.unreturned_agent()
        attempt = state["current"]["attempt_id"]
        for target, reason in (("unrelated", "Recovery"), (attempt, " ")):
            with self.assertRaises(runner.TaskError):
                self.r.reconcile_agent(target, reason)
        state["current"]["returncode"] = 1
        self.r.save(state)
        with self.assertRaisesRegex(runner.TaskError, "recorded failures"):
            self.r.reconcile_agent(attempt, "Recovery")

    def test_reconciliation_refuses_job_tasks(self):
        _, active, _, _ = self.setup_job()
        with self.assertRaisesRegex(runner.TaskError, "Only an agent"):
            self.r.reconcile_agent(active["attempt_id"], "Recovery")

    def test_running_remote_job_stops_with_75(self):
        _, _, state, watch = self.setup_job()
        watch["status"] = "monitoring"
        with patch.object(runner.subprocess, "run", return_value=self.probe_response(watch)), patch.object(self.r, "start") as start:
            with self.assertRaises(runner.TaskError) as error:
                self.r.advance(self.options())
        self.assertEqual(error.exception.code, 75)
        start.assert_not_called()
        self.assertEqual(self.r.state()["done"], state["done"])

    def test_remote_diagnostic_rejection_is_execution_only(self):
        _, _, state, watch = self.setup_job()
        watch["exit_code"] = 4
        with patch.object(runner.subprocess, "run", return_value=self.probe_response(watch)) as call:
            result = self.r.validate(state)
        self.assertEqual(result["kind"], "job")
        self.assertIn("scientific acceptance", result["meaning"])
        self.assertIn("registered-alias", call.call_args.args[0])
        self.assertIn("2202", call.call_args.args[0])

    def test_oom_or_resource_stop_never_complete(self):
        _, _, state, watch = self.setup_job()
        for values in ({"oom_killed": True}, {"status": "resource_stopped", "exit_code": 137}):
            with self.subTest(values=values):
                sample = {**watch, **values}
                with patch.object(runner.subprocess, "run", return_value=self.probe_response(sample)):
                    with self.assertRaises(runner.TaskError):
                        self.r.validate(state)

    def test_monitor_identity_must_match(self):
        _, _, state, watch = self.setup_job()
        watch["container_id"] = "some-other-job"
        with patch.object(runner.subprocess, "run", return_value=self.probe_response(watch)):
            with self.assertRaises(runner.TaskError):
                self.r.validate(state)

    def test_missing_record_never_automatically_relaunches(self):
        _, active, _, _ = self.setup_job()
        (self.root / active["launch_record"]).unlink()
        with patch.object(self.r, "start") as start:
            with self.assertRaises(runner.TaskError) as error:
                self.r.advance(self.options())
        self.assertEqual(error.exception.code, 76)
        start.assert_not_called()

    def test_retry_cannot_trust_stale_finished_monitor(self):
        _, active, _, watch = self.setup_job()
        runner.atomic_json(self.root / active["directory"] / "monitor_last_read.json", watch)
        opts = runner.parser().parse_args(["retry"])
        with patch.object(runner.subprocess, "run", return_value=subprocess.CompletedProcess([], 255, "", "offline")), patch.object(self.r, "start") as start:
            with self.assertRaises(runner.TaskError):
                self.r.retry(opts)
        start.assert_not_called()

    def test_terminal_failure_can_invalidate_preparation(self):
        _, _, _, watch = self.setup_job()
        watch["exit_code"] = 137
        watch["oom_killed"] = True
        with patch.object(runner.subprocess, "run", return_value=self.probe_response(watch)), contextlib.redirect_stdout(io.StringIO()):
            self.r.invalidate("T00", "repair study after verified terminal failure")
        state = self.r.state()
        self.assertFalse(state["done"])
        self.assertNotIn("current", state)
        self.assertEqual(len(state["history"]), 2)

    def test_cli_arguments_keep_model_effort_and_prompt_separate(self):
        task = self.r.tasks["T00"]
        options = self.options("--headless", "--dry-run", "--model", "pinned-model", "--effort", "xhigh")
        command = self.r.build_command(task, self.r.make_active(task), options, "literal $(must-not-execute)")
        self.assertEqual(command[command.index("--model") + 1], "pinned-model")
        self.assertEqual(command[command.index("--effort") + 1], "xhigh")
        self.assertEqual(command[-2:], ["--", "literal $(must-not-execute)"])
        self.assertNotIn("bypassPermissions", command)

    def test_unavailable_cli_fails_before_state_creation(self):
        with patch.object(runner, "find_claude", side_effect=runner.TaskError("missing CLI", 3)):
            with self.assertRaises(runner.TaskError):
                self.r.start("T00", self.options())
        self.assertFalse(self.r.log_root.exists())

    def test_workspace_path_escape_rejected(self):
        for path in ("../secret", "/tmp/outside"):
            with self.subTest(path=path), self.assertRaises(runner.TaskError):
                runner.within(self.root, path)

    def test_runner_lock_excludes_second_process(self):
        with self.r.lock():
            with self.assertRaises(runner.TaskError) as error:
                with runner.Runner(self.root).lock():
                    pass
        self.assertEqual(error.exception.code, 75)

    def test_job_launch_returns_without_marking_completion_or_polling(self):
        task = self.plan["tasks"][1]
        task["command"] = [sys.executable, "-c",
            "import json,sys,pathlib; p=pathlib.Path(sys.argv[2]); p.parent.mkdir(parents=True,exist_ok=True); p.write_text(json.dumps({'label':sys.argv[1]}))",
            "{label}", "{record}"]
        self.write_plan()
        state = self.r.state()
        state["done"]["T00"] = {}
        self.r.save(state)
        with patch.object(self.r, "probe_job", side_effect=AssertionError("Do not wait after launching")), contextlib.redirect_stdout(io.StringIO()):
            self.r.start("T01", self.options())
        after = self.r.state()
        self.assertNotIn("T01", after["done"])
        self.assertEqual(after["current"]["phase"], "awaiting_validation")

    def test_fake_agent_full_execution_and_completion(self):
        fake = self.root / "fake_claude"
        fake.write_text("#!/usr/bin/env python3\n" +
            "import pathlib,json,hashlib\n"
            "r=pathlib.Path.cwd(); s=json.loads((r/'logs/tasks/adaptive_topology/state.json').read_text()); d=r/s['current']['directory']\n"
            "p=d/'result.json'; data=json.loads(p.read_text()); (r/'artifact.txt').write_text('ok')\n"
            "data.update(status='pass',summary='fake offline result',evidence=[{'path':'artifact.txt','sha256':hashlib.sha256(b'ok').hexdigest()}])\n"
            "data['checks'][0].update(passed=True,detail='offline mock'); p.write_text(json.dumps(data)); (d/'completion.md').write_text('mock complete')\n")
        fake.chmod(0o755)
        with patch.object(runner, "find_claude", return_value=str(fake)), contextlib.redirect_stdout(io.StringIO()):
            self.r.start("T00", self.options("--headless"))
            self.r.finish(self.r.state())
        self.assertIn("T00", self.r.state()["done"])
        self.assertNotIn("current", self.r.state())


if __name__ == "__main__":
    unittest.main()
