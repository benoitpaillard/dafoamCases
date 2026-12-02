"""Parse run-registry fixtures: container state, validated CL, evidence, retention plan."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "migration"))
import run_registry as rr  # noqa: E402

NAME = "multi-element-snappy-control-20261005T170812Z"
GIB = 1024 ** 3


def record(name=NAME, exit_code=0, running=False, oom=False, large=True, validated=True):
    return {
        "name": name,
        "source_snapshot": {"created_at": "2026-10-05T17:18:40+00:00", "source_commit": "c3efe2b66a54",
                            "includes_uncommitted_changes": True, "experiment": "fresh snappy-only baseline control"},
        "watchdog": {"status": "finished", "exit_code": exit_code, "oom_killed": oom},
        "inspect": {"State": {"Status": "exited", "Running": running, "ExitCode": exit_code, "OOMKilled": oom}},
        "inspect_file": "final_docker_inspect_before_reuse.json",
        "validation": {"validated": validated, "validated_cl": 3.394693148763606, "validation_tier": "full"},
        "size_bytes": 5 * GIB,
        "large_dirs": ([{"path": "stages/x/processor0", "bytes": 3 * GIB},
                        {"path": "stages/x/cold_start_seed", "bytes": GIB}] if large else []),
    }


class RunRegistryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.analysis = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)

    def test_name_parsing(self):
        self.assertEqual(rr.created_from_name(NAME), "2026-10-05T17:08:12+00:00")
        self.assertEqual(rr.slug_from_name(NAME), "snappy-control")
        self.assertIsNone(rr.created_from_name("not-a-snapshot"))

    def test_container_states(self):
        self.assertEqual(rr.container_state(record()), ("finished", 0, False))
        self.assertEqual(rr.container_state(record(running=True))[0], "running")
        self.assertEqual(rr.container_state(record(exit_code=4))[0:2], ("rejected", 4))
        self.assertEqual(rr.container_state(record(exit_code=1))[0:2], ("failed", 1))
        self.assertEqual(rr.container_state(record(oom=True, exit_code=137))[0], "oom")
        wd_only = {"name": NAME, "watchdog": {"status": "finished", "exit_code": 0}}
        self.assertEqual(rr.container_state(wd_only)[0], "finished")
        self.assertEqual(rr.container_state({"name": NAME})[0], "no_container")
        self.assertEqual(rr.container_state({"name": NAME, "container_id": "abc"})[0], "removed")
        stale = {"name": NAME, "container_id": "abc", "watchdog": {"status": "monitoring"}}
        self.assertEqual(rr.container_state(stale)[0], "removed")

    def evidence_dir(self, name, snapshot=NAME):
        directory = self.analysis / name
        directory.mkdir()
        (directory / "analysis.json").write_text(json.dumps({"remote_directory": f"/r/{snapshot}"}))
        return directory

    def test_summary_and_evidence(self):
        self.evidence_dir("snappy_control_20261005")
        self.evidence_dir("snappy_clstop_pilot_20261007", "multi-element-snappy-clstop-pilot-20261007T175825Z")
        # A slug-prefix lookalike that names a different (aborted) snapshot is not credited.
        self.evidence_dir("snappy_control_aborted", "multi-element-snappy-control-20261005T000000Z")
        s = rr.summarize(record(), self.analysis)
        self.assertEqual(s["local_evidence"], ["snappy_control_20261005"])
        self.assertEqual(s["commit"], "c3efe2b")
        self.assertAlmostEqual(s["validated_cl"], 3.3946931488, places=9)
        self.assertEqual(s["large_bytes"], 4 * GIB)
        text = rr.table(rr.build_index({"runs_root": "/r", "snapshots": [record()]}, self.analysis))
        self.assertIn("3.394693", text)
        self.assertIn("snappy_control_20261005", text)

    def test_retention_plan_only_proposes_finished_with_evidence(self):
        plan = {p["name"]: p for p in rr.retention_plan({"snapshots": [record()]}, self.analysis)}
        self.assertEqual(plan[NAME]["verdict"], "keep")  # no local evidence yet
        self.evidence_dir("snappy_control_20261005")
        p = rr.retention_plan({"snapshots": [record()]}, self.analysis)[0]
        self.assertEqual((p["verdict"], p["reclaimable_bytes"]), ("candidate", 4 * GIB))
        self.assertIn("case_state", p["keep"])
        running = rr.retention_plan({"snapshots": [record(running=True)]}, self.analysis)[0]
        self.assertEqual((running["verdict"], running["reclaimable_bytes"]), ("keep", 0))
        rejected = rr.retention_plan({"snapshots": [record(exit_code=4, validated=False)]}, self.analysis)[0]
        self.assertEqual(rejected["verdict"], "candidate")
        failed = rr.retention_plan({"snapshots": [record(exit_code=1)]}, self.analysis)[0]
        self.assertEqual(failed["verdict"], "keep")
        protected = rr.retention_plan({"snapshots": [record()]}, self.analysis, protected={NAME})[0]
        self.assertEqual((protected["verdict"], protected["reclaimable_bytes"]), ("protected", 0))
        none = rr.retention_plan({"snapshots": [record(large=False)]}, self.analysis)[0]
        self.assertEqual(none["verdict"], "nothing")
        self.assertIn("nothing is deleted", rr.plan_text([p]))

    def test_protected_snapshots_come_from_registry_seed_paths(self):
        registry = {"defaults": {"runs_root": "/runs"},
                    "hosts": {"a": {"seed_paths": {"s": f"/runs/{NAME}/stages/x/case_state"}},
                              "b": {"runs_root": "/other", "seed_paths": {"s": "/other/multi-element-x-20260101T000000Z/case_state"}},
                              "c": {}}}
        self.assertEqual(rr.protected_snapshots(registry), {NAME, "multi-element-x-20260101T000000Z"})

    def test_collector_runs_on_a_fixture_tree(self):
        root = Path(self.tmp.name) / "runs"
        snap = root / NAME
        (snap / "logs").mkdir(parents=True)
        (snap / "logs/source_snapshot.json").write_text(json.dumps({"source_commit": "abc1234", "experiment": "fx"}))
        (snap / "logs/resource_watchdog.json").write_text(json.dumps({"status": "finished", "exit_code": 0}))
        (snap / "logs/final_docker_inspect.json").write_text(json.dumps([{"State": {"Running": False, "ExitCode": 0}}]))
        rv = snap / "stages/s/02_joint/remesh_validation"
        (rv / "candidates/c/processor0").mkdir(parents=True)
        (rv / "candidates/c/processor0/f").write_text("x" * 100)
        (rv / "validation.json").write_text(json.dumps({"validated": True, "validated_cl": 3.39}))
        out = subprocess.run([sys.executable, "-", str(root), json.dumps(rr.LARGE_PATTERNS)],
                             input=rr.REMOTE_COLLECTOR, capture_output=True, text=True, check=True).stdout
        rec = json.loads(out)["snapshots"][0]
        self.assertEqual(rr.container_state(rec)[0], "finished")
        self.assertEqual(rec["validation"]["validated_cl"], 3.39)
        self.assertEqual([d["path"].split("/")[-1] for d in rec["large_dirs"]], ["processor0"])


if __name__ == "__main__":
    unittest.main()
