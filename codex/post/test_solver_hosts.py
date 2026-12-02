#!/usr/bin/env python3
"""Host selection logic on fixture probes; no SSH, no Docker."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "migration"))
import solver_hosts  # noqa: E402

IMAGE_ID = "sha256:" + "ab" * 32


def registry(root):
    (root / "env.json").write_text(json.dumps({"image": {"Id": IMAGE_ID}}))
    reg = {
        "reference_host": "ref", "image": "img:tag", "image_id_record": "env.json", "container_prefix": "dafoam-two-element",
        "defaults": {"runs_root": "/runs", "min_free_disk_gib": 32, "min_free_inodes": 200000,
                     "memory_cap_max_gib": 48, "memory_cap_fraction_of_available": 0.75, "memory_cap_min_gib": 16},
        "seeds": {"s1": {"record": "r.json", "portable_subdir": "seeds/s1/case_state"}},
        "hosts": {"ref": {"ssh_target": "ref", "ssh_options": [], "physical_cores": 32,
                          "seed_paths": {"s1": "/orig/case_state"}},
                  "big": {"ssh_target": "big", "ssh_options": ["-o", "HostName=100.1.1.1"], "physical_cores": 64},
                  "small": {"ssh_target": "small", "ssh_options": [], "physical_cores": 12}},
    }
    solver_hosts.ROOT = root
    return reg


def probe(host, **over):
    base = {"host": host, "reachable": True, "hostname": host, "logical_cpus": 64, "physical_cores": 32,
            "mem_available_gib": 120.0, "load1": 0.5, "disk_free_gib": 80.0, "inodes_free": 10**7,
            "docker_ok": True, "image_id": IMAGE_ID, "running_containers": [], "user_systemd": True,
            "seed_dirs": ["/runs/seeds/s1/case_state"]}
    base.update(over)
    return base


class SelectionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.reg = registry(Path(self.tmp.name))

    def tearDown(self):
        self.tmp.cleanup()

    def test_reference_host_preferred_when_idle(self):
        choice, _ = solver_hosts.select(self.reg, [probe("big", physical_cores=64), probe("ref")], 16, 16, seed="s1")
        self.assertEqual(choice["host"], "ref")
        self.assertTrue(choice["timing_comparable"])
        self.assertEqual(choice["memory_cap_gib"], 48)

    def test_compute_host_pin_overrides_preference_and_refuses_fallback(self):
        self.reg["compute_host"] = "ref"
        choice, verdicts = solver_hosts.select(self.reg, [probe("big"), probe("ref")], 16, 16, prefer="big")
        self.assertEqual(choice["host"], "ref")
        self.assertIn("computation host is pinned to ref", verdicts["big"]["reasons"])
        choice, _ = solver_hosts.select(self.reg, [probe("big"), probe("ref", disk_free_gib=10)], 16, 16)
        self.assertIsNone(choice)

    def test_shared_host_excluded_unless_allowed_and_never_timing_comparable(self):
        busy = probe("ref", running_containers=["wingopt-x"])
        choice, verdicts = solver_hosts.select(self.reg, [busy, probe("big", physical_cores=64)], 16, 16, seed="s1")
        self.assertEqual(choice["host"], "big")
        self.assertIn("busy with other containers", verdicts["ref"]["reasons"][0])
        choice, _ = solver_hosts.select(self.reg, [busy], 16, 16, seed="s1", allow_shared=True)
        self.assertEqual(choice["host"], "ref")
        self.assertFalse(choice["timing_comparable"])
        self.assertEqual(choice["shared_with"], ["wingopt-x"])

    def test_own_case_running_blocks_even_when_shared_allowed(self):
        own = probe("ref", running_containers=["dafoam-two-element-baseline-audit"])
        choice, verdicts = solver_hosts.select(self.reg, [own], 16, 16, seed="s1", allow_shared=True)
        self.assertIsNone(choice)
        self.assertIn("already running", verdicts["ref"]["reasons"][0])

    def test_missing_image_low_disk_and_missing_seed_are_rejected(self):
        probes = [probe("big", image_id=""), probe("small", physical_cores=12, disk_free_gib=17.0),
                  probe("ref", seed_dirs=[])]
        choice, verdicts = solver_hosts.select(self.reg, probes, 12, 16, seed="s1")
        self.assertIsNone(choice)
        self.assertIn("exact solver image missing", verdicts["big"]["reasons"])
        self.assertTrue(any("free disk" in r for r in verdicts["small"]["reasons"]))
        self.assertTrue(any("seed checkpoint" in r for r in verdicts["ref"]["reasons"]))

    def test_memory_cap_derived_from_available_ram(self):
        small = probe("big", physical_cores=64, mem_available_gib=28.0)
        choice, _ = solver_hosts.select(self.reg, [small], 16, 16, seed="s1")
        self.assertEqual(choice["memory_cap_gib"], 21)
        tiny = probe("big", physical_cores=64, mem_available_gib=12.0)
        choice, verdicts = solver_hosts.select(self.reg, [tiny], 16, 16, seed="s1")
        self.assertIsNone(choice)
        self.assertTrue(any("GiB available" in r for r in verdicts["big"]["reasons"]))

    def test_cores_requirement_and_preference(self):
        probes = [probe("small", physical_cores=12), probe("big", physical_cores=64, load1=10.0)]
        choice, verdicts = solver_hosts.select(self.reg, probes, 16, 16, seed="s1")
        self.assertEqual(choice["host"], "big")
        self.assertTrue(any("physical cores" in r for r in verdicts["small"]["reasons"]))
        choice, _ = solver_hosts.select(self.reg, probes, 8, 16, seed="s1", prefer="small")
        self.assertEqual(choice["host"], "small")

    def test_session_only_user_systemd_is_rejected(self):
        # October 8: without linger or a seat login, the user manager exited with
        # the launcher's SSH session and the monitor's ExecStopPost killed the run.
        probes = [probe("big", user_linger=False, seat_sessions=0),
                  probe("ref", user_linger=False, seat_sessions=1),
                  probe("small", physical_cores=32, user_linger=True, seat_sessions=0)]
        choice, verdicts = solver_hosts.select(self.reg, probes, 16, 16, seed="s1")
        self.assertEqual(choice["host"], "ref")
        self.assertTrue(any("enable-linger" in r for r in verdicts["big"]["reasons"]))
        self.assertTrue(verdicts["small"]["eligible"])

    def test_unreachable_and_ssh_args(self):
        choice, verdicts = solver_hosts.select(self.reg, [{"host": "big", "reachable": False, "error": "timeout"}], 16, 16)
        self.assertIsNone(choice)
        self.assertEqual(verdicts["big"]["reasons"], ["unreachable: timeout"])
        self.assertEqual(solver_hosts.ssh_args(self.reg, "big"), ["-o", "HostName=100.1.1.1", "big"])
        self.assertEqual(solver_hosts.seed_candidates(self.reg, "ref", "s1"),
                         ["/orig/case_state", "/runs/seeds/s1/case_state"])


if __name__ == "__main__":
    unittest.main()
