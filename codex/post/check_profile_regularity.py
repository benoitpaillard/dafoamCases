#!/usr/bin/env python3
"""Reject CAD profiles containing slope kinks or accumulated curvature waviness."""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

import numpy as np


def read_profile(path: Path):
    points = np.loadtxt(path, skiprows=1)
    points = np.asarray(points, dtype=float)
    if points.ndim != 2 or points.shape[0] < 20 or points.shape[1] < 2:
        raise ValueError(f"Invalid profile in {path}")
    return points[:, :2]


def regularity_metrics(points, edge_exclusion=0.02):
    """Return the largest adjacent-segment turn away from the LE and TE."""
    points = np.asarray(points, dtype=float)
    segments = np.diff(points, axis=0)
    lengths = np.linalg.norm(segments, axis=1)
    if np.any(lengths <= 1.0e-12):
        raise ValueError("Profile contains coincident consecutive points")
    directions = segments / lengths[:, None]
    turns = np.degrees(
        np.arccos(np.clip(np.sum(directions[:-1] * directions[1:], axis=1), -1.0, 1.0))
    )

    te = 0.5 * (points[0] + points[-1])
    le_index = int(np.argmax(np.linalg.norm(points - te, axis=1)))
    chord_vector = te - points[le_index]
    chord = float(np.linalg.norm(chord_vector))
    if not math.isfinite(chord) or chord <= 0.0:
        raise ValueError("Profile has no finite chord")
    chord_axis = chord_vector / chord
    x_over_c = (points[1:-1] - points[le_index]) @ chord_axis / chord
    interior = (x_over_c >= edge_exclusion) & (x_over_c <= 1.0 - edge_exclusion)
    if not np.any(interior):
        raise ValueError("No profile points remain after edge exclusion")
    masked = np.where(interior, turns, -np.inf)
    local_index = int(np.argmax(masked))
    return {
        "max_turn_deg": float(turns[local_index]),
        "point_index": local_index + 1,
        "x_over_c": float(x_over_c[local_index]),
        "edge_exclusion": float(edge_exclusion),
    }


def _profile_frame(points):
    points = np.asarray(points, dtype=float)
    te = 0.5 * (points[0] + points[-1])
    le_index = int(np.argmax(np.linalg.norm(points - te, axis=1)))
    chord_vector = te - points[le_index]
    chord = float(np.linalg.norm(chord_vector))
    if not math.isfinite(chord) or chord <= 0.0:
        raise ValueError("Profile has no finite chord")
    chord_axis = chord_vector / chord
    normal_axis = np.array([-chord_axis[1], chord_axis[0]])
    local = np.column_stack(
        (
            (points - points[le_index]) @ chord_axis / chord,
            (points - points[le_index]) @ normal_axis / chord,
        )
    )
    return le_index, chord, local


def _surface_fairness(points, chord, x_over_c, edge_exclusion, smoothing_points):
    segments = np.diff(points, axis=0)
    lengths = np.linalg.norm(segments, axis=1)
    if np.any(lengths <= 1.0e-12):
        raise ValueError("Profile contains coincident consecutive points")
    first = segments[:-1]
    second = segments[1:]
    cross = first[:, 0] * second[:, 1] - first[:, 1] * second[:, 0]
    dot = np.sum(first * second, axis=1)
    turns = np.arctan2(cross, dot)
    point_x = x_over_c[1:-1]
    interior = (point_x >= edge_exclusion) & (point_x <= 1.0 - edge_exclusion)
    if np.count_nonzero(interior) < smoothing_points + 2:
        raise ValueError("Too few surface points remain for curvature-fairness analysis")
    normalized_lengths = 0.5 * (lengths[:-1] + lengths[1:]) / chord
    curvature = turns / normalized_lengths
    curvature = curvature[interior]
    kernel = np.ones(smoothing_points, dtype=float) / smoothing_points
    smoothed = np.convolve(curvature, kernel, mode="valid")
    variation = float(np.sum(np.abs(np.diff(smoothed))))
    maximum = float(np.max(np.abs(smoothed)))
    significant = smoothed[np.abs(smoothed) >= max(0.02 * maximum, 1.0e-8)]
    inflections = (
        int(np.count_nonzero(np.sign(significant[1:]) != np.sign(significant[:-1])))
        if significant.size > 1
        else 0
    )
    return {
        "curvature_variation": variation,
        "max_abs_curvature": maximum,
        "max_turn_deg": float(np.max(np.abs(np.degrees(turns[interior])))),
        "inflection_count": inflections,
        "point_count": int(np.count_nonzero(interior)),
    }


def surface_fairness_metrics(points, edge_exclusion=0.05, smoothing_points=7):
    """Measure dimensionless curvature variation on all airfoil surfaces.

    Curvature is chord-normalized before taking its total variation, making
    the result independent of element scale. The first/last five percent of
    chord are excluded so legitimate LE radius and finite-TE construction do
    not dominate the waviness measure.
    """
    points = np.asarray(points, dtype=float)
    le_index, chord, local = _profile_frame(points)
    paths = (points[: le_index + 1], points[le_index:])
    local_paths = (local[: le_index + 1], local[le_index:])
    mean_heights = [float(np.mean(path[:, 1])) for path in local_paths]
    suction_index = int(np.argmax(mean_heights))
    labels = ("suction", "pressure") if suction_index == 0 else ("pressure", "suction")
    surfaces = {}
    for label, path, local_path in zip(labels, paths, local_paths):
        surfaces[label] = _surface_fairness(
            path,
            chord,
            local_path[:, 0],
            edge_exclusion,
            smoothing_points,
        )
    return {
        "edge_exclusion": float(edge_exclusion),
        "smoothing_points": int(smoothing_points),
        "surfaces": surfaces,
    }


def analyze(
    main_path,
    flap_path,
    max_turn_deg=5.0,
    edge_exclusion=0.02,
    reference_main_path=None,
    reference_flap_path=None,
    max_curvature_variation_ratio=3.5,
    fairness_edge_exclusion=0.05,
    smoothing_points=7,
):
    reference_paths = {
        "main": reference_main_path,
        "flap": reference_flap_path,
    }
    if (reference_main_path is None) != (reference_flap_path is None):
        raise ValueError("Both fairness-reference profiles must be supplied together")
    elements = {
        "main": regularity_metrics(read_profile(main_path), edge_exclusion),
        "flap": regularity_metrics(read_profile(flap_path), edge_exclusion),
    }
    profile_paths = {"main": main_path, "flap": flap_path}
    for name, metrics in elements.items():
        metrics["limit_deg"] = float(max_turn_deg)
        metrics["satisfied"] = metrics["max_turn_deg"] <= max_turn_deg
        fairness = surface_fairness_metrics(
            read_profile(profile_paths[name]),
            fairness_edge_exclusion,
            smoothing_points,
        )
        metrics["fairness"] = fairness
        if reference_paths[name] is not None:
            reference = surface_fairness_metrics(
                read_profile(reference_paths[name]),
                fairness_edge_exclusion,
                smoothing_points,
            )
            for surface_name, surface in fairness["surfaces"].items():
                reference_variation = reference["surfaces"][surface_name][
                    "curvature_variation"
                ]
                ratio = surface["curvature_variation"] / reference_variation
                surface["reference_curvature_variation"] = float(reference_variation)
                surface["curvature_variation_ratio"] = float(ratio)
                surface["limit_ratio"] = float(max_curvature_variation_ratio)
                surface["satisfied"] = ratio <= max_curvature_variation_ratio
            metrics["satisfied"] = metrics["satisfied"] and all(
                surface["satisfied"] for surface in fairness["surfaces"].values()
            )
    return {
        "max_turn_limit_deg": float(max_turn_deg),
        "max_curvature_variation_ratio": float(max_curvature_variation_ratio),
        "fairness_reference_enabled": reference_main_path is not None,
        "elements": elements,
        "satisfied": all(item["satisfied"] for item in elements.values()),
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--main", type=Path, default=Path("cad/main.dat"))
    parser.add_argument("--flap", type=Path, default=Path("cad/flap.dat"))
    parser.add_argument("--max-turn-deg", type=float, default=5.0)
    parser.add_argument("--edge-exclusion", type=float, default=0.02)
    parser.add_argument("--reference-main", type=Path)
    parser.add_argument("--reference-flap", type=Path)
    parser.add_argument("--max-curvature-variation-ratio", type=float, default=3.5)
    parser.add_argument("--fairness-edge-exclusion", type=float, default=0.05)
    parser.add_argument("--smoothing-points", type=int, default=7)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if (
        args.max_turn_deg <= 0.0
        or args.max_curvature_variation_ratio <= 0.0
        or not 0.0 <= args.edge_exclusion < 0.5
        or not 0.0 <= args.fairness_edge_exclusion < 0.5
        or args.smoothing_points < 1
        or args.smoothing_points % 2 == 0
    ):
        parser.error("max-turn must be positive and edge-exclusion in [0, 0.5)")
    report = analyze(
        args.main,
        args.flap,
        args.max_turn_deg,
        args.edge_exclusion,
        args.reference_main,
        args.reference_flap,
        args.max_curvature_variation_ratio,
        args.fairness_edge_exclusion,
        args.smoothing_points,
    )
    text = json.dumps(report, indent=2) + "\n"
    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text, encoding="utf-8")
    print(text, end="")
    raise SystemExit(0 if report["satisfied"] else 2)


if __name__ == "__main__":
    main()
