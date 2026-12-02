#!/usr/bin/env python3
"""Regression checks for dynamic FFD enclosure and CAD regularity."""

from __future__ import annotations

import unittest

import numpy as np

from cad.generate_geometry import enclosing_ffd_bounds, transform
from check_profile_regularity import regularity_metrics, surface_fairness_metrics
from ffd_fairness import second_difference_matrices, surface_displacement_matrices


class FFDEnvelopeTests(unittest.TestCase):
    def test_envelope_expands_around_cambered_rotated_profile(self):
        local = np.array([[0.0, 0.08], [0.5, 0.14], [1.0, 0.07]])
        profile = transform(local, 0.32, (0.76, -0.04), -32.0)
        bounds, clearance = enclosing_ffd_bounds(
            profile,
            0.32,
            (0.76, -0.04),
            -32.0,
            (-0.03, 0.35, -0.06, 0.06),
        )
        self.assertGreater(bounds[3], 0.14 * 0.32)
        self.assertGreater(float(np.min(clearance)), 0.0)

    def test_kink_metric_detects_an_interior_corner(self):
        x = np.linspace(1.0, 0.0, 101)
        upper = np.column_stack((x, 0.05 * np.sin(np.pi * x)))
        lower = np.column_stack((x[-2::-1], -0.05 * np.sin(np.pi * x[-2::-1])))
        smooth = np.vstack((upper, lower))
        kinked = smooth.copy()
        kinked[50, 1] += 0.02
        self.assertLess(regularity_metrics(smooth)["max_turn_deg"], 5.0)
        self.assertGreater(regularity_metrics(kinked)["max_turn_deg"], 5.0)

    def test_surface_fairness_detects_pressure_side_waviness(self):
        x = np.linspace(1.0, 0.0, 181)
        upper = np.column_stack((x, 0.08 * np.sin(np.pi * x)))
        lower_x = x[-2::-1]
        lower = np.column_stack((lower_x, -0.05 * np.sin(np.pi * lower_x)))
        smooth = np.vstack((upper, lower))
        wavy = smooth.copy()
        le_index = len(upper) - 1
        pressure_x = wavy[le_index:, 0]
        wavy[le_index:, 1] += 0.006 * np.sin(8.0 * np.pi * pressure_x)
        smooth_fairness = surface_fairness_metrics(smooth)
        wavy_fairness = surface_fairness_metrics(wavy)
        self.assertGreater(
            wavy_fairness["surfaces"]["pressure"]["curvature_variation"],
            3.0
            * smooth_fairness["surfaces"]["pressure"]["curvature_variation"],
        )
        self.assertLess(
            wavy_fairness["surfaces"]["suction"]["curvature_variation"],
            1.05
            * smooth_fairness["surfaces"]["suction"]["curvature_variation"],
        )

    def test_ffd_fairness_matrix_matches_surface_second_differences(self):
        n_streamwise = 8
        shape = np.linspace(-0.008, 0.011, 2 * (n_streamwise - 2) + 2)
        lower_surface, upper_surface = surface_displacement_matrices(n_streamwise)
        lower_second, upper_second = second_difference_matrices(n_streamwise)
        np.testing.assert_allclose(lower_second @ shape, np.diff(lower_surface @ shape, 2))
        np.testing.assert_allclose(upper_second @ shape, np.diff(upper_surface @ shape, 2))


if __name__ == "__main__":
    unittest.main()
