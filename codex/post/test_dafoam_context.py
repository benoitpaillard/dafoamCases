#!/usr/bin/env python3
"""Regression tests for restoring scenario inputs before DAFoam reverse products."""

from __future__ import annotations

import unittest

import numpy as np

from dafoam_context import MARKER, install


class _Solver:
    """Shared DAFoam solver stand-in: products depend on the last assigned angle."""

    def __init__(self):
        self.angle = None
        self.states = None
        self.assignments = []

    def getOption(self, name):
        assert name == "inputInfo"
        return {"aero_vol_coords": {"type": "volCoord", "components": ["solver", "function"]},
                "patchV": {"type": "patchVelocity", "components": ["solver", "function"]}}

    def set_solver_input(self, inputs):
        self.angle = float(inputs["patchV"][1])
        self.assignments.append(self.angle)

    def setStates(self, states):
        self.states = np.array(states)


def _make_classes():
    class Functions:
        def __init__(self, solver):
            self.DASolver = solver

        def compute_jacvec_product(self, inputs, d_inputs, d_outputs, mode):
            d_inputs["seen_angle"] = self.DASolver.angle

    class Solver:
        stateName = "aero_states"

        def __init__(self, solver, inputs, outputs):
            self.DASolver, self._inputs, self._outputs = solver, inputs, outputs

        def apply_linear(self, inputs, outputs, d_inputs, d_outputs, d_residuals, mode):
            d_inputs["seen_angle"] = self.DASolver.angle

        def solve_linear(self, d_outputs, d_residuals, mode):
            d_residuals["seen_angle"] = self.DASolver.angle
            d_residuals["seen_states"] = self.DASolver.states

    return Functions, Solver


def _inputs(angle):
    return {"aero_states": np.ones(3), "aero_vol_coords": np.zeros(6), "patchV": np.array([50.0, angle])}


class DAFoamContextTests(unittest.TestCase):
    def setUp(self):
        self.Functions, self.Solver = _make_classes()
        self.shared = _Solver()
        self.shared.angle = 13.8  # left behind by the probe scenario

    def test_unwrapped_products_use_the_leftover_angle(self):
        d_inputs = {}
        self.Functions(self.shared).compute_jacvec_product(_inputs(14.8), d_inputs, {"CL": np.array([1.0])}, "rev")
        self.assertEqual(d_inputs["seen_angle"], 13.8)

    def test_function_products_restore_their_scenario_angle(self):
        self.assertTrue(install(self.Functions, self.Solver))
        d_inputs = {}
        self.Functions(self.shared).compute_jacvec_product(_inputs(14.8), d_inputs, {"CL": np.array([1.0])}, "rev")
        self.assertEqual(d_inputs["seen_angle"], 14.8)

    def test_zero_seed_leaves_the_solver_untouched(self):
        install(self.Functions, self.Solver)
        self.Functions(self.shared).compute_jacvec_product(_inputs(14.8), {}, {"CL": np.array([0.0])}, "rev")
        self.assertEqual(self.shared.assignments, [])

    def test_apply_and_solve_linear_restore_inputs_and_states(self):
        install(self.Functions, self.Solver)
        outputs = {"aero_states": np.array([1.0, 2.0, 3.0])}
        component = self.Solver(self.shared, _inputs(14.8), outputs)
        d_inputs, d_residuals = {}, {}
        self.shared.angle = 13.8
        component.apply_linear(_inputs(14.8), outputs, d_inputs, {}, {}, "rev")
        self.assertEqual(d_inputs["seen_angle"], 14.8)
        self.shared.angle = 13.8
        component.solve_linear({}, d_residuals, "rev")
        self.assertEqual(d_residuals["seen_angle"], 14.8)
        np.testing.assert_array_equal(d_residuals["seen_states"], [1.0, 2.0, 3.0])

    def test_install_is_idempotent_and_keeps_originals(self):
        original = self.Functions.compute_jacvec_product
        self.assertTrue(install(self.Functions, self.Solver))
        self.assertFalse(install(self.Functions, self.Solver))
        self.assertTrue(getattr(self.Functions.compute_jacvec_product, MARKER))
        self.assertIs(self.Functions.compute_jacvec_product.__wrapped__, original)


if __name__ == "__main__":
    unittest.main()
