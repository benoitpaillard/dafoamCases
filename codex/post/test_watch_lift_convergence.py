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


class EvaluationStagnationTests(unittest.TestCase):
    """Stop after N distinct evaluations without feasible lift improvement (user rule)."""

    def args(self, **overrides):
        values = {
            "history": "OptView.hst", "window": 5, "range_tol": 1.0e-4, "improvement_tol": 5.0e-4,
            "feasibility_tol": 2.0e-3, "required_windows": 2, "min_major": 20, "remesh_max_major": 0,
            "remesh_lift_gain": 0.0, "reference_lift": None, "mesh_constraint": "high_lift.aero_post.nonOrtho",
            "mesh_violation_patience": 0, "mesh_violation_relative_limit": 0.02, "stagnation_evaluations": 6,
        }
        values.update(overrides)
        return SimpleNamespace(**values)

    def decoded(self):
        return {
            "objInfo": {"high_lift.aero_post.CL": {}},
            "conInfo": {"high_lift.aero_post.mainCfMargin": {"lower": np.array([-1.0e30]), "upper": np.array([1.0])}},
        }

    def record(self, index, lift, cf=1.0, major=True, fail=False, x=None):
        return (
            str(index),
            {
                "isMajor": major, "fail": fail, "iter": index, "nMajor": index, "time": float(index),
                "xuser": {"mainShape": np.array([float(index if x is None else x)])},
                "funcs": {"high_lift.aero_post.CL": np.array([-lift]),
                          "high_lift.aero_post.mainCfMargin": np.array([cf])},
            },
        )

    # The December 9 run: lift, scaled main constraint, for evaluations 0..11.
    RUN = [(3.14890, 1.0), (3.20354, 0.76), (3.26220, 0.82), (3.31768, 1.0763), (3.33653, 1.0192),
           (3.33617, 1.0039), (3.33631, 1.0001), (3.33627, 1.0019), (3.33640, 1.0005), (3.33640, 1.0016),
           (3.33321, 1.0038), (3.33500, 1.0010), (3.33600, 1.0005)]

    def test_stops_six_evaluations_after_the_last_feasible_improvement(self):
        records = [self.record(i, lift, cf, major=i not in (7, 10)) for i, (lift, cf) in enumerate(self.RUN)]
        for count in range(1, len(records) + 1):
            state = analyze(self.decoded(), records[:count], self.args())
            stagnation = state["evaluation_stagnation"]
            if count < 13:
                self.assertFalse(stagnation["stagnated"], count)
            else:
                self.assertTrue(state["should_stop"])
                self.assertEqual(state["status"], "stagnated")
                self.assertEqual(state["stop_reason"], "no_feasible_lift_improvement")
                # Seventh evaluation (counted from one): the first feasible value of the plateau.
                self.assertEqual(stagnation["best_feasible_evaluation"], 7)
                self.assertEqual(stagnation["evaluations_since_improvement"], 6)

    def test_duplicates_failures_and_disabled_rule(self):
        records = [self.record(i, 3.0 + 0.01 * i) for i in range(4)]
        duplicated = records + [self.record(10 + i, 3.0 + 0.01 * i, x=i) for i in range(4)] * 3
        state = analyze(self.decoded(), duplicated, self.args())
        self.assertEqual(state["evaluation_stagnation"]["evaluations"], 4)  # same designs counted once
        self.assertFalse(state["evaluation_stagnation"]["stagnated"])
        failing = records + [self.record(20 + i, 9.9, fail=True) for i in range(6)]
        self.assertTrue(analyze(self.decoded(), failing, self.args())["evaluation_stagnation"]["stagnated"])
        infeasible_only = [self.record(i, 3.0, cf=1.5) for i in range(10)]
        self.assertFalse(analyze(self.decoded(), infeasible_only, self.args())["should_stop"])  # nothing feasible yet
        self.assertFalse(analyze(self.decoded(), failing, self.args(stagnation_evaluations=0))["should_stop"])


if __name__ == "__main__":
    unittest.main()
