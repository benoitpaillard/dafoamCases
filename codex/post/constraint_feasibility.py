#!/usr/bin/env python3
"""Constraint-feasibility policy shared by optimization export and validation."""

from __future__ import annotations

import numpy as np


MESH_QUALITY_CONSTRAINTS = frozenset(
    {
        "high_lift.aero_post.skewness",
        "high_lift.aero_post.nonOrtho",
    }
)


def record_is_feasible(
    record,
    constraint_info,
    tolerance=1.0e-8,
    ignored_constraints=(),
):
    """Return whether a completed record satisfies all non-ignored constraints."""
    if record.get("fail", False):
        return False
    ignored = frozenset(ignored_constraints)
    for name, info in constraint_info.items():
        if name in ignored or name not in record["funcs"]:
            continue
        values = np.ravel(np.asarray(record["funcs"][name], dtype=float))
        if not np.all(np.isfinite(values)):
            return False
        lower = np.broadcast_to(
            np.ravel(np.asarray(info["lower"], dtype=float)), values.shape
        )
        upper = np.broadcast_to(
            np.ravel(np.asarray(info["upper"], dtype=float)), values.shape
        )
        if np.any(values < lower - tolerance) or np.any(values > upper + tolerance):
            return False
    return True


def validation_candidate_class(record, constraint_info, tolerance=1.0e-8):
    """Classify a major iterate as strict-feasible, mesh-only, or inadmissible."""
    if record_is_feasible(record, constraint_info, tolerance=tolerance):
        return "strict_feasible"
    if record_is_feasible(
        record,
        constraint_info,
        tolerance=tolerance,
        ignored_constraints=MESH_QUALITY_CONSTRAINTS,
    ):
        return "mesh_only_infeasible"
    return None
