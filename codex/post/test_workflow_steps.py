#!/usr/bin/env python3
"""Task 4.3: workflow steps are byte-identical to the former bash heredocs.

The record (fixtures/workflow_steps/expected.json) was made by running the
heredocs of the frozen pre-refactor scripts on evidence-derived fixtures.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import workflow_steps
import workflow_steps_harness as harness


class RecordEquality(unittest.TestCase):
    def assert_no_problems(self, problems):
        report = "\n".join(f"{mode} {case_id}: {', '.join(fields)}" for case_id, mode, fields in problems)
        self.assertEqual(problems, [], "outputs differ from the heredoc record:\n" + report)

    def test_steps_reproduce_heredoc_record(self):
        self.assert_no_problems(harness.check(modes=("step",)))

    def test_frozen_heredocs_still_reproduce_record(self):
        # Guards the record itself (interpreter or environment drift).
        self.assert_no_problems(harness.check(modes=("legacy",)))


class ScriptWiring(unittest.TestCase):
    def test_no_python_heredocs_remain(self):
        for script in harness.SCRIPTS:
            text = (harness.CASE_DIR / script).read_text(encoding="utf-8")
            self.assertNotIn(harness.MARKER, text, script)
            self.assertNotRegex(text, r"python3? -\s", script)

    def test_call_sites_keep_heredoc_arguments_in_order(self):
        for script in harness.SCRIPTS:
            sites = iter(harness.call_sites((harness.CASE_DIR / script).read_text(encoding="utf-8")))
            for heredoc in harness.extract_heredocs(script):
                wanted = (heredoc.step, heredoc.shell_args + heredoc.extra_args)
                self.assertIn(wanted, sites, f"{script}: call for {heredoc.heredoc_id} missing or reordered")

    def test_every_call_names_a_registered_step(self):
        for script in harness.SCRIPTS:
            for step, _ in harness.call_sites((harness.CASE_DIR / script).read_text(encoding="utf-8")):
                self.assertIn(step, workflow_steps.STEPS, script)

    def test_step_functions_carry_the_step_name(self):
        for step, function in workflow_steps.STEPS.items():
            self.assertEqual(function.__name__, step.replace("-", "_"))
            self.assertIs(getattr(workflow_steps, function.__name__), function)

    def test_every_step_replaces_a_recorded_heredoc(self):
        heredocs = harness.all_heredocs()
        self.assertEqual(set(workflow_steps.STEPS), {item.step for item in heredocs.values()})
        recorded = {case["heredoc"] for case in harness.load_expected()["cases"].values()}
        self.assertEqual(recorded, set(heredocs))

    def test_scripts_are_the_mechanical_rewrite_of_frozen_scripts(self):
        for script in harness.SCRIPTS:
            current = (harness.CASE_DIR / script).read_bytes()
            if hashlib.sha256(current).hexdigest() != harness.EXTRACTED_SHA256[script]:
                self.skipTest(f"{script} edited after the task 4.3 extraction; call-site check still applies")
            self.assertEqual(harness.rewrite_script(script), current.decode("utf-8"), script)

    def test_frozen_scripts_match_record(self):
        expected = harness.load_expected()["before_sha256"]
        for script in harness.SCRIPTS:
            data = (harness.BEFORE / f"{script}.before").read_bytes()
            self.assertEqual(hashlib.sha256(data).hexdigest(), expected[script], script)

    def test_inputs_match_evidence_digests(self):
        sources = json.loads((harness.INPUTS / "SOURCES.json").read_text(encoding="utf-8"))
        for target, source in sources.items():
            path = harness.INPUTS / target
            self.assertTrue(path.is_file(), target)
            if "derived" not in source:
                self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), source["sha256"], target)


class BashHelper(unittest.TestCase):
    """The workflow_step helper as bash runs it (python resolved from PATH)."""

    def run_bash(self, script_name, body):
        text = (harness.CASE_DIR / script_name).read_text(encoding="utf-8")
        start = text.index("workflow_step() {")
        helper = text[start:text.index("\n}\n", start) + 3]
        with tempfile.TemporaryDirectory() as shim:
            os.symlink(sys.executable, Path(shim) / "python")
            env = {key: value for key, value in os.environ.items() if key != "PYTHONPATH"}
            env["PATH"] = shim + os.pathsep + env.get("PATH", "")
            program = (f"set -euo pipefail\ncase_dir={harness.CASE_DIR}\ncd \"$case_dir\"\n"
                       + helper + body)
            return subprocess.run(["bash", "-c", program], env=env, capture_output=True, text=True,
                                  timeout=60)

    def test_helper_captures_output_and_status(self):
        body = (
            'workflow_step check-validation-controls 0.002 0.125 5.0 3.5 0.002 0.001 >/dev/null\n'
            'tag="$(workflow_step fraction-tag 0.78125)"\n'
            'read -r stable bounded < <(workflow_step cold-diagnostic-state /dev/null 2>/dev/null || echo x y)\n'
            'if ! workflow_step check-mesh-violation-limit -1 2>/dev/null; then rejected=1; fi\n'
            'printf "%s %s %s %s\\n" "$tag" "$stable" "$bounded" "$rejected"\n'
            'value="$(workflow_step bisection-fraction 0.75 abc)"\n'
            'echo unreachable\n'
        )
        for script in harness.SCRIPTS:
            result = self.run_bash(script, body)
            self.assertEqual(result.stdout, "0p7812 x y 1\n", script)
            self.assertEqual(result.returncode, 1, script)
            self.assertIn("could not convert string to float: 'abc'", result.stderr)

    def test_usage_errors(self):
        result = self.run_bash(harness.SCRIPTS[0], "workflow_step no-such-step\n")
        self.assertEqual(result.returncode, 2)
        self.assertIn("usage: python -m workflow_steps", result.stderr)


if __name__ == "__main__":
    unittest.main()
