#!/usr/bin/env python3
"""Linear fairness operators for the paired-surface FFD shape variables."""

from __future__ import annotations

import numpy as np


def surface_displacement_matrices(n_streamwise: int):
    """Map shape DVs to lower/upper control-point vertical displacements.

    ``shape_functions`` stores two independent surface motions at every
    interior streamwise station, followed by the LE and TE thickness modes.
    The latter move the lower and upper control points in opposite directions.
    """
    if n_streamwise < 4:
        raise ValueError("An FFD fairness operator needs at least four streamwise stations")
    n_design = 2 * (n_streamwise - 2) + 2
    lower = np.zeros((n_streamwise, n_design))
    upper = np.zeros((n_streamwise, n_design))
    for station in range(1, n_streamwise - 1):
        lower[station, 2 * (station - 1)] = 1.0
        upper[station, 2 * (station - 1) + 1] = 1.0
    lower[0, -2] = 1.0
    upper[0, -2] = -1.0
    lower[-1, -1] = 1.0
    upper[-1, -1] = -1.0
    return lower, upper


def second_difference_matrices(n_streamwise: int):
    """Return exact linear maps from shape DVs to surface second differences."""
    lower, upper = surface_displacement_matrices(n_streamwise)
    difference = np.zeros((n_streamwise - 2, n_streamwise))
    for row in range(n_streamwise - 2):
        difference[row, row : row + 3] = (1.0, -2.0, 1.0)
    return difference @ lower, difference @ upper
