#!/usr/bin/env python3
"""Regression tests for fresh-remesh candidate admission."""

from __future__ import annotations

import unittest

import numpy as np

from constraint_feasibility import validation_candidate_class


class ValidationCandidatePolicyTests(unittest.TestCase):
    def constraints(self):
        return {
            "high_lift.aero_post.nonOrtho": {
                "lower": np.array([-1.0e30]),
                "upper": np.array([1.4]),
            },
            "stall_margin.value": {
                "lower": np.array([0.0]),
                "upper": np.array([1.0e30]),
            },
        }

    def record(self, nonortho=1.3, stall_margin=0.1, fail=False):
        return {
            "fail": fail,
            "funcs": {
                "high_lift.aero_post.nonOrtho": np.array([nonortho]),
                "stall_margin.value": np.array([stall_margin]),
            },
        }

    def test_strict_feasible_candidate(self):
        self.assertEqual(
            validation_candidate_class(self.record(), self.constraints()),
            "strict_feasible",
        )

    def test_mesh_only_violation_is_remesh_candidate(self):
        self.assertEqual(
            validation_candidate_class(
                self.record(nonortho=1.6), self.constraints()
            ),
            "mesh_only_infeasible",
        )

    def test_physical_violation_remains_inadmissible(self):
        self.assertIsNone(
            validation_candidate_class(
                self.record(nonortho=1.6, stall_margin=-0.01), self.constraints()
            )
        )

    def test_failed_evaluation_remains_inadmissible(self):
        self.assertIsNone(
            validation_candidate_class(
                self.record(nonortho=1.6, fail=True), self.constraints()
            )
        )


if __name__ == "__main__":
    unittest.main()
