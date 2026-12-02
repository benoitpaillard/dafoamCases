#!/usr/bin/env python3
"""Create a deterministic Gmsh definition for a two-element CFD mesh.

The surface topology is fixed explicitly: each airfoil is split into an upper
spline, lower spline, and finite trailing-edge line with prescribed node
counts. Gmsh grows conformal quadrilateral boundary-layer bands from those
curves, creates a recombined quad core, then extrudes it by one cell in span.

The resulting mesh is intended to be generated once and subsequently moved by
pyGeo/IDWarp. A controlled regrid can reuse this script with the same config.
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

import numpy as np


def load_profile(path: Path) -> np.ndarray:
    points = np.loadtxt(path, skiprows=1, dtype=float)
    if points.ndim != 2 or points.shape[1] < 2 or len(points) < 20:
        raise ValueError(f"{path} is not a valid two-column airfoil profile")
    points = np.asarray(points[:, :2], dtype=float)
    if np.linalg.norm(points[0] - points[-1]) < 1.0e-12:
        points = points[:-1]
    if not np.all(np.isfinite(points)):
        raise ValueError(f"{path} contains non-finite coordinates")
    return points


def signed_area(points: np.ndarray) -> float:
    following = np.roll(points, -1, axis=0)
    return 0.5 * float(
        np.sum(points[:, 0] * following[:, 1] - following[:, 0] * points[:, 1])
    )


def orient_counterclockwise(points: np.ndarray) -> np.ndarray:
    if signed_area(points) < 0.0:
        points = points[::-1].copy()
    return points


def split_surfaces(points: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Return TE->LE upper, LE->TE lower, and the blunt TE endpoints.

    CAD files in this case use TE-upper -> upper -> LE -> lower -> TE-lower.
    The farthest point from the trailing-edge midpoint is a more robust LE
    locator than minimum global x after flap rotation.
    """
    te_midpoint = 0.5 * (points[0] + points[-1])
    le_index = int(np.argmax(np.linalg.norm(points - te_midpoint, axis=1)))
    if le_index < 4 or le_index > len(points) - 5:
        raise ValueError("Could not split profile into well-resolved upper/lower surfaces")
    upper = points[: le_index + 1]
    lower = points[le_index:]
    return upper, lower, np.vstack((points[-1], points[0]))


def resample_open_curve(points: np.ndarray, count: int) -> np.ndarray:
    if count < 2:
        raise ValueError("Open-curve node count must be at least two")
    segment = np.linalg.norm(np.diff(points, axis=0), axis=1)
    cumulative = np.concatenate(([0.0], np.cumsum(segment)))
    if cumulative[-1] <= 0.0:
        raise ValueError("Cannot resample a zero-length curve")
    # A cosine distribution keeps additional nodes near both the leading and
    # trailing ends while retaining an exact, fixed node count.
    theta = np.linspace(0.0, math.pi, count)
    targets = cumulative[-1] * 0.5 * (1.0 - np.cos(theta))
    x = np.interp(targets, cumulative, points[:, 0])
    y = np.interp(targets, cumulative, points[:, 1])
    return np.column_stack((x, y))


def point_segment_distance(point: np.ndarray, start: np.ndarray, end: np.ndarray) -> float:
    delta = end - start
    denom = float(np.dot(delta, delta))
    if denom <= 1.0e-30:
        return float(np.linalg.norm(point - start))
    fraction = float(np.clip(np.dot(point - start, delta) / denom, 0.0, 1.0))
    return float(np.linalg.norm(point - (start + fraction * delta)))


def minimum_polyline_distance(first: np.ndarray, second: np.ndarray) -> float:
    # The CAD curves are modest (hundreds of points), so an exhaustive vertex
    # to segment diagnostic is deterministic and sufficiently inexpensive.
    result = math.inf
    first_segments = zip(first, np.roll(first, -1, axis=0))
    second_segments = list(zip(second, np.roll(second, -1, axis=0)))
    for a0, a1 in first_segments:
        for b0, b1 in second_segments:
            result = min(
                result,
                point_segment_distance(a0, b0, b1),
                point_segment_distance(a1, b0, b1),
                point_segment_distance(b0, a0, a1),
                point_segment_distance(b1, a0, a1),
            )
    return float(result)


class GeoWriter:
    def __init__(self) -> None:
        self.lines: list[str] = []
        self.point_id = 0
        self.curve_id = 0
        self.loop_id = 0
        self.surface_id = 0

    def emit(self, text: str = "") -> None:
        self.lines.append(text)

    def add_point(self, xy: np.ndarray, size: float) -> int:
        self.point_id += 1
        self.emit(
            f"Point({self.point_id}) = "
            f"{{{xy[0]:.16e}, {xy[1]:.16e}, 0, {size:.16e}}};"
        )
        return self.point_id

    def add_spline(self, point_ids: list[int]) -> int:
        self.curve_id += 1
        joined = ", ".join(str(value) for value in point_ids)
        self.emit(f"Spline({self.curve_id}) = {{{joined}}};")
        return self.curve_id

    def add_line(self, start: int, end: int) -> int:
        self.curve_id += 1
        self.emit(f"Line({self.curve_id}) = {{{start}, {end}}};")
        return self.curve_id

    def add_loop(self, curve_ids: list[int]) -> int:
        self.loop_id += 1
        joined = ", ".join(str(value) for value in curve_ids)
        self.emit(f"Curve Loop({self.loop_id}) = {{{joined}}};")
        return self.loop_id

    def add_plane_surface(self, loop_ids: list[int]) -> int:
        self.surface_id += 1
        joined = ", ".join(str(value) for value in loop_ids)
        self.emit(f"Plane Surface({self.surface_id}) = {{{joined}}};")
        return self.surface_id


def add_airfoil(
    writer: GeoWriter,
    points: np.ndarray,
    upper_count: int,
    lower_count: int,
    trailing_edge_count: int,
    tangential_size: float,
) -> dict[str, object]:
    points = orient_counterclockwise(points)
    upper_raw, lower_raw, _ = split_surfaces(points)
    upper = resample_open_curve(upper_raw, upper_count)
    lower = resample_open_curve(lower_raw, lower_count)

    # Share the leading-edge point between both splines. The two trailing-edge
    # endpoints remain distinct and are joined by a short transfinite line.
    upper_ids = [writer.add_point(value, tangential_size) for value in upper]
    lower_ids = [upper_ids[-1]] + [
        writer.add_point(value, tangential_size) for value in lower[1:]
    ]
    upper_curve = writer.add_spline(upper_ids)
    lower_curve = writer.add_spline(lower_ids)
    trailing_curve = writer.add_line(lower_ids[-1], upper_ids[0])
    loop = writer.add_loop([upper_curve, lower_curve, trailing_curve])

    writer.emit(f"Transfinite Curve {{{upper_curve}}} = {upper_count};")
    writer.emit(f"Transfinite Curve {{{lower_curve}}} = {lower_count};")
    writer.emit(f"Transfinite Curve {{{trailing_curve}}} = {trailing_edge_count};")
    return {
        "curves": [upper_curve, lower_curve, trailing_curve],
        "loop": loop,
        "upper_nodes": upper_count,
        "lower_nodes": lower_count,
        "trailing_edge_nodes": trailing_edge_count,
        "control_points": len(upper_ids) + len(lower_ids) - 1,
    }


def generate(config: dict, main: np.ndarray, flap: np.ndarray) -> tuple[str, dict]:
    domain = config["domain"]
    counts = config["surface_nodes"]
    layer = config["boundary_layer"]
    core = config["core"]

    clearance = minimum_polyline_distance(main, flap)
    requested_layer_thickness = float(layer["thickness_m"])
    if 2.0 * requested_layer_thickness >= 0.90 * clearance:
        raise ValueError(
            "Boundary-layer bands would consume the element gap: "
            f"2*thickness={2.0 * requested_layer_thickness:.6g} m, "
            f"clearance={clearance:.6g} m"
        )

    writer = GeoWriter()
    writer.emit('// Generated by mesh/structured/generate_geo.py')
    writer.emit('SetFactory("Built-in");')
    writer.emit("Geometry.Tolerance = 1e-12;")
    writer.emit("Mesh.MshFileVersion = 2.2;")
    writer.emit("Mesh.Binary = 0;")
    # Gmsh 4.12's dedicated frontal-quad algorithm (8) segfaults on a plane
    # surface containing two spline holes. Frontal-Delaunay (6) followed by
    # Blossom recombination is stable for this topology and still produces a
    # complete all-quad surface (the trial validator enforces zero leftovers).
    writer.emit("Mesh.Algorithm = 6;")
    writer.emit("Mesh.RecombinationAlgorithm = 1;")
    writer.emit("Mesh.RecombineAll = 1;")
    writer.emit("Mesh.Optimize = 1;")
    writer.emit("Mesh.OptimizeNetgen = 1;")
    writer.emit(f"Mesh.BoundaryLayerFanElements = {int(layer['fan_elements'])};")
    writer.emit()

    far_size = float(core["farfield_size_m"])
    corners = [
        np.array([domain["xmin_m"], domain["ymin_m"]]),
        np.array([domain["xmax_m"], domain["ymin_m"]]),
        np.array([domain["xmax_m"], domain["ymax_m"]]),
        np.array([domain["xmin_m"], domain["ymax_m"]]),
    ]
    corner_ids = [writer.add_point(value, far_size) for value in corners]
    outer_curves = [
        writer.add_line(corner_ids[0], corner_ids[1]),
        writer.add_line(corner_ids[1], corner_ids[2]),
        writer.add_line(corner_ids[2], corner_ids[3]),
        writer.add_line(corner_ids[3], corner_ids[0]),
    ]
    outer_loop = writer.add_loop(outer_curves)

    main_data = add_airfoil(
        writer,
        main,
        int(counts["main_upper"]),
        int(counts["main_lower"]),
        int(counts["trailing_edge"]),
        float(core["near_body_size_m"]),
    )
    flap_data = add_airfoil(
        writer,
        flap,
        int(counts["flap_upper"]),
        int(counts["flap_lower"]),
        int(counts["trailing_edge"]),
        float(core["near_body_size_m"]),
    )
    fluid_surface = writer.add_plane_surface(
        [outer_loop, int(main_data["loop"]), int(flap_data["loop"])]
    )

    wall_curves = [*main_data["curves"], *flap_data["curves"]]
    wall_list = ", ".join(str(value) for value in wall_curves)
    writer.emit()
    writer.emit("// Conformal quadrilateral wall-normal bands.")
    writer.emit("Field[1] = BoundaryLayer;")
    writer.emit(f"Field[1].EdgesList = {{{wall_list}}};")
    writer.emit(f"Field[1].hwall_n = {float(layer['first_height_m']):.16e};")
    writer.emit(f"Field[1].ratio = {float(layer['growth_ratio']):.16e};")
    writer.emit(f"Field[1].thickness = {requested_layer_thickness:.16e};")
    writer.emit("Field[1].Quads = 1;")
    writer.emit("BoundaryLayer Field = 1;")

    writer.emit()
    writer.emit("// Smooth body-distance refinement and a resolved merged wake.")
    writer.emit("Field[2] = Distance;")
    writer.emit(f"Field[2].EdgesList = {{{wall_list}}};")
    writer.emit("Field[2].NNodesByEdge = 200;")
    writer.emit("Field[3] = Threshold;")
    writer.emit("Field[3].IField = 2;")
    writer.emit(f"Field[3].LcMin = {float(core['near_body_size_m']):.16e};")
    writer.emit(f"Field[3].LcMax = {far_size:.16e};")
    writer.emit(f"Field[3].DistMin = {float(core['near_distance_m']):.16e};")
    writer.emit(f"Field[3].DistMax = {float(core['far_distance_m']):.16e};")
    writer.emit("Field[3].StopAtDistMax = 1;")
    writer.emit("Field[4] = Box;")
    writer.emit(f"Field[4].VIn = {float(core['wake_size_m']):.16e};")
    writer.emit(f"Field[4].VOut = {far_size:.16e};")
    writer.emit(f"Field[4].XMin = {float(core['wake_xmin_m']):.16e};")
    writer.emit(f"Field[4].XMax = {float(core['wake_xmax_m']):.16e};")
    writer.emit(f"Field[4].YMin = {float(core['wake_ymin_m']):.16e};")
    writer.emit(f"Field[4].YMax = {float(core['wake_ymax_m']):.16e};")
    writer.emit("Field[4].Thickness = 0.25;")
    writer.emit("Field[5] = Min;")
    writer.emit("Field[5].FieldsList = {3, 4};")
    writer.emit("Background Field = 5;")

    writer.emit()
    writer.emit(f"Recombine Surface {{{fluid_surface}}};")
    writer.emit(
        f"extruded[] = Extrude {{0, 0, {float(domain['span_m']):.16e}}} "
        f"{{ Surface{{{fluid_surface}}}; Layers{{1}}; Recombine; }};"
    )
    writer.emit('Physical Volume("fluid") = {extruded[1]};')
    writer.emit(f'Physical Surface("front") = {{{fluid_surface}}};')
    writer.emit('Physical Surface("back") = {extruded[0]};')
    # Extrude returns top, volume, then one lateral surface for every curve in
    # the plane-surface boundary: four farfield, three main, three flap.
    writer.emit('Physical Surface("inout") = {extruded[2], extruded[3], extruded[4], extruded[5]};')
    writer.emit('Physical Surface("main") = {extruded[6], extruded[7], extruded[8]};')
    writer.emit('Physical Surface("flap") = {extruded[9], extruded[10], extruded[11]};')

    metadata = {
        "generator": "gmsh_conformal_structured_layer_v1",
        "fixed_surface_topology": True,
        "main": main_data,
        "flap": flap_data,
        "minimum_element_clearance_m": clearance,
        "boundary_layer_total_consumption_fraction": (
            2.0 * requested_layer_thickness / clearance
        ),
        "config": config,
    }
    return "\n".join(writer.lines) + "\n", metadata


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--main", type=Path, required=True)
    parser.add_argument("--flap", type=Path, required=True)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--metadata", type=Path, required=True)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    config = json.loads(args.config.read_text(encoding="utf-8"))
    geo, metadata = generate(config, load_profile(args.main), load_profile(args.flap))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(geo, encoding="utf-8")
    args.metadata.write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(metadata, indent=2))


if __name__ == "__main__":
    main()
