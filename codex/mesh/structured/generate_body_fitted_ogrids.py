#!/usr/bin/env python3
"""Generate two continuous body-fitted O-grids and their conformal core boundary.

Each airfoil is represented by one periodic structured zone.  The radial grid
is built from the CAD wall to a non-intersecting normal-offset contour.  Gmsh
meshes only the outer domain; ``merge_body_fitted_mesh.py`` then reuses the
outer-ring node IDs so that the final mesh is conformal without AMI/overset
interfaces.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np


def load_profile(path: Path) -> np.ndarray:
    points = np.loadtxt(path, skiprows=1)
    if points.ndim != 2 or points.shape[1] < 2 or len(points) < 20:
        raise ValueError(f"invalid airfoil profile: {path}")
    points = np.asarray(points[:, :2], dtype=float)
    if not np.isfinite(points).all():
        raise ValueError(f"non-finite coordinates in {path}")
    if np.linalg.norm(points[0] - points[-1]) < 1.0e-12:
        points = points[:-1]
    area = polygon_area(points)
    if abs(area) < 1.0e-10:
        raise ValueError(f"degenerate airfoil profile: {path}")
    if area < 0.0:
        points = points[::-1].copy()
    return points


def polygon_area(points: np.ndarray) -> float:
    return 0.5 * float(
        np.sum(
            points[:, 0] * np.roll(points[:, 1], -1)
            - np.roll(points[:, 0], -1) * points[:, 1]
        )
    )


def resample_open_curve(points: np.ndarray, count: int, blend: float) -> np.ndarray:
    if count < 3 or not 0.0 <= blend < 1.0:
        raise ValueError("surface count must be >=3 and spacing blend in [0, 1)")
    lengths = np.linalg.norm(np.diff(points, axis=0), axis=1)
    distance = np.concatenate(([0.0], np.cumsum(lengths)))
    parameter = np.linspace(0.0, 1.0, count)
    # Blend cosine clustering with uniform arclength.  A non-zero uniform part
    # avoids vanishingly short TE cells next to the finite-thickness TE face.
    fraction = (1.0 - blend) * parameter + blend * 0.5 * (
        1.0 - np.cos(np.pi * parameter)
    )
    target = fraction * distance[-1]
    return np.column_stack(
        (np.interp(target, distance, points[:, 0]), np.interp(target, distance, points[:, 1]))
    )


def resample_profile(
    points: np.ndarray, upper_count: int, lower_count: int, blend: float
) -> np.ndarray:
    # CAD ordering is upper TE -> LE -> lower TE.  Locate the LE by topology,
    # not by global x: flap rotation can otherwise make a suction-side point
    # the minimum-x point.  The LE is the profile point farthest from the
    # midpoint of the finite-thickness trailing edge, which is invariant to
    # rigid rotation and translation and remains stable under FFD deformation.
    trailing_edge_midpoint = 0.5 * (points[0] + points[-1])
    leading_edge = int(
        np.argmax(np.linalg.norm(points - trailing_edge_midpoint, axis=1))
    )
    if leading_edge < 5 or leading_edge > len(points) - 6:
        raise ValueError("could not locate a well-resolved leading edge")
    upper = resample_open_curve(points[: leading_edge + 1], upper_count, blend)
    lower = resample_open_curve(points[leading_edge:], lower_count, blend)
    result = np.vstack((upper, lower[1:]))
    if polygon_area(result) < 0.0:
        result = result[::-1].copy()
    return result


def outward_vertex_normals(points: np.ndarray) -> np.ndarray:
    edges = np.roll(points, -1, axis=0) - points
    lengths = np.linalg.norm(edges, axis=1)
    if np.min(lengths) < 1.0e-12:
        raise ValueError("profile contains duplicate consecutive points")
    tangents = edges / lengths[:, None]
    edge_normals = np.column_stack((tangents[:, 1], -tangents[:, 0]))
    normals = edge_normals + np.roll(edge_normals, 1, axis=0)
    normal_lengths = np.linalg.norm(normals, axis=1)
    # A 180-degree cusp is handled with the following-edge normal.  The CAD
    # profiles have finite trailing-edge thickness, so this is only a guard.
    singular = normal_lengths < 1.0e-10
    normals[singular] = edge_normals[singular]
    normal_lengths[singular] = 1.0
    return normals / normal_lengths[:, None]


def segment_intersection(
    a: np.ndarray, b: np.ndarray, c: np.ndarray, d: np.ndarray
) -> bool:
    def orient(p: np.ndarray, q: np.ndarray, r: np.ndarray) -> float:
        first = q - p
        second = r - p
        return float(first[0] * second[1] - first[1] * second[0])

    o1, o2 = orient(a, b, c), orient(a, b, d)
    o3, o4 = orient(c, d, a), orient(c, d, b)
    tol = 1.0e-13
    return o1 * o2 < -tol and o3 * o4 < -tol


def assert_simple_polygon(points: np.ndarray, label: str) -> None:
    count = len(points)
    starts = points
    ends = np.roll(points, -1, axis=0)
    for first in range(count):
        candidates = np.arange(first + 2, count)
        if first == 0:
            candidates = candidates[candidates != count - 1]
        if not len(candidates):
            continue
        a, b = starts[first], ends[first]
        c, d = starts[candidates], ends[candidates]
        first_edge = b - a
        second_edges = d - c
        o1 = first_edge[0] * (c[:, 1] - a[1]) - first_edge[1] * (c[:, 0] - a[0])
        o2 = first_edge[0] * (d[:, 1] - a[1]) - first_edge[1] * (d[:, 0] - a[0])
        o3 = second_edges[:, 0] * (a[1] - c[:, 1]) - second_edges[:, 1] * (a[0] - c[:, 0])
        o4 = second_edges[:, 0] * (b[1] - c[:, 1]) - second_edges[:, 1] * (b[0] - c[:, 0])
        intersections = (o1 * o2 < -1.0e-13) & (o3 * o4 < -1.0e-13)
        if np.any(intersections):
            second = int(candidates[np.flatnonzero(intersections)[0]])
            raise ValueError(
                f"{label} self-intersects at segments {first} and {second}"
            )


def radial_fractions(count: int, growth: float) -> np.ndarray:
    if count < 2 or growth < 1.0:
        raise ValueError("radial cell count must be >=2 and growth must be >=1")
    widths = growth ** np.arange(count, dtype=float)
    cumulative = np.concatenate(([0.0], np.cumsum(widths)))
    return cumulative / cumulative[-1]


def growth_for_first_height(
    thickness: float, count: int, configured_growth: float, target_height: float
) -> float:
    """Reduce radial growth as an O-grid contracts, preserving its first cell."""
    if target_height <= 0.0:
        raise ValueError("target first-cell height must be positive")
    minimum_thickness = count * target_height
    if thickness < minimum_thickness * (1.0 - 1.0e-12):
        raise ValueError(
            f"O-grid thickness {thickness:.6e} m cannot contain {count} cells "
            f"with first height {target_height:.6e} m"
        )

    def first_height(growth: float) -> float:
        return thickness / float(np.sum(growth ** np.arange(count, dtype=float)))

    # The validated nominal grid has a first height slightly larger than its
    # requested minimum.  Keep its configured growth until contraction would
    # make the first layer too fine, then solve for the lower growth ratio that
    # maintains the target height.  Cell counts and logical connectivity stay
    # unchanged across every remesh.
    if first_height(configured_growth) >= target_height:
        return configured_growth
    low, high = 1.0, configured_growth
    for _ in range(80):
        middle = 0.5 * (low + high)
        if first_height(middle) > target_height:
            low = middle
        else:
            high = middle
    return 0.5 * (low + high)


def build_ring(
    wall: np.ndarray, offset: float, radial_cells: int, growth: float
) -> np.ndarray:
    normals = outward_vertex_normals(wall)
    outer = wall + offset * normals
    assert_simple_polygon(outer, "O-grid outer contour")
    if polygon_area(outer) <= polygon_area(wall):
        raise ValueError("normal offset did not enlarge airfoil contour")
    fractions = radial_fractions(radial_cells, growth)
    ring = wall[None, :, :] + fractions[:, None, None] * (outer - wall)[None, :, :]
    # Verify every logical cell before any external mesher is called.
    quads = np.stack(
        (
            ring[:-1],
            ring[1:],
            np.roll(ring[1:], -1, axis=1),
            np.roll(ring[:-1], -1, axis=1),
        ),
        axis=2,
    )
    signed_areas = 0.5 * np.sum(
        quads[..., 0] * np.roll(quads[..., 1], -1, axis=2)
        - np.roll(quads[..., 0], -1, axis=2) * quads[..., 1],
        axis=2,
    )
    minimum_area = float(np.min(signed_areas))
    if minimum_area <= 1.0e-15:
        raise ValueError(
            f"folded O-grid cell detected; minimum area={minimum_area:.6e}"
        )
    return ring


def build_adaptive_rings(
    profiles: dict[str, np.ndarray],
    requested_offset: float,
    radial_cells: int,
    configured_growth: float,
    target_first_height: float,
    minimum_clearance: float,
) -> tuple[dict[str, np.ndarray], float, float, float]:
    """Use the thickest common O-grid envelope that keeps both zones valid."""

    def attempt(offset: float) -> tuple[dict[str, np.ndarray], float, float] | None:
        try:
            growth = growth_for_first_height(
                offset, radial_cells, configured_growth, target_first_height
            )
            rings = {
                label: build_ring(profile, offset, radial_cells, growth)
                for label, profile in profiles.items()
            }
        except ValueError:
            return None
        clearance = minimum_distance(rings["main"][-1], rings["flap"][-1])
        if clearance < minimum_clearance:
            return None
        return rings, clearance, growth

    nominal = attempt(requested_offset)
    if nominal is not None:
        rings, clearance, growth = nominal
        return rings, requested_offset, clearance, growth

    minimum_offset = radial_cells * target_first_height * (1.0 + 1.0e-8)
    minimum = attempt(minimum_offset)
    if minimum is None:
        wall_clearance = minimum_distance(profiles["main"], profiles["flap"])
        raise ValueError(
            "No valid conformal O-grid envelope can preserve the requested "
            f"{minimum_clearance:.6e} m outer-ring clearance; wall clearance is "
            f"{wall_clearance:.6e} m"
        )

    # Validity is monotone for the normal offsets used here: larger envelopes
    # reduce inter-grid clearance and eventually fold or intersect.  Bisection
    # returns the maximum usable thickness without changing logical topology.
    low, high = minimum_offset, requested_offset
    best = minimum
    best_offset = minimum_offset
    for _ in range(50):
        middle = 0.5 * (low + high)
        candidate = attempt(middle)
        if candidate is None:
            high = middle
        else:
            low = middle
            best = candidate
            best_offset = middle
    rings, clearance, growth = best
    return rings, best_offset, clearance, growth


def minimum_distance(first: np.ndarray, second: np.ndarray) -> float:
    value = np.inf
    # Chunk the calculation so this remains cheap for much denser future CAD.
    for start in range(0, len(first), 256):
        delta = first[start : start + 256, None, :] - second[None, :, :]
        value = min(value, float(np.sqrt(np.sum(delta * delta, axis=2)).min()))
    return value


def write_core_geo(
    path: Path,
    rings: dict[str, np.ndarray],
    domain: dict[str, float],
    settings: dict[str, float],
    full_quad_core: bool = False,
) -> dict[str, object]:
    point_id = 0
    curve_id = 0
    lines: list[str] = [
        'SetFactory("OpenCASCADE");',
        "Geometry.Tolerance = 1e-12;",
        "Mesh.MshFileVersion = 2.2;",
        "Mesh.SaveAll = 0;",
        "Mesh.Algorithm = 6;",
        "Mesh.CharacteristicLengthExtendFromBoundary = 0;",
        "Mesh.CharacteristicLengthFromPoints = 0;",
        "Mesh.CharacteristicLengthFromCurvature = 0;",
    ]
    if full_quad_core:
        lines.extend(
            (
                "Mesh.RecombinationAlgorithm = 3;",
                "Mesh.RecombineAll = 1;",
            )
        )

    def point(xy: np.ndarray, size: float) -> int:
        nonlocal point_id
        point_id += 1
        lines.append(
            f"Point({point_id}) = {{{xy[0]:.16e}, {xy[1]:.16e}, 0, {size:.16e}}};"
        )
        return point_id

    def line(start: int, end: int) -> int:
        nonlocal curve_id
        curve_id += 1
        lines.append(f"Line({curve_id}) = {{{start}, {end}}};")
        return curve_id

    far_size = float(settings["farfield_size_m"])
    corners = [
        np.asarray([domain["xmin_m"], domain["ymin_m"]]),
        np.asarray([domain["xmax_m"], domain["ymin_m"]]),
        np.asarray([domain["xmax_m"], domain["ymax_m"]]),
        np.asarray([domain["xmin_m"], domain["ymax_m"]]),
    ]
    corner_ids = [point(corner, far_size) for corner in corners]
    outer_curves = [
        line(corner_ids[index], corner_ids[(index + 1) % 4]) for index in range(4)
    ]
    lines.append(f"Curve Loop(1) = {{{', '.join(map(str, outer_curves))}}};")

    hole_loop_ids: list[int] = []
    interface_points: dict[str, list[int]] = {}
    interface_curves: dict[str, list[int]] = {}
    loop_id = 1
    interface_size = float(settings["interface_size_m"])
    for label in ("main", "flap"):
        contour = rings[label][-1]
        ids = [point(xy, interface_size) for xy in contour]
        curves = [line(ids[index], ids[(index + 1) % len(ids)]) for index in range(len(ids))]
        loop_id += 1
        # The stored contour is CCW; reverse both order and direction for a
        # correctly oriented hole loop.
        reverse_curves = [-value for value in reversed(curves)]
        lines.append(f"Curve Loop({loop_id}) = {{{', '.join(map(str, reverse_curves))}}};")
        hole_loop_ids.append(loop_id)
        interface_points[label] = ids
        interface_curves[label] = curves

    surface_id = 1
    loops = [1, *hole_loop_ids]
    lines.append(f"Plane Surface({surface_id}) = {{{', '.join(map(str, loops))}}};")
    lines.append(f'Physical Curve("inout") = {{{", ".join(map(str, outer_curves))}}};')
    lines.append(f'Physical Surface("fluid_core") = {{{surface_id}}};')

    # Resolve the slot and near wake, while allowing a much coarser farfield.
    all_interface_curves = [
        value for label in ("main", "flap") for value in interface_curves[label]
    ]
    lines.extend(
        [
            # Exactly one core edge must meet every structured outer-ring edge.
            # Without this, Gmsh may split the finite-thickness trailing-edge
            # segment and create a non-conformal hanging node.
            f"Transfinite Curve {{{', '.join(map(str, all_interface_curves))}}} = "
            f"{3 if full_quad_core else 2};",
            "Field[1] = Distance;",
            f"Field[1].CurvesList = {{{', '.join(map(str, all_interface_curves))}}};",
            "Field[1].Sampling = 200;",
            "Field[2] = Threshold;",
            "Field[2].InField = 1;",
            f"Field[2].SizeMin = {float(settings['near_body_size_m']):.16e};",
            f"Field[2].SizeMax = {far_size:.16e};",
            f"Field[2].DistMin = {float(settings['near_distance_m']):.16e};",
            f"Field[2].DistMax = {float(settings['far_distance_m']):.16e};",
            "Field[3] = Box;",
            f"Field[3].VIn = {float(settings['wake_size_m']):.16e};",
            f"Field[3].VOut = {far_size:.16e};",
            f"Field[3].XMin = {float(settings['wake_xmin_m']):.16e};",
            f"Field[3].XMax = {float(settings['wake_xmax_m']):.16e};",
            f"Field[3].YMin = {float(settings['wake_ymin_m']):.16e};",
            f"Field[3].YMax = {float(settings['wake_ymax_m']):.16e};",
            "Field[4] = Min;",
            "Field[4].FieldsList = {2, 3};",
            "Background Field = 4;",
            "Mesh 2;",
        ]
    )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {
        "interface_point_counts": {
            label: len(values) for label, values in interface_points.items()
        },
        "interface_curve_counts": {
            label: len(values) for label, values in interface_curves.items()
        },
        "outer_curve_ids": outer_curves,
        "full_quad_core": full_quad_core,
        "interface_subdivision": 2 if full_quad_core else 1,
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--main", type=Path, required=True)
    parser.add_argument("--flap", type=Path, required=True)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--core-geo", type=Path, required=True)
    parser.add_argument("--rings", type=Path, required=True)
    parser.add_argument("--metadata", type=Path, required=True)
    parser.add_argument("--full-quad-core", action="store_true")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    config = json.loads(args.config.read_text(encoding="utf-8"))
    settings = config["body_fitted_ogrid"]
    raw_profiles = {"main": load_profile(args.main), "flap": load_profile(args.flap)}
    surface_nodes = config["surface_nodes"]
    blend = float(settings["surface_spacing_cosine_blend"])
    profiles = {
        "main": resample_profile(
            raw_profiles["main"],
            int(surface_nodes["main_upper"]),
            int(surface_nodes["main_lower"]),
            blend,
        ),
        "flap": resample_profile(
            raw_profiles["flap"],
            int(surface_nodes["flap_upper"]),
            int(surface_nodes["flap_lower"]),
            blend,
        ),
    }
    offset = float(settings["outer_offset_m"])
    radial_cells = int(settings["radial_cells"])
    growth = float(settings["radial_growth_ratio"])
    minimum_clearance = float(settings["minimum_outer_ring_clearance_m"])
    target_first_height = float(config["boundary_layer"]["first_height_m"])
    rings, effective_offset, clearance, effective_growth = build_adaptive_rings(
        profiles,
        offset,
        radial_cells,
        growth,
        target_first_height,
        minimum_clearance,
    )
    args.rings.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(args.rings, main=rings["main"], flap=rings["flap"])
    geo_metadata = write_core_geo(
        args.core_geo,
        rings,
        config["domain"],
        config["core"],
        full_quad_core=args.full_quad_core,
    )
    first_heights = {
        label: float(np.linalg.norm(ring[1] - ring[0], axis=1).min())
        for label, ring in rings.items()
    }
    metadata = {
        "generator": "two_continuous_body_fitted_ogrids_v1",
        "topology": {
            "structured_zones": 2,
            "structured_zone_names": ["main_ogrid", "flap_ogrid"],
            "periodic_circumferential": True,
            "conformal_outer_core_interface": True,
            "outer_core": (
                "unstructured_quadrilateral"
                if args.full_quad_core
                else "unstructured_triangular"
            ),
            "overset": False,
            "ami": False,
        },
        "radial_cells": radial_cells,
        "radial_growth_ratio": effective_growth,
        "configured_radial_growth_ratio": growth,
        "outer_offset_m": effective_offset,
        "requested_outer_offset_m": offset,
        "outer_offset_adapted": effective_offset < offset * (1.0 - 1.0e-10),
        "outer_ring_clearance_m": clearance,
        "minimum_first_cell_height_m": first_heights,
        "wall_intervals": {label: len(profile) for label, profile in profiles.items()},
        "structured_quad_cells": {
            label: radial_cells * len(profile) for label, profile in profiles.items()
        },
        "core_geometry": geo_metadata,
    }
    args.metadata.write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(metadata, indent=2))


if __name__ == "__main__":
    main()
