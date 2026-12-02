#!/usr/bin/env python3
"""Regression tests for planned optimizer exit classification."""

from __future__ import annotations

import unittest

from check_planned_optimizer_exit import classify


class PlannedOptimizerExitTests(unittest.TestCase):
    def test_feasible_lift_checkpoint_is_recoverable(self):
        result = classify(
            {
                "status": "checkpoint_terminated",
                "should_stop": True,
                "latest_major_is_feasible": True,
                "latest_feasible": {"evaluation": 4, "lift": 3.4376},
                "stop_reason": "major_iteration_limit",
            },
            None,
        )
        self.assertTrue(result["planned"])
        self.assertEqual(result["source"], "lift_convergence")

    def test_old_signal_checkpoint_is_recoverable(self):
        result = classify(
            {
                "status": "stop_requested",
                "should_stop": True,
                "latest_major_is_feasible": True,
                "latest_feasible": {"evaluation": 4, "lift": 3.4376},
                "stop_reason": "major_iteration_limit",
            },
            None,
        )
        self.assertTrue(result["planned"])

    def test_infeasible_lift_checkpoint_does_not_mask_crash(self):
        result = classify(
            {
                "status": "checkpoint_terminated",
                "should_stop": True,
                "latest_major_is_feasible": False,
                "latest_feasible": {"evaluation": 3, "lift": 3.4},
                "stop_reason": "mesh_quality_violation",
            },
            None,
        )
        self.assertFalse(result["planned"])

    def test_watchdog_termination_is_recoverable(self):
        result = classify(
            None,
            {
                "status": "optimizer_terminated",
                "reason": "pre_solver_mesh_deformation_timeout",
                "evaluation": 9,
            },
        )
        self.assertTrue(result["planned"])
        self.assertEqual(result["source"], "optimizer_watchdog")

    def test_unverified_reports_are_fatal(self):
        result = classify({"status": "monitoring"}, {"status": "timeout_detected"})
        self.assertFalse(result["planned"])


if __name__ == "__main__":
    unittest.main()
