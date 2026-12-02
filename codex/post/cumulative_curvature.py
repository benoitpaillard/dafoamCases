#!/usr/bin/env python3
"""Differentiable cumulative curvature-variation metrics for airfoil profiles.

The fresh-mesh regularity gate remains authoritative.  These routines provide
the optimizer with a smooth version of the same quantity so that it can move
along the fairness boundary instead of repeatedly stepping across it.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class SurfaceLayout:
    """Fixed topology and edge mask for one side of a closed profile."""

    start: int
    stop: int
    interior: np.ndarray


@dataclass(frozen=True)
class ProfileLayout:
    """Fixed LE split and suction/pressure ordering for a closed profile."""

    le_index: int
    suction: SurfaceLayout
    pressure: SurfaceLayout


def _profile_frame(points):
    points = np.asarray(points)
    te = 0.5 * (points[0] + points[-1])
    le_index = int(np.argmax(np.linalg.norm(np.real(points - te), axis=1)))
    chord_vector = te - points[le_index]
    chord = np.sqrt(np.sum(chord_vector * chord_vector))
    chord_axis = chord_vector / chord
    normal_axis = np.array([-chord_axis[1], chord_axis[0]])
    local = np.column_stack(
        (
            (points - points[le_index]) @ chord_axis / chord,
            (points - points[le_index]) @ normal_axis / chord,
        )
    )
    return le_index, chord, local


def build_profile_layout(points, edge_exclusion=0.05, smoothing_points=7):
    """Freeze profile topology and edge masks at the remeshed baseline."""
    points = np.asarray(points, dtype=float)
    if points.ndim != 2 or points.shape[1] != 2 or points.shape[0] < 20:
        raise ValueError("A curvature profile must contain at least 20 2-D points")
    le_index, _, local = _profile_frame(points)
    bounds = ((0, le_index + 1), (le_index, len(points)))
    paths = tuple(local[start:stop] for start, stop in bounds)
    mean_heights = tuple(float(np.mean(path[:, 1])) for path in paths)
    suction_path = int(np.argmax(mean_heights))
    layouts = []
    for (start, stop), path in zip(bounds, paths):
        point_x = path[1:-1, 0]
        interior = (point_x >= edge_exclusion) & (point_x <= 1.0 - edge_exclusion)
        if np.count_nonzero(interior) < smoothing_points + 2:
            raise ValueError("Too few surface points remain for curvature analysis")
        layouts.append(SurfaceLayout(start, stop, interior))
    return ProfileLayout(
        le_index=le_index,
        suction=layouts[suction_path],
        pressure=layouts[1 - suction_path],
    )


def _surface_variation(
    points,
    chord,
    surface_layout,
    smoothing_points=7,
    absolute_smoothing=1.0e-6,
):
    path = points[surface_layout.start : surface_layout.stop]
    segments = np.diff(path, axis=0)
    lengths = np.sqrt(np.sum(segments * segments, axis=1))
    first = segments[:-1]
    second = segments[1:]
    cross = first[:, 0] * second[:, 1] - first[:, 1] * second[:, 0]
    dot = np.sum(first * second, axis=1)
    # Adjacent turns are restricted to five degrees by the independent CAD
    # gate, hence dot remains positive and atan(cross/dot) is equivalent to
    # atan2 while remaining compatible with complex-step differentiation.
    turns = np.arctan(cross / dot)
    normalized_lengths = 0.5 * (lengths[:-1] + lengths[1:]) / chord
    curvature = (turns / normalized_lengths)[surface_layout.interior]
    kernel = np.ones(smoothing_points, dtype=float) / smoothing_points
    smoothed = np.convolve(curvature, kernel, mode="valid")
    delta = np.diff(smoothed)
    epsilon = float(absolute_smoothing)
    if epsilon <= 0.0:
        return np.sum(np.abs(delta))
    # Subtracting epsilon makes a locally constant curvature distribution
    # contribute exactly zero without changing the smooth derivative.
    return np.sum(np.sqrt(delta * delta + epsilon * epsilon) - epsilon)


def curvature_variations(
    points,
    layout,
    smoothing_points=7,
    absolute_smoothing=1.0e-6,
):
    """Return smooth total curvature variation in suction/pressure order."""
    points = np.asarray(points)
    if points.ndim != 2 or points.shape[1] != 2:
        raise ValueError("Profile coordinates must be an (N, 2) array")
    te = 0.5 * (points[0] + points[-1])
    chord_vector = te - points[layout.le_index]
    chord = np.sqrt(np.sum(chord_vector * chord_vector))
    return np.asarray(
        [
            _surface_variation(
                points,
                chord,
                layout.suction,
                smoothing_points,
                absolute_smoothing,
            ),
            _surface_variation(
                points,
                chord,
                layout.pressure,
                smoothing_points,
                absolute_smoothing,
            ),
        ]
    )


def curvature_variation_ratios(
    points,
    layout,
    reference_variations,
    smoothing_points=7,
    absolute_smoothing=1.0e-6,
):
    """Return cumulative variation ratios relative to the analytic profile."""
    reference = np.asarray(reference_variations, dtype=float)
    if reference.shape != (2,) or np.any(reference <= 0.0):
        raise ValueError("Reference curvature variations must be two positive values")
    return curvature_variations(
        points,
        layout,
        smoothing_points,
        absolute_smoothing,
    ) / reference


def complex_step_coordinate_jacobian(function, points, step=1.0e-40):
    """Differentiate a small vector profile metric with respect to x/y points."""
    points = np.asarray(points, dtype=float)
    baseline = np.atleast_1d(function(points))
    jacobian = np.zeros((baseline.size, points.shape[0], points.shape[1]))
    for point_index in range(points.shape[0]):
        for coordinate in range(points.shape[1]):
            perturbed = points.astype(complex)
            perturbed[point_index, coordinate] += 1j * step
            jacobian[:, point_index, coordinate] = (
                np.imag(np.atleast_1d(function(perturbed))) / step
            )
    return jacobian
