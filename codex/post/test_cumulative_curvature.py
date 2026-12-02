#!/usr/bin/env python3
"""Regression tests for optimizer-visible cumulative curvature fairness."""

from __future__ import annotations

import unittest

import numpy as np

from cumulative_curvature import (
    build_profile_layout,
    complex_step_coordinate_jacobian,
    curvature_variation_ratios,
    curvature_variations,
)


def closed_profile(wave_amplitude=0.0):
    x = np.linspace(1.0, 0.0, 101)
    thickness = 0.11 * np.sqrt(np.maximum(x * (1.0 - x), 0.0))
    upper = np.column_stack((x, thickness))
    lower_x = np.linspace(0.0, 1.0, 101)[1:]
    lower = np.column_stack(
        (
            lower_x,
            -0.11 * np.sqrt(np.maximum(lower_x * (1.0 - lower_x), 0.0))
            + wave_amplitude * np.sin(10.0 * np.pi * lower_x),
        )
    )
    return np.vstack((upper, lower))


class CumulativeCurvatureTests(unittest.TestCase):
    def test_baseline_ratio_is_one_and_waviness_increases_pressure_ratio(self):
        reference = closed_profile()
        layout = build_profile_layout(reference)
        reference_variation = curvature_variations(reference, layout)
        baseline = curvature_variation_ratios(
            reference, layout, reference_variation
        )
        wavy = curvature_variation_ratios(
            closed_profile(0.002), layout, reference_variation
        )
        np.testing.assert_allclose(baseline, np.ones(2), rtol=1.0e-12)
        self.assertGreater(wavy[1], baseline[1])
        self.assertAlmostEqual(wavy[0], baseline[0], places=10)

    def test_complex_step_gradient_matches_centered_difference(self):
        reference = closed_profile()
        layout = build_profile_layout(reference)
        reference_variation = curvature_variations(reference, layout)

        def metric(points):
            return curvature_variation_ratios(
                points, layout, reference_variation
            )

        jacobian = complex_step_coordinate_jacobian(metric, reference)
        point_index = 150
        # Stay inside the 1e-6 smooth-absolute transition. A larger finite
        # difference crosses several near-zero curvature-difference cusps and
        # therefore does not approximate the local derivative.
        step = 1.0e-8
        plus = reference.copy()
        minus = reference.copy()
        plus[point_index, 1] += step
        minus[point_index, 1] -= step
        finite_difference = (metric(plus) - metric(minus)) / (2.0 * step)
        np.testing.assert_allclose(
            jacobian[:, point_index, 1], finite_difference, rtol=2.0e-3, atol=1.0e-7
        )

    def test_metric_is_rigid_motion_invariant(self):
        reference = closed_profile()
        layout = build_profile_layout(reference)
        variation = curvature_variations(reference, layout)
        angle = np.radians(31.0)
        rotation = np.array(
            [[np.cos(angle), -np.sin(angle)], [np.sin(angle), np.cos(angle)]]
        )
        transformed = reference @ rotation.T + np.array([0.8, -0.12])
        np.testing.assert_allclose(
            curvature_variations(transformed, layout), variation, rtol=1.0e-11
        )


if __name__ == "__main__":
    unittest.main()
