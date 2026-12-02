#!/usr/bin/env python3
"""Regression tests for optimization checkpoint decisions."""

from __future__ import annotations

import unittest
from types import SimpleNamespace

import numpy as np

from watch_lift_convergence import analyze


class LiftConvergenceMeshGuardTests(unittest.TestCase):
    def args(self, **overrides):
        values = {
            "history": "OptView.hst",
            "window": 5,
            "range_tol": 1.0e-4,
            "improvement_tol": 1.0e-4,
            "feasibility_tol": 1.0e-4,
            "required_windows": 2,
            "min_major": 20,
            "remesh_max_major": 2,
            "remesh_lift_gain": 0.0,
            "reference_lift": 2.7,
            "mesh_constraint": "high_lift.aero_post.nonOrtho",
            "mesh_violation_patience": 1,
            "mesh_violation_relative_limit": 0.02,
        }
        values.update(overrides)
        return SimpleNamespace(**values)

    def decoded(self):
        return {
            "objInfo": {"high_lift.aero_post.CL": {}},
            "conInfo": {
                "high_lift.aero_post.nonOrtho": {
                    "lower": np.array([-1.0e30]),
                    # The physical 70-degree limit is stored after its 0.02 scaler.
                    "upper": np.array([1.4]),
                }
            },
        }

    def record(self, nonortho_scaled, major=1):
        return (
            str(major),
            {
                "isMajor": True,
                "fail": False,
                "iter": major,
                "nMajor": major,
                "time": float(major),
                "funcs": {
                    "high_lift.aero_post.CL": np.array([-2.8]),
                    "high_lift.aero_post.nonOrtho": np.array([nonortho_scaled]),
                },
            },
        )

    def test_material_mesh_violation_requests_immediate_rebase(self):
        state = analyze(self.decoded(), [self.record(1.5)], self.args())
        self.assertTrue(state["should_stop"])
        self.assertTrue(state["remesh_due"])
        self.assertEqual(state["stop_reason"], "mesh_quality_violation")
        self.assertEqual(state["mesh_violation_streak"], 1)

    def test_small_mesh_violation_does_not_trigger_guard(self):
        state = analyze(self.decoded(), [self.record(1.41)], self.args())
        self.assertFalse(state["should_stop"])
        self.assertEqual(state["mesh_violation_streak"], 0)

    def test_guard_can_be_disabled(self):
        state = analyze(
            self.decoded(),
            [self.record(1.5)],
            self.args(mesh_violation_patience=0),
        )
        self.assertFalse(state["should_stop"])

    def test_remesh_limit_counts_zero_based_first_major(self):
        state = analyze(
            self.decoded(),
            [self.record(1.3, major=0)],
            self.args(mesh_violation_patience=0, remesh_max_major=1),
        )
        self.assertTrue(state["should_stop"])
        self.assertEqual(state["stop_reason"], "major_iteration_limit")


if __name__ == "__main__":
    unittest.main()
