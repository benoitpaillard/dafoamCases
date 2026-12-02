#!/usr/bin/env python3
"""Generate the deterministic coarse topology used by the multi-block grid.

The seed mesh is triangular only as a topology construction aid.  Its
triangles are never passed to OpenFOAM: ``build_multiblock_geo.py`` converts
each seed triangle into three explicit four-sided transfinite blocks.
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

import numpy as np


def load_profile(path: Path) -> np.ndarray:
    points = np.loadtxt(path, skiprows=1, dtype=float)[:, :2]
    if len(points) < 20 or not np.all(np.isfinite(points)):
        raise ValueError(f"invalid airfoil profile: {path}")
    if np.linalg.norm(points[0] - points[-1]) < 1.0e-12:
        points = points[:-1]
    area = 0.5 * np.sum(
        points[:, 0] * np.roll(points[:, 1], -1)
        - np.roll(points[:, 0], -1) * points[:, 1]
    )
    return points if area > 0.0 else points[::-1].copy()


def resample_open(points: np.ndarray, count: int) -> np.ndarray:
    length = np.linalg.norm(np.diff(points, axis=0), axis=1)
    cumulative = np.concatenate(([0.0], np.cumsum(length)))
    if cumulative[-1] <= 0.0:
        raise ValueError("cannot resample a zero-length curve")
    target = np.linspace(0.0, cumulative[-1], count)
    return np.column_stack(
        (
            np.interp(target, cumulative, points[:, 0]),
            np.interp(target, cumulative, points[:, 1]),
        )
    )


def split_profile(points: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    te_mid = 0.5 * (points[0] + points[-1])
    le_index = int(np.argmax(np.linalg.norm(points - te_mid, axis=1)))
    if le_index < 4 or le_index > len(points) - 5:
        raise ValueError("could not identify the airfoil leading edge")
    return points[: le_index + 1], points[le_index:]


def offset_loop(vertices: np.ndarray, distance: float) -> np.ndarray:
    result = np.empty_like(vertices)
    count = len(vertices)
    for index in range(count):
        previous = vertices[index] - vertices[(index - 1) % count]
        following = vertices[(index + 1) % count] - vertices[index]
        previous /= np.linalg.norm(previous)
        following /= np.linalg.norm(following)
        normal_previous = np.array([previous[1], -previous[0]])
        normal_following = np.array([following[1], -following[0]])
        bisector = normal_previous + normal_following
        magnitude = np.linalg.norm(bisector)
        if magnitude < 1.0e-10:
            bisector = normal_previous
        else:
            bisector /= magnitude
        projection = float(np.dot(bisector, normal_previous))
        miter = distance / max(projection, 0.5)
        result[index] = vertices[index] + min(miter, 2.0 * distance) * bisector
    return result


def orientation(a: np.ndarray, b: np.ndarray, c: np.ndarray) -> float:
    first = b - a
    second = c - a
    return float(first[0] * second[1] - first[1] * second[0])


def strict_segment_intersection(
    a: np.ndarray, b: np.ndarray, c: np.ndarray, d: np.ndarray
) -> bool:
    scale = max(
        np.linalg.norm(b - a), np.linalg.norm(d - c), np.linalg.norm(c - a), 1.0
    )
    tolerance = 1.0e-12 * scale
    first = orientation(a, b, c)
    second = orientation(a, b, d)
    third = orientation(c, d, a)
    fourth = orientation(c, d, b)
    return (
        first * second < -tolerance * tolerance
        and third * fourth < -tolerance * tolerance
    )


def validate_simple_loop(points: np.ndarray, name: str) -> None:
    area = 0.5 * np.sum(
        points[:, 0] * np.roll(points[:, 1], -1)
        - np.roll(points[:, 0], -1) * points[:, 1]
    )
    if area <= 0.0:
        raise ValueError(f"{name} is not counter-clockwise")
    count = len(points)
    for first in range(count):
        a = points[first]
        b = points[(first + 1) % count]
        for second in range(first + 2, count):
            if first == 0 and second == count - 1:
                continue
            c = points[second]
            d = points[(second + 1) % count]
            if strict_segment_intersection(a, b, c, d):
                raise ValueError(
                    f"{name} self-intersects between segments {first} and {second}"
                )


def loops_intersect(first: np.ndarray, second: np.ndarray) -> bool:
    for index in range(len(first)):
        a = first[index]
        b = first[(index + 1) % len(first)]
        for other in range(len(second)):
            c = second[other]
            d = second[(other + 1) % len(second)]
            if strict_segment_intersection(a, b, c, d):
                return True
    return False


def build_wall_macros(
    points: np.ndarray,
    upper_segments: int,
    lower_segments: int,
    support_per_half: int,
) -> dict[str, object]:
    upper, lower = split_profile(points)
    upper_dense = resample_open(upper, upper_segments * 2 * support_per_half + 1)
    lower_dense = resample_open(lower, lower_segments * 2 * support_per_half + 1)

    vertices = [
        upper_dense[index * 2 * support_per_half]
        for index in range(upper_segments + 1)
    ]
    vertices.extend(
        lower_dense[index * 2 * support_per_half]
        for index in range(1, lower_segments + 1)
    )

    half_support: list[list[list[float]]] = []
    midpoint: list[np.ndarray] = []
    for dense, segment_count in (
        (upper_dense, upper_segments),
        (lower_dense, lower_segments),
    ):
        for segment in range(segment_count):
            start = segment * 2 * support_per_half
            middle = start + support_per_half
            end = middle + support_per_half
            half_support.append(dense[start : middle + 1].tolist())
            half_support.append(dense[middle : end + 1].tolist())
            midpoint.append(dense[middle])

    trailing_midpoint = 0.5 * (vertices[-1] + vertices[0])
    half_support.append(np.linspace(vertices[-1], trailing_midpoint, support_per_half + 1).tolist())
    half_support.append(np.linspace(trailing_midpoint, vertices[0], support_per_half + 1).tolist())
    midpoint.append(trailing_midpoint)

    vertex_array = np.asarray(vertices)
    validate_simple_loop(vertex_array, "wall macro loop")
    return {
        "vertices": vertex_array.tolist(),
        "midpoints": np.asarray(midpoint).tolist(),
        "half_support": half_support,
        "macro_segments": len(vertices),
    }


def build_wake(
    envelope: np.ndarray,
    segment_count: int,
    xmax: float,
    final_half_height: float,
    clustering: float,
) -> dict[str, object]:
    upper_start = envelope[0]
    lower_start = envelope[-1]
    start_x = max(float(upper_start[0]), float(lower_start[0]))
    if xmax <= start_x:
        raise ValueError("wake endpoint must be downstream of the envelope")
    center_y = 0.5 * float(upper_start[1] + lower_start[1])
    initial_half_height = 0.5 * float(upper_start[1] - lower_start[1])
    if initial_half_height <= 0.0:
        raise ValueError("wake upstream cross-section is inverted")

    parameter = np.linspace(0.0, 1.0, segment_count + 1)
    if abs(clustering) > 1.0e-12:
        parameter = np.expm1(clustering * parameter) / math.expm1(clustering)
    x = start_x + (xmax - start_x) * parameter
    half_height = initial_half_height + (final_half_height - initial_half_height) * parameter
    lower = np.column_stack((x, center_y - half_height))
    upper = np.column_stack((x, center_y + half_height))
    lower[0] = lower_start
    upper[0] = upper_start
    return {"lower": lower.tolist(), "upper": upper.tolist()}


def combined_core_boundary(envelope: np.ndarray, wake: dict[str, object]) -> np.ndarray:
    lower = np.asarray(wake["lower"], dtype=float)
    upper = np.asarray(wake["upper"], dtype=float)
    points = list(envelope)
    points.extend(lower[1:])
    points.append(upper[-1])
    points.extend(upper[-2:0:-1])
    result = np.asarray(points)
    validate_simple_loop(result, "combined envelope/wake boundary")
    return result


def join_regions_with_slot(
    main_region: dict[str, object],
    flap_region: dict[str, object],
    main_lower_segments: int,
    main_wake_segments: int,
    flap_upper_segments: int,
) -> tuple[np.ndarray, dict[str, object]]:
    main_envelope = np.asarray(main_region["envelope_vertices"], dtype=float)
    flap_envelope = np.asarray(flap_region["envelope_vertices"], dtype=float)
    main_upper_segments = int(main_region["upper_macro_segments"])
    available_main_lower = int(main_region["lower_macro_segments"])
    available_flap_upper = int(flap_region["upper_macro_segments"])
    if not (1 <= main_lower_segments < available_main_lower):
        raise ValueError("invalid number of main lower-surface slot segments")
    if not (1 <= flap_upper_segments < available_flap_upper):
        raise ValueError("invalid number of flap upper-surface slot segments")
    main_wake = np.asarray(main_region["wake"]["lower"], dtype=float)
    if not (1 <= main_wake_segments < len(main_wake) - 1):
        raise ValueError("invalid number of main-wake slot segments")

    main_envelope_end = main_upper_segments + available_main_lower
    main_envelope_start = main_envelope_end - main_lower_segments
    flap_start = available_flap_upper
    flap_end = flap_start - flap_upper_segments
    main_envelope_indices = list(range(main_envelope_start, main_envelope_end + 1))
    flap_indices = list(range(flap_start, flap_end - 1, -1))
    main_slot_boundary = np.vstack(
        (main_envelope[main_envelope_indices], main_wake[1 : main_wake_segments + 1])
    )
    flap_slot_boundary = flap_envelope[flap_indices]

    main_boundary = np.asarray(main_region["core_boundary_vertices"], dtype=float)
    flap_boundary = np.asarray(flap_region["core_boundary_vertices"], dtype=float)
    combined = np.vstack(
        (
            main_boundary[: main_envelope_start + 1],
            flap_boundary[flap_start:],
            flap_boundary[: flap_end + 1],
            main_boundary[main_envelope_end + main_wake_segments :],
        )
    )
    validate_simple_loop(combined, "combined two-element/slot core boundary")
    slot = {
        "main_lower_macro_segments": main_lower_segments,
        "main_wake_macro_segments": main_wake_segments,
        "flap_upper_macro_segments": flap_upper_segments,
        "main_envelope_vertex_indices": main_envelope_indices,
        "flap_envelope_vertex_indices": flap_indices,
        "main_internal_envelope_edges": main_envelope_indices[:-1],
        "flap_internal_envelope_edges": sorted(flap_indices[1:]),
        "main_boundary_vertices": main_slot_boundary.tolist(),
        "flap_boundary_vertices": flap_slot_boundary.tolist(),
    }
    slot_boundary = np.vstack((main_slot_boundary, flap_slot_boundary[::-1]))
    area = 0.5 * np.sum(
        slot_boundary[:, 0] * np.roll(slot_boundary[:, 1], -1)
        - np.roll(slot_boundary[:, 0], -1) * slot_boundary[:, 1]
    )
    if area < 0.0:
        slot_boundary = slot_boundary[::-1].copy()
    validate_simple_loop(slot_boundary, "dedicated slot seed boundary")
    slot["seed_boundary_vertices"] = slot_boundary.tolist()
    main_region["internal_envelope_edges"] = main_envelope_indices[:-1]
    flap_region["internal_envelope_edges"] = sorted(flap_indices[1:])
    return combined, slot


class GeoWriter:
    def __init__(self) -> None:
        self.lines: list[str] = []
        self.point_id = 0
        self.curve_id = 0
        self.loop_id = 0
        self.coordinate_points: dict[tuple[float, float], int] = {}
        self.curves: dict[tuple[int, int], tuple[int, int]] = {}

    def emit(self, line: str = "") -> None:
        self.lines.append(line)

    def point(self, xy: np.ndarray, size: float) -> int:
        key = (round(float(xy[0]), 12), round(float(xy[1]), 12))
        if key in self.coordinate_points:
            return self.coordinate_points[key]
        self.point_id += 1
        self.emit(
            f"Point({self.point_id}) = {{{xy[0]:.16e}, {xy[1]:.16e}, 0, {size:.16e}}};"
        )
        self.coordinate_points[key] = self.point_id
        return self.point_id

    def line(self, start: int, end: int) -> int:
        key = (min(start, end), max(start, end))
        if key in self.curves:
            curve, stored_start = self.curves[key]
            return curve if stored_start == start else -curve
        self.curve_id += 1
        self.emit(f"Line({self.curve_id}) = {{{start}, {end}}};")
        self.curves[key] = (self.curve_id, start)
        return self.curve_id

    def loop(self, points: np.ndarray, size: float, fixed_edges: bool) -> tuple[int, list[int]]:
        point_ids = [self.point(point, size) for point in points]
        curves: list[int] = []
        for index, start in enumerate(point_ids):
            end = point_ids[(index + 1) % len(point_ids)]
            curve = self.line(start, end)
            if fixed_edges:
                self.emit(f"Transfinite Curve {{{abs(curve)}}} = 2;")
            curves.append(curve)
        self.loop_id += 1
        self.emit(
            f"Curve Loop({self.loop_id}) = {{{', '.join(map(str, curves))}}};"
        )
        return self.loop_id, curves


def build_local_region(
    name: str,
    points: np.ndarray,
    upper_segments: int,
    lower_segments: int,
    support_per_half: int,
    offset: float,
    wake_segments: int,
    wake_xmax: float,
    wake_half_height: float,
    wake_clustering: float,
) -> tuple[dict[str, object], np.ndarray]:
    wall = build_wall_macros(
        points, upper_segments, lower_segments, support_per_half
    )
    wall_vertices = np.asarray(wall["vertices"], dtype=float)
    envelope = offset_loop(wall_vertices, offset)
    validate_simple_loop(envelope, f"{name} envelope")
    wake = build_wake(
        envelope,
        wake_segments,
        wake_xmax,
        wake_half_height,
        wake_clustering,
    )
    core_boundary = combined_core_boundary(envelope, wake)
    return (
        {
            "name": name,
            "wall": wall,
            "envelope_vertices": envelope.tolist(),
            "wake": wake,
            "core_boundary_vertices": core_boundary.tolist(),
            "trailing_edge_macro_index": len(envelope) - 1,
            "upper_macro_segments": upper_segments,
            "lower_macro_segments": lower_segments,
            "internal_envelope_edges": [],
        },
        core_boundary,
    )


def generate(config: dict, main: np.ndarray, flap: np.ndarray) -> tuple[str, dict]:
    settings = config["multiblock"]
    domain = config["domain"]
    support = int(settings["wall_curve_support_points_per_half"])
    offset = float(settings["envelope_offset_m"])
    wake_segments = int(settings["wake_macro_segments"])
    wake_xmax = float(settings["wake_xmax_m"])
    clustering = float(settings["wake_streamwise_clustering"])

    main_region, main_boundary = build_local_region(
        "main",
        main,
        int(settings["main_upper_macro_segments"]),
        int(settings["main_lower_macro_segments"]),
        support,
        offset,
        wake_segments,
        wake_xmax,
        float(settings["main_wake_final_half_height_m"]),
        clustering,
    )
    flap_region, flap_boundary = build_local_region(
        "flap",
        flap,
        int(settings["flap_upper_macro_segments"]),
        int(settings["flap_lower_macro_segments"]),
        support,
        offset,
        wake_segments,
        wake_xmax,
        float(settings["flap_wake_final_half_height_m"]),
        clustering,
    )
    if loops_intersect(main_boundary, flap_boundary):
        raise ValueError("main and flap multi-block envelopes/wakes intersect")
    combined_boundary, slot = join_regions_with_slot(
        main_region,
        flap_region,
        int(settings["slot_main_lower_macro_segments"]),
        int(settings["slot_main_wake_macro_segments"]),
        int(settings["slot_flap_upper_macro_segments"]),
    )

    outer = np.asarray(
        [
            [domain["xmin_m"], domain["ymin_m"]],
            [domain["xmax_m"], domain["ymin_m"]],
            [domain["xmax_m"], domain["ymax_m"]],
            [domain["xmin_m"], domain["ymax_m"]],
        ],
        dtype=float,
    )
    writer = GeoWriter()
    writer.emit("// Coarse deterministic topology seed for a true transfinite multi-block mesh")
    writer.emit('SetFactory("Built-in");')
    writer.emit("Geometry.Tolerance = 1e-12;")
    writer.emit("Mesh.MshFileVersion = 2.2;")
    writer.emit("Mesh.Binary = 0;")
    writer.emit("Mesh.Algorithm = 6;")
    writer.emit("Mesh.Optimize = 1;")
    writer.emit("Mesh.CharacteristicLengthExtendFromBoundary = 0;")

    seed_near_size = float(settings["seed_near_size_m"])
    seed_wake_size = float(settings["seed_wake_size_m"])
    seed_far_size = float(settings["seed_farfield_size_m"])
    outer_loop, outer_curves = writer.loop(outer, seed_far_size, fixed_edges=False)
    element_loop, element_curves = writer.loop(
        combined_boundary, seed_near_size, fixed_edges=True
    )
    slot_loop, slot_curves = writer.loop(
        np.asarray(slot["seed_boundary_vertices"], dtype=float),
        0.5 * seed_near_size,
        fixed_edges=True,
    )
    writer.emit(f"Plane Surface(1) = {{{outer_loop}, {element_loop}}};")
    writer.emit(f"Plane Surface(2) = {{{slot_loop}}};")
    writer.emit(f'Physical Curve("inoutSeed") = {{{", ".join(map(str, map(abs, outer_curves)))}}};')
    writer.emit(f'Physical Curve("elementCoreBoundary") = {{{", ".join(map(str, map(abs, element_curves)))}}};')
    writer.emit(f'Physical Curve("slotSeedBoundary") = {{{", ".join(map(str, map(abs, slot_curves)))}}};')
    writer.emit('Physical Surface("coreSeed") = {1};')
    writer.emit('Physical Surface("slotSeed") = {2};')
    all_near_curves = [abs(curve) for curve in element_curves]
    writer.emit("Field[1] = Distance;")
    writer.emit(f"Field[1].EdgesList = {{{', '.join(map(str, all_near_curves))}}};")
    writer.emit("Field[1].NNodesByEdge = 200;")
    writer.emit("Field[2] = Threshold;")
    writer.emit("Field[2].IField = 1;")
    writer.emit(f"Field[2].LcMin = {seed_near_size:.16e};")
    writer.emit(f"Field[2].LcMax = {seed_far_size:.16e};")
    writer.emit(f"Field[2].DistMin = {float(settings['seed_near_distance_m']):.16e};")
    writer.emit(f"Field[2].DistMax = {float(settings['seed_far_distance_m']):.16e};")
    writer.emit("Field[2].StopAtDistMax = 1;")
    writer.emit("Field[3] = Box;")
    writer.emit(f"Field[3].VIn = {seed_wake_size:.16e};")
    writer.emit(f"Field[3].VOut = {seed_far_size:.16e};")
    writer.emit(f"Field[3].XMin = {float(config['core']['wake_xmin_m']):.16e};")
    writer.emit(f"Field[3].XMax = {wake_xmax:.16e};")
    writer.emit(f"Field[3].YMin = {float(config['core']['wake_ymin_m']):.16e};")
    writer.emit(f"Field[3].YMax = {float(config['core']['wake_ymax_m']):.16e};")
    writer.emit("Field[3].Thickness = 0.25;")
    writer.emit("Field[4] = Min;")
    writer.emit("Field[4].FieldsList = {2, 3};")
    writer.emit("Background Field = 4;")

    metadata = {
        "schema_version": 1,
        "generator": "explicit_transfinite_multiblock_v1",
        "seed_is_final_mesh": False,
        "local_regions": {"main": main_region, "flap": flap_region},
        "slot": slot,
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
    args.output.write_text(geo, encoding="utf-8")
    args.metadata.write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
    print(
        json.dumps(
            {
                "generator": metadata["generator"],
                "main_macro_segments": metadata["local_regions"]["main"]["wall"]["macro_segments"],
                "flap_macro_segments": metadata["local_regions"]["flap"]["wall"]["macro_segments"],
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
