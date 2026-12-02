#!/usr/bin/env python3

import unittest
from types import SimpleNamespace

from watch_optimizer_progress import ProgressTracker


class ProgressTrackerTests(unittest.TestCase):
    def args(self):
        return SimpleNamespace(
            expected_pids=16,
            pre_solver_timeout=300.0,
            idle_timeout=1200.0,
            kill_after=30.0,
        )

    def test_pre_solver_mesh_timeout(self):
        tracker = ProgressTracker(0.0)
        tracker.consume_log("Driver debug print for iter coord: rank0:pyOptSparse_Uno|9\n", 10.0)
        self.assertEqual(tracker.phase, "pre_solver_mesh_deformation")
        self.assertEqual(tracker.evaluation, 9)
        self.assertIsNone(tracker.timeout_reason(309.9, 300.0, 1200.0))
        self.assertEqual(
            tracker.timeout_reason(310.0, 300.0, 1200.0),
            "pre_solver_mesh_deformation_timeout",
        )

    def test_solver_entry_uses_long_idle_timeout(self):
        tracker = ProgressTracker(0.0)
        tracker.consume_log("Driver debug print for iter coord: rank0:pyOptSparse_Uno|4\n", 10.0)
        tracker.consume_log("DAInputVolCoord.\n", 20.0)
        self.assertEqual(tracker.phase, "solver_or_derivatives")
        self.assertIsNone(tracker.timeout_reason(319.0, 300.0, 1200.0))
        self.assertEqual(
            tracker.timeout_reason(1220.0, 300.0, 1200.0),
            "optimizer_output_idle_timeout",
        )

    def test_history_commit_clears_short_timeout(self):
        tracker = ProgressTracker(0.0)
        tracker.consume_log("Driver debug print for iter coord: rank0:pyOptSparse_Uno|7\n", 10.0)
        tracker.note_history_activity(40.0)
        self.assertEqual(tracker.phase, "optimizer_update")
        self.assertIsNone(tracker.evaluation_started_at)
        self.assertIsNone(tracker.timeout_reason(400.0, 300.0, 1200.0))

    def test_old_solver_marker_does_not_clear_new_evaluation_timeout(self):
        tracker = ProgressTracker(0.0)
        tracker.consume_log(
            "DAInputVolCoord.\n"
            "Driver debug print for iter coord: rank0:pyOptSparse_Uno|8\n",
            10.0,
        )
        self.assertEqual(tracker.evaluation, 8)
        self.assertEqual(tracker.phase, "pre_solver_mesh_deformation")

    def test_state_reports_phase_and_elapsed_time(self):
        tracker = ProgressTracker(0.0)
        tracker.consume_log("Driver debug print for iter coord: rank0:pyOptSparse_Uno|2\n", 5.0)
        state = tracker.state(25.0, self.args(), [1] * 16)
        self.assertEqual(state["status"], "monitoring")
        self.assertEqual(state["evaluation"], 2)
        self.assertEqual(state["evaluation_elapsed_seconds"], 20.0)


if __name__ == "__main__":
    unittest.main()
