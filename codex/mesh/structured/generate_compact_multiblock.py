#!/usr/bin/env python3
"""Generate a compact, airfoil-fitted, conformal transfinite multi-block mesh.

The domain is split by one shared curve passing through the slot and between
the two wakes.  Each side is a star-shaped annulus: the airfoil wall is joined
to a small normal-offset envelope (the O-grid), then to the main/flap side of
the shared near-field boundary.  A final annulus joins the near field to a
homothetic rectangular far field.  There is no triangular seed and no
triangle-to-quad block proliferation.
"""

from __future__ import annotations

import argparse
import json
import math
from dataclasses import dataclass
from pathlib import Path

import numpy as np


def cross(first: np.ndarray, second: np.ndarray) -> float:
    return float(first[0] * second[1] - first[1] * second[0])


def coordinate_key(point: np.ndarray) -> tuple[float, float]:
    return round(float(point[0]), 11), round(float(point[1]), 11)


def polygon_area(points: np.ndarray) -> float:
    return 0.5 * float(
        np.sum(
            points[:, 0] * np.roll(points[:, 1], -1)
            - np.roll(points[:, 0], -1) * points[:, 1]
        )
    )


def polygon_centroid(points: np.ndarray) -> np.ndarray:
    following = np.roll(points, -1, axis=0)
    products = points[:, 0] * following[:, 1] - following[:, 0] * points[:, 1]
    area = 0.5 * float(np.sum(products))
    if abs(area) < 1.0e-14:
        raise ValueError("cannot calculate the centroid of a zero-area polygon")
    return np.sum((points + following) * products[:, None], axis=0) / (6.0 * area)


def load_profile(path: Path) -> np.ndarray:
    points = np.loadtxt(path, skiprows=1, dtype=float)[:, :2]
    if len(points) < 40 or not np.all(np.isfinite(points)):
        raise ValueError(f"invalid airfoil profile: {path}")
    if np.linalg.norm(points[0] - points[-1]) < 1.0e-12:
        points = points[:-1]
    if polygon_area(points) < 0.0:
        points = points[::-1].copy()
    return points


def segment_intersection(
    first_start: np.ndarray,
    first_end: np.ndarray,
    second_start: np.ndarray,
    second_end: np.ndarray,
) -> bool:
    tolerance = 1.0e-12
    first = first_end - first_start
    second = second_end - second_start
    denominator = cross(first, second)
    if abs(denominator) < tolerance:
        return False
    delta = second_start - first_start
    parameter_first = cross(delta, second) / denominator
    parameter_second = cross(delta, first) / denominator
    return (
        tolerance < parameter_first < 1.0 - tolerance
        and tolerance < parameter_second < 1.0 - tolerance
    )


def validate_simple_loop(points: np.ndarray, name: str) -> None:
    if polygon_area(points) <= 0.0:
        raise ValueError(f"{name} must be counter-clockwise")
    for first in range(len(points)):
        a = points[first]
        b = points[(first + 1) % len(points)]
        for second in range(first + 2, len(points)):
            if first == 0 and second == len(points) - 1:
                continue
            c = points[second]
            d = points[(second + 1) % len(points)]
            if segment_intersection(a, b, c, d):
                raise ValueError(
                    f"{name} self-intersects between edges {first} and {second}"
                )


def point_in_polygon(point: np.ndarray, polygon: np.ndarray) -> bool:
    inside = False
    x, y = point
    following = np.roll(polygon, -1, axis=0)
    for first, second in zip(polygon, following):
        if (first[1] > y) == (second[1] > y):
            continue
        crossing = first[0] + (y - first[1]) * (second[0] - first[0]) / (
            second[1] - first[1]
        )
        if crossing > x:
            inside = not inside
    return inside


@dataclass(frozen=True)
class BoundaryHit:
    edge: int
    fraction: float
    point: np.ndarray

    @property
    def parameter(self) -> float:
        return self.edge + self.fraction


def ray_hit(polygon: np.ndarray, origin: np.ndarray, target: np.ndarray) -> BoundaryHit:
    direction = target - origin
    magnitude = float(np.linalg.norm(direction))
    if magnitude <= 0.0:
        raise ValueError("ray target equals its origin")
    direction /= magnitude
    hits: list[tuple[float, BoundaryHit]] = []
    for edge, start in enumerate(polygon):
        end = polygon[(edge + 1) % len(polygon)]
        tangent = end - start
        denominator = cross(direction, tangent)
        if abs(denominator) < 1.0e-13:
            continue
        delta = start - origin
        ray_parameter = cross(delta, tangent) / denominator
        edge_parameter = cross(delta, direction) / denominator
        if ray_parameter >= -1.0e-11 and -1.0e-11 <= edge_parameter <= 1.0 + 1.0e-11:
            clipped = min(max(edge_parameter, 0.0), 1.0)
            hits.append(
                (
                    ray_parameter,
                    BoundaryHit(
                        edge,
                        clipped,
                        start + clipped * tangent,
                    ),
                )
            )
    if not hits:
        raise ValueError("ray does not intersect polygon boundary")
    return min(hits, key=lambda item: item[0])[1]


def boundary_point(polygon: np.ndarray, parameter: float) -> np.ndarray:
    edge_floor = math.floor(parameter)
    edge = edge_floor % len(polygon)
    fraction = parameter - edge_floor
    return polygon[edge] + fraction * (polygon[(edge + 1) % len(polygon)] - polygon[edge])


def boundary_support(
    polygon: np.ndarray, start_parameter: float, end_parameter: float
) -> np.ndarray:
    if end_parameter <= start_parameter:
        end_parameter += len(polygon)
    parameters = [start_parameter]
    first_integer = math.floor(start_parameter) + 1
    last_integer = math.ceil(end_parameter)
    parameters.extend(
        float(value)
        for value in range(first_integer, last_integer)
        if start_parameter + 1.0e-10 < value < end_parameter - 1.0e-10
    )
    parameters.append(end_parameter)
    return np.asarray([boundary_point(polygon, value) for value in parameters])


def profile_ray_hit(
    profile: np.ndarray, origin: np.ndarray, target: np.ndarray
) -> tuple[float, np.ndarray]:
    hit = ray_hit(profile, origin, target)
    return hit.parameter, hit.point


def cumulative_lengths(points: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    following = np.roll(points, -1, axis=0)
    segment_lengths = np.linalg.norm(following - points, axis=1)
    cumulative = np.concatenate(([0.0], np.cumsum(segment_lengths)))
    return cumulative, segment_lengths


def profile_arclength(
    parameter: float, cumulative: np.ndarray, lengths: np.ndarray
) -> float:
    edge_floor = math.floor(parameter)
    turns, edge = divmod(edge_floor, len(lengths))
    fraction = parameter - edge_floor
    return turns * cumulative[-1] + cumulative[edge] + fraction * lengths[edge]


def point_at_arclength(
    profile: np.ndarray,
    cumulative: np.ndarray,
    length: float,
) -> np.ndarray:
    perimeter = cumulative[-1]
    length %= perimeter
    edge = min(int(np.searchsorted(cumulative, length, side="right") - 1), len(profile) - 1)
    local = (length - cumulative[edge]) / (cumulative[edge + 1] - cumulative[edge])
    return profile[edge] + local * (profile[(edge + 1) % len(profile)] - profile[edge])


def resample_profile_arc(
    profile: np.ndarray,
    cumulative: np.ndarray,
    lengths: np.ndarray,
    start_parameter: float,
    end_parameter: float,
    count: int,
) -> np.ndarray:
    start_length = profile_arclength(start_parameter, cumulative, lengths)
    end_length = profile_arclength(end_parameter, cumulative, lengths)
    if end_length <= start_length:
        end_length += cumulative[-1]
    return np.asarray(
        [
            point_at_arclength(profile, cumulative, value)
            for value in np.linspace(start_length, end_length, count)
        ]
    )


def parameter_at_arclength(
    cumulative: np.ndarray, lengths: np.ndarray, arclength: float
) -> float:
    arclength = min(max(arclength, 0.0), cumulative[-1])
    edge = min(
        int(np.searchsorted(cumulative, arclength, side="right") - 1),
        len(lengths) - 1,
    )
    fraction = (arclength - cumulative[edge]) / lengths[edge]
    return edge + fraction


def offset_loop(vertices: np.ndarray, distance: float) -> np.ndarray:
    result = np.empty_like(vertices)
    for index in range(len(vertices)):
        incoming = vertices[index] - vertices[(index - 1) % len(vertices)]
        outgoing = vertices[(index + 1) % len(vertices)] - vertices[index]
        incoming /= np.linalg.norm(incoming)
        outgoing /= np.linalg.norm(outgoing)
        normal_incoming = np.asarray([incoming[1], -incoming[0]])
        normal_outgoing = np.asarray([outgoing[1], -outgoing[0]])
        bisector = normal_incoming + normal_outgoing
        magnitude = float(np.linalg.norm(bisector))
        bisector = normal_incoming if magnitude < 1.0e-12 else bisector / magnitude
        projection = max(float(np.dot(bisector, normal_incoming)), 0.5)
        result[index] = vertices[index] + min(distance / projection, 2.0 * distance) * bisector
    return result


def path_parameter_on_polyline(point: np.ndarray, path: np.ndarray) -> float:
    cumulative = 0.0
    best: tuple[float, float] | None = None
    for index in range(len(path) - 1):
        segment = path[index + 1] - path[index]
        length = float(np.linalg.norm(segment))
        if length <= 0.0:
            continue
        fraction = float(np.dot(point - path[index], segment) / (length * length))
        clipped = min(max(fraction, 0.0), 1.0)
        projected = path[index] + clipped * segment
        distance = float(np.linalg.norm(point - projected))
        parameter = cumulative + clipped * length
        if best is None or distance < best[0]:
            best = (distance, parameter)
        cumulative += length
    if best is None or best[0] > 1.0e-7:
        raise ValueError(f"point {point.tolist()} is not on the shared separator")
    return best[1]


def polygon_parameter_for_point(point: np.ndarray, polygon: np.ndarray) -> float:
    best: tuple[float, float] | None = None
    for index, start in enumerate(polygon):
        end = polygon[(index + 1) % len(polygon)]
        segment = end - start
        length_squared = float(np.dot(segment, segment))
        fraction = float(np.dot(point - start, segment) / length_squared)
        clipped = min(max(fraction, 0.0), 1.0)
        distance = float(np.linalg.norm(point - (start + clipped * segment)))
        if best is None or distance < best[0]:
            best = (distance, index + clipped)
    if best is None or best[0] > 1.0e-7:
        raise ValueError(f"point {point.tolist()} is not on the partition polygon")
    return best[1]


def trailing_edge_split_points(
    profile: np.ndarray, partition: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    centroid = polygon_centroid(profile)
    raw = np.asarray([profile_ray_hit(profile, centroid, point)[0] for point in partition])
    decreases = np.where(np.diff(np.r_[raw, raw[0]]) < -0.5 * len(profile))[0]
    if len(decreases) != 1:
        raise ValueError(
            f"expected one trailing-edge parameter wrap, found {len(decreases)}"
        )
    edge = int(decreases[0])
    start = partition[edge]
    end = partition[(edge + 1) % len(partition)]
    return start + 0.45 * (end - start), start + 0.55 * (end - start)


def unique_sorted_points(
    candidates: list[tuple[np.ndarray, bool]],
    path: np.ndarray,
    minimum_spacing: float,
) -> list[np.ndarray]:
    mandatory = [(point, path_parameter_on_polyline(point, path)) for point, keep in candidates if keep]
    optional = [(point, path_parameter_on_polyline(point, path)) for point, keep in candidates if not keep]
    selected = list(mandatory)
    for point, parameter in sorted(optional, key=lambda item: item[1]):
        if all(abs(parameter - existing_parameter) >= minimum_spacing for _, existing_parameter in selected):
            selected.append((point, parameter))
    selected.sort(key=lambda item: item[1])
    deduplicated: list[np.ndarray] = []
    for point, _ in selected:
        if not deduplicated or np.linalg.norm(point - deduplicated[-1]) > 1.0e-9:
            deduplicated.append(point)
    return deduplicated


def unique_boundary_points(
    polygon: np.ndarray,
    mandatory_parameters: list[float],
    optional_hits: list[BoundaryHit],
    minimum_parameter_spacing: float,
) -> list[np.ndarray]:
    chosen = [(value % len(polygon), True) for value in mandatory_parameters]
    chosen.extend((hit.parameter % len(polygon), False) for hit in optional_hits)
    selected = [(value, required) for value, required in chosen if required]
    for value, _ in sorted((item for item in chosen if not item[1]), key=lambda item: item[0]):
        cyclic_distance = min(
            (
                min(abs(value - other), len(polygon) - abs(value - other))
                for other, _ in selected
            ),
            default=float("inf"),
        )
        if cyclic_distance >= minimum_parameter_spacing:
            selected.append((value, False))
    parameters = sorted({round(value, 12): value for value, _ in selected}.values())
    return [boundary_point(polygon, value) for value in parameters]


def allocate_cells(lengths: np.ndarray, target: int, minimum: int) -> list[int]:
    if target < minimum * len(lengths):
        target = minimum * len(lengths)
    raw = target * lengths / np.sum(lengths)
    cells = np.maximum(np.floor(raw).astype(int), minimum)
    while int(np.sum(cells)) < target:
        index = int(np.argmax(raw - cells))
        cells[index] += 1
    return cells.tolist()


class GeoWriter:
    def __init__(self) -> None:
        self.output: list[str] = []
        self.point_id = 0
        self.curve_id = 0
        self.loop_id = 0
        self.surface_id = 0
        self.points: dict[tuple[float, float], int] = {}
        self.point_coordinates: dict[int, np.ndarray] = {}
        self.curves: dict[tuple[int, int], tuple[int, int, int]] = {}
        self.curve_cells: dict[int, int] = {}
        self.surfaces: list[int] = []
        self.block_records: list[dict[str, object]] = []

    def emit(self, line: str = "") -> None:
        self.output.append(line)

    def point(self, coordinates: np.ndarray, *, reuse: bool = True) -> int:
        coordinates = np.asarray(coordinates, dtype=float)
        key = coordinate_key(coordinates)
        if reuse and key in self.points:
            return self.points[key]
        self.point_id += 1
        self.point_coordinates[self.point_id] = coordinates
        if reuse:
            self.points[key] = self.point_id
        self.emit(
            f"Point({self.point_id}) = "
            f"{{{coordinates[0]:.16e}, {coordinates[1]:.16e}, 0, 1.0}};"
        )
        return self.point_id

    def set_transfinite(
        self, curve: int, cells: int, progression: float | None = None
    ) -> None:
        curve = abs(curve)
        existing = self.curve_cells.get(curve)
        if existing is not None and existing != cells:
            raise ValueError(
                f"shared curve {curve} has incompatible cell counts {existing} and {cells}"
            )
        if existing is None:
            suffix = f" Using Progression {progression:.16e}" if progression else ""
            self.emit(f"Transfinite Curve {{{curve}}} = {cells + 1}{suffix};")
            self.curve_cells[curve] = cells

    def line(
        self,
        start: int,
        end: int,
        cells: int,
        progression: float | None = None,
    ) -> int:
        key = (min(start, end), max(start, end))
        if key in self.curves:
            curve, stored_start, stored_end = self.curves[key]
            self.set_transfinite(curve, cells)
            return curve if (stored_start, stored_end) == (start, end) else -curve
        self.curve_id += 1
        self.emit(f"Line({self.curve_id}) = {{{start}, {end}}};")
        self.curves[key] = (self.curve_id, start, end)
        self.set_transfinite(self.curve_id, cells, progression)
        return self.curve_id

    def spline(self, support: np.ndarray, cells: int) -> int:
        point_ids = [self.point(support[0])]
        point_ids.extend(self.point(point, reuse=False) for point in support[1:-1])
        point_ids.append(self.point(support[-1]))
        self.curve_id += 1
        self.emit(f"Spline({self.curve_id}) = {{{', '.join(map(str, point_ids))}}};")
        self.set_transfinite(self.curve_id, cells)
        return self.curve_id

    def surface(
        self,
        corners: list[int],
        curves: list[int],
        region: str,
    ) -> int:
        if len(corners) != 4 or len(curves) != 4:
            raise ValueError("every compact block must have exactly four sides")
        self.loop_id += 1
        self.surface_id += 1
        self.emit(f"Curve Loop({self.loop_id}) = {{{', '.join(map(str, curves))}}};")
        self.emit(f"Plane Surface({self.surface_id}) = {{{self.loop_id}}};")
        self.emit(
            f"Transfinite Surface {{{self.surface_id}}} = "
            f"{{{', '.join(map(str, corners))}}};"
        )
        self.emit(f"Recombine Surface {{{self.surface_id}}};")
        self.surfaces.append(self.surface_id)
        self.block_records.append(
            {
                "surface": self.surface_id,
                "region": region,
                "corners": [self.point_coordinates[tag].tolist() for tag in corners],
            }
        )
        return self.surface_id


@dataclass
class ElementTopology:
    name: str
    partition: np.ndarray
    wall_supports: list[np.ndarray]
    envelope_supports: list[np.ndarray]
    wall_cells: list[int]
    separator_edge_keys: dict[tuple[tuple[float, float], tuple[float, float]], int]


def canonical_edge(first: np.ndarray, second: np.ndarray) -> tuple[tuple[float, float], tuple[float, float]]:
    endpoints = sorted((coordinate_key(first), coordinate_key(second)))
    return endpoints[0], endpoints[1]


def construct_element_topology(
    name: str,
    profile: np.ndarray,
    partition: np.ndarray,
    separator: np.ndarray,
    wall_target_cells: int,
    wall_support_points: int,
    offset: float,
    _wake_lower: np.ndarray,
    _wake_upper: np.ndarray,
    forced_wall_parameters: dict[tuple[float, float], float],
) -> ElementTopology:
    validate_simple_loop(partition, f"{name} partition")
    if not all(point_in_polygon(point, partition) for point in profile[:: max(len(profile) // 40, 1)]):
        raise ValueError(f"{name} partition does not contain its airfoil")
    centroid = polygon_centroid(profile)
    hits = []
    for point in partition:
        forced = forced_wall_parameters.get(coordinate_key(point))
        if forced is None:
            hits.append(profile_ray_hit(profile, centroid, point))
        else:
            hits.append((forced, boundary_point(profile, forced)))
    parameters = [item[0] for item in hits]
    for index in range(1, len(parameters)):
        while parameters[index] <= parameters[index - 1] + 1.0e-10:
            parameters[index] += len(profile)
    if parameters[-1] - parameters[0] >= len(profile) - 1.0e-8:
        raise ValueError(f"{name} partition is not star-shaped around the airfoil centroid")

    cumulative, segment_lengths = cumulative_lengths(profile)
    wall_supports: list[np.ndarray] = []
    wall_lengths: list[float] = []
    for index, start in enumerate(parameters):
        end = parameters[(index + 1) % len(parameters)]
        if index == len(parameters) - 1:
            end += len(profile)
        support = resample_profile_arc(
            profile,
            cumulative,
            segment_lengths,
            start,
            end,
            wall_support_points,
        )
        wall_supports.append(support)
        wall_lengths.append(
            profile_arclength(end, cumulative, segment_lengths)
            - profile_arclength(start, cumulative, segment_lengths)
        )

    flattened = np.vstack([support[:-1] for support in wall_supports])
    offset_flattened = offset_loop(flattened, offset)
    envelope_supports: list[np.ndarray] = []
    cursor = 0
    for support in wall_supports:
        span = len(support) - 1
        indices = [(cursor + value) % len(offset_flattened) for value in range(span + 1)]
        envelope_supports.append(offset_flattened[indices])
        cursor += span
    envelope_vertices = np.asarray([support[0] for support in envelope_supports])
    validate_simple_loop(envelope_vertices, f"{name} O-grid envelope")

    wall_cells = allocate_cells(
        np.asarray(wall_lengths), wall_target_cells, minimum=2
    )
    separator_edge_keys: dict[
        tuple[tuple[float, float], tuple[float, float]], int
    ] = {}
    for index, (first, second) in enumerate(
        zip(partition, np.roll(partition, -1, axis=0))
    ):
        midpoint = 0.5 * (first + second)
        try:
            path_parameter_on_polyline(midpoint, separator)
        except ValueError:
            continue
        separator_edge_keys[canonical_edge(first, second)] = index
    return ElementTopology(
        name,
        partition,
        wall_supports,
        envelope_supports,
        wall_cells,
        separator_edge_keys,
    )


def add_element_blocks(
    writer: GeoWriter,
    topology: ElementTopology,
    inner_radial_cells: int,
    inner_growth: float,
    transition_radial_cells: int,
    transition_growth: float,
    transition_stages: int,
) -> tuple[list[int], list[int]]:
    count = len(topology.partition)
    wall_vertices = [writer.point(support[0]) for support in topology.wall_supports]
    envelope_vertices = [
        writer.point(support[0]) for support in topology.envelope_supports
    ]
    partition_vertices = [writer.point(point) for point in topology.partition]

    wall_curves = [
        writer.spline(support, topology.wall_cells[index])
        for index, support in enumerate(topology.wall_supports)
    ]
    envelope_curves = [
        writer.spline(support, topology.wall_cells[index])
        for index, support in enumerate(topology.envelope_supports)
    ]
    wall_to_envelope = [
        writer.line(
            wall_vertices[index],
            envelope_vertices[index],
            inner_radial_cells,
            inner_growth,
        )
        for index in range(count)
    ]
    partition_curves = [
        writer.line(
            partition_vertices[index],
            partition_vertices[(index + 1) % count],
            topology.wall_cells[index],
        )
        for index in range(count)
    ]

    for index in range(count):
        following = (index + 1) % count
        writer.surface(
            [
                wall_vertices[index],
                wall_vertices[following],
                envelope_vertices[following],
                envelope_vertices[index],
            ],
            [
                wall_curves[index],
                wall_to_envelope[following],
                -envelope_curves[index],
                -wall_to_envelope[index],
            ],
            f"{topology.name}_ogrid",
        )
    if transition_stages < 1 or transition_radial_cells < transition_stages:
        raise ValueError("invalid staged transition resolution")
    stage_cells = [transition_radial_cells // transition_stages] * transition_stages
    for index in range(transition_radial_cells % transition_stages):
        stage_cells[index] += 1
    contour_vertices: list[list[int]] = [envelope_vertices]
    contour_curves: list[list[int]] = [envelope_curves]
    for stage in range(1, transition_stages):
        fraction = stage / transition_stages
        supports: list[np.ndarray] = []
        for index, envelope_support in enumerate(topology.envelope_supports):
            following = (index + 1) % count
            outer_support = np.linspace(
                topology.partition[index],
                topology.partition[following],
                len(envelope_support),
            )
            supports.append((1.0 - fraction) * envelope_support + fraction * outer_support)
        contour_vertices.append([writer.point(support[0]) for support in supports])
        contour_curves.append(
            [
                writer.spline(support, topology.wall_cells[index])
                for index, support in enumerate(supports)
            ]
        )
    contour_vertices.append(partition_vertices)
    contour_curves.append(partition_curves)
    radial_curves: list[list[int]] = []
    for stage in range(transition_stages):
        radial_curves.append(
            [
                writer.line(
                    contour_vertices[stage][index],
                    contour_vertices[stage + 1][index],
                    stage_cells[stage],
                    transition_growth,
                )
                for index in range(count)
            ]
        )
    for stage in range(transition_stages):
        for index in range(count):
            following = (index + 1) % count
            writer.surface(
                [
                    contour_vertices[stage][index],
                    contour_vertices[stage][following],
                    contour_vertices[stage + 1][following],
                    contour_vertices[stage + 1][index],
                ],
                [
                    contour_curves[stage][index],
                    radial_curves[stage][following],
                    -contour_curves[stage + 1][index],
                    -radial_curves[stage][index],
                ],
                f"{topology.name}_transition_{stage + 1}",
            )
    return wall_curves, partition_curves


def generate(
    config: dict[str, object],
    main_profile: np.ndarray,
    flap_profile: np.ndarray,
    refinement: dict[str, list[list[float]]] | None = None,
) -> tuple[str, dict[str, object]]:
    settings = config["compact_multiblock"]
    domain = config["domain"]
    near = settings["nearfield"]
    near_center = np.asarray(
        [
            0.5 * (float(near["xmin_m"]) + float(near["xmax_m"])),
            0.5 * (float(near["ymin_m"]) + float(near["ymax_m"])),
        ]
    )
    near_half = np.asarray(
        [
            0.5 * (float(near["xmax_m"]) - float(near["xmin_m"])),
            0.5 * (float(near["ymax_m"]) - float(near["ymin_m"])),
        ]
    )
    far_center = np.asarray(
        [
            0.5 * (float(domain["xmin_m"]) + float(domain["xmax_m"])),
            0.5 * (float(domain["ymin_m"]) + float(domain["ymax_m"])),
        ]
    )
    far_half = np.asarray(
        [
            0.5 * (float(domain["xmax_m"]) - float(domain["xmin_m"])),
            0.5 * (float(domain["ymax_m"]) - float(domain["ymin_m"])),
        ]
    )
    scale = far_half / near_half
    if np.max(np.abs(scale - scale[0])) > 1.0e-12 or np.linalg.norm(far_center - near_center) > 1.0e-12:
        raise ValueError("near and far fields must be homothetic rectangles with one common center")

    difference = main_profile[:, None, :] - flap_profile[None, :, :]
    closest = np.unravel_index(
        int(np.argmin(np.sum(difference * difference, axis=2))),
        difference.shape[:2],
    )
    slot_point = 0.5 * (
        main_profile[closest[0]] + flap_profile[closest[1]]
    )
    wake_start = np.asarray(
        [float(settings["separator_wake_x_m"]), float(settings["separator_wake_y_m"])]
    )
    wake_end = np.asarray(
        [float(near["xmax_m"]), float(settings["separator_right_y_m"])]
    )
    wake_separator = np.linspace(
        wake_start,
        wake_end,
        int(settings["separator_wake_macro_segments"]) + 1,
    )
    separator = np.asarray(
        [
            [float(near["xmin_m"]), float(settings["separator_left_y_m"])],
            slot_point,
            *wake_separator,
        ]
    )
    s0, s4 = separator[0], separator[-1]
    main_base = np.asarray(
        [
            *separator,
            [near["xmax_m"], settings["main_wake_lower_y_m"]],
            [near["xmax_m"], settings["main_wake_upper_y_m"]],
            [near["xmax_m"], near["ymax_m"]],
            [near["xmin_m"], near["ymax_m"]],
            [near["xmin_m"], settings["main_left_y_m"]],
        ],
        dtype=float,
    )
    flap_bottom_breaks = [
        [float(value), near["ymin_m"]]
        for value in settings["flap_bottom_break_x_m"]
    ]
    flap_base = np.asarray(
        [
            s0,
            [near["xmin_m"], near["ymin_m"]],
            *flap_bottom_breaks,
            [near["xmax_m"], near["ymin_m"]],
            [near["xmax_m"], settings["flap_wake_lower_y_m"]],
            [near["xmax_m"], settings["flap_wake_upper_y_m"]],
            s4,
            *reversed(separator[1:-1]),
        ],
        dtype=float,
    )
    validate_simple_loop(main_base, "main base partition")
    validate_simple_loop(flap_base, "flap base partition")

    angular_samples = int(settings["angular_macro_samples"])
    optional: dict[str, list[BoundaryHit]] = {}
    for name, base, profile in (
        ("main", main_base, main_profile),
        ("flap", flap_base, flap_profile),
    ):
        centroid = polygon_centroid(profile)
        angles = -math.pi + math.pi / angular_samples + np.arange(angular_samples) * (
            2.0 * math.pi / angular_samples
        )
        optional[name] = [
            ray_hit(base, centroid, centroid + np.asarray([math.cos(angle), math.sin(angle)]))
            for angle in angles
        ]

    shared_candidates: list[tuple[np.ndarray, bool]] = [
        (point, True) for point in separator
    ]
    main_separator_edge_count = len(separator) - 1
    flap_separator_edge_start = len(flap_base) - main_separator_edge_count
    for name, hits in optional.items():
        separator_edges = (
            set(range(main_separator_edge_count))
            if name == "main"
            else set(range(flap_separator_edge_start, len(flap_base)))
        )
        shared_candidates.extend(
            (hit.point, False) for hit in hits if hit.edge in separator_edges
        )
    shared = unique_sorted_points(
        shared_candidates,
        separator,
        float(settings["minimum_separator_macro_spacing_m"]),
    )

    main_external_optional = [
        hit for hit in optional["main"] if hit.edge >= main_separator_edge_count
    ]
    main_external = unique_boundary_points(
        main_base,
        [
            *[
                float(value)
                for value in range(main_separator_edge_count, len(main_base))
            ],
        ],
        main_external_optional,
        float(settings["minimum_boundary_parameter_spacing"]),
    )
    main_external = [
        point
        for point in main_external
        if np.linalg.norm(point - s4) > 1.0e-9 and np.linalg.norm(point - s0) > 1.0e-9
    ]
    flap_external_optional = [
        hit for hit in optional["flap"] if hit.edge < flap_separator_edge_start
    ]
    flap_external = unique_boundary_points(
        flap_base,
        [
            *[
                float(value)
                for value in range(0, flap_separator_edge_start + 1)
            ],
        ],
        flap_external_optional,
        float(settings["minimum_boundary_parameter_spacing"]),
    )
    flap_external = [
        point
        for point in flap_external
        if np.linalg.norm(point - s0) > 1.0e-9 and np.linalg.norm(point - s4) > 1.0e-9
    ]
    refinement = refinement or {"main": [], "flap": []}
    for name in ("main", "flap"):
        for coordinates in refinement.get(name, []):
            point = np.asarray(coordinates, dtype=float)
            try:
                path_parameter_on_polyline(point, separator)
            except ValueError:
                polygon_parameter_for_point(
                    point, main_base if name == "main" else flap_base
                )
                (main_external if name == "main" else flap_external).append(point)
            else:
                shared.append(point)
    shared = sorted(
        {coordinate_key(point): point for point in shared}.values(),
        key=lambda point: path_parameter_on_polyline(point, separator),
    )
    main_external = sorted(
        {coordinate_key(point): point for point in main_external}.values(),
        key=lambda point: polygon_parameter_for_point(point, main_base),
    )
    flap_external = sorted(
        {coordinate_key(point): point for point in flap_external}.values(),
        key=lambda point: polygon_parameter_for_point(point, flap_base),
    )
    main_partition = np.asarray([*shared, *main_external])
    flap_partition = np.asarray([s0, *flap_external, s4, *reversed(shared[1:-1])])

    main_te_lower, main_te_upper = trailing_edge_split_points(
        main_profile, main_partition
    )
    flap_te_lower, flap_te_upper = trailing_edge_split_points(
        flap_profile, flap_partition
    )
    for point, element_name in (
        (main_te_lower, "main"),
        (main_te_upper, "main"),
        (flap_te_lower, "flap"),
        (flap_te_upper, "flap"),
    ):
        try:
            path_parameter_on_polyline(point, separator)
        except ValueError:
            if element_name == "main":
                main_external.append(point)
            else:
                flap_external.append(point)
        else:
            shared.append(point)
    shared = sorted(
        {coordinate_key(point): point for point in shared}.values(),
        key=lambda point: path_parameter_on_polyline(point, separator),
    )
    main_external = sorted(
        {coordinate_key(point): point for point in main_external}.values(),
        key=lambda point: polygon_parameter_for_point(point, main_base),
    )
    flap_external = sorted(
        {coordinate_key(point): point for point in flap_external}.values(),
        key=lambda point: polygon_parameter_for_point(point, flap_base),
    )
    main_partition = np.asarray([*shared, *main_external])
    flap_partition = np.asarray([s0, *flap_external, s4, *reversed(shared[1:-1])])
    main_forced = {
        coordinate_key(main_te_lower): float(len(main_profile) - 1),
        coordinate_key(main_te_upper): 0.0,
    }
    flap_forced = {
        coordinate_key(flap_te_lower): float(len(flap_profile) - 1),
        coordinate_key(flap_te_upper): 0.0,
    }

    main_topology = construct_element_topology(
        "main",
        main_profile,
        main_partition,
        separator,
        int(settings["main_wall_cells"]),
        int(settings["wall_support_points_per_block"]),
        float(settings["ogrid_offset_m"]),
        np.asarray([near["xmax_m"], settings["main_wake_lower_y_m"]], dtype=float),
        np.asarray([near["xmax_m"], settings["main_wake_upper_y_m"]], dtype=float),
        main_forced,
    )
    flap_topology = construct_element_topology(
        "flap",
        flap_profile,
        flap_partition,
        separator,
        int(settings["flap_wall_cells"]),
        int(settings["wall_support_points_per_block"]),
        float(settings["ogrid_offset_m"]),
        np.asarray([near["xmax_m"], settings["flap_wake_lower_y_m"]], dtype=float),
        np.asarray([near["xmax_m"], settings["flap_wake_upper_y_m"]], dtype=float),
        flap_forced,
    )

    # Reconcile counts on the common interface before any curves are emitted.
    main_shared = main_topology.separator_edge_keys
    flap_shared = flap_topology.separator_edge_keys
    if set(main_shared) != set(flap_shared):
        raise ValueError("main and flap partitions do not have identical separator edges")
    for edge in main_shared:
        main_index = main_shared[edge]
        flap_index = flap_shared[edge]
        common = max(
            main_topology.wall_cells[main_index],
            flap_topology.wall_cells[flap_index],
            int(settings["minimum_slot_edge_cells"]),
        )
        main_topology.wall_cells[main_index] = common
        flap_topology.wall_cells[flap_index] = common

    writer = GeoWriter()
    writer.emit("// Compact airfoil-fitted O-grid multi-block topology")
    writer.emit('SetFactory("Built-in");')
    writer.emit("Geometry.Tolerance = 1e-12;")
    writer.emit("Mesh.MshFileVersion = 2.2;")
    writer.emit("Mesh.Binary = 0;")
    writer.emit("Mesh.Algorithm = 5;")
    writer.emit("Mesh.Smoothing = 100;")

    main_wall_curves, _ = add_element_blocks(
        writer,
        main_topology,
        int(settings["ogrid_radial_cells"]),
        float(settings["ogrid_radial_growth"]),
        int(settings["nearfield_radial_cells"]),
        float(settings["nearfield_radial_growth"]),
        int(settings["nearfield_transition_stages"]),
    )
    flap_wall_curves, _ = add_element_blocks(
        writer,
        flap_topology,
        int(settings["ogrid_radial_cells"]),
        float(settings["ogrid_radial_growth"]),
        int(settings["nearfield_radial_cells"]),
        float(settings["nearfield_radial_growth"]),
        int(settings["nearfield_transition_stages"]),
    )

    combined_near = np.asarray([s0, *flap_external, s4, *main_external])
    validate_simple_loop(combined_near, "combined near-field boundary")
    combined_far = near_center + float(scale[0]) * (combined_near - near_center)
    near_ids = [writer.point(point) for point in combined_near]
    far_ids = [writer.point(point) for point in combined_far]

    def element_edge_cells(first: np.ndarray, second: np.ndarray) -> int:
        edge = canonical_edge(first, second)
        for topology in (main_topology, flap_topology):
            for index, start in enumerate(topology.partition):
                end = topology.partition[(index + 1) % len(topology.partition)]
                if canonical_edge(start, end) == edge:
                    return topology.wall_cells[index]
        raise ValueError(f"combined near-field edge {edge!r} is absent from both partitions")

    combined_cells = [
        element_edge_cells(combined_near[index], combined_near[(index + 1) % len(combined_near)])
        for index in range(len(combined_near))
    ]
    near_curves = [
        writer.line(near_ids[index], near_ids[(index + 1) % len(near_ids)], combined_cells[index])
        for index in range(len(near_ids))
    ]
    far_curves = [
        writer.line(far_ids[index], far_ids[(index + 1) % len(far_ids)], combined_cells[index])
        for index in range(len(far_ids))
    ]
    far_connectors = [
        writer.line(
            near_ids[index],
            far_ids[index],
            int(settings["farfield_radial_cells"]),
            float(settings["farfield_radial_growth"]),
        )
        for index in range(len(near_ids))
    ]
    for index in range(len(near_ids)):
        following = (index + 1) % len(near_ids)
        writer.surface(
            [near_ids[index], near_ids[following], far_ids[following], far_ids[index]],
            [
                near_curves[index],
                far_connectors[following],
                -far_curves[index],
                -far_connectors[index],
            ],
            "farfield_transition",
        )

    writer.emit(
        f'Physical Curve("inout") = {{{", ".join(map(str, map(abs, far_curves)))}}};'
    )
    writer.emit(
        f'Physical Curve("main") = {{{", ".join(map(str, map(abs, main_wall_curves)))}}};'
    )
    writer.emit(
        f'Physical Curve("flap") = {{{", ".join(map(str, map(abs, flap_wall_curves)))}}};'
    )
    writer.emit(
        f'Physical Surface("fluid2d") = {{{", ".join(map(str, writer.surfaces))}}};'
    )

    main_count = len(main_topology.partition)
    flap_count = len(flap_topology.partition)
    far_count = len(combined_near)
    transition_stages = int(settings["nearfield_transition_stages"])
    total_blocks = (
        main_count
        + flap_count
        + transition_stages * (main_count + flap_count)
        + far_count
    )
    expected_quads = (
        sum(main_topology.wall_cells) + sum(flap_topology.wall_cells)
    ) * (
        int(settings["ogrid_radial_cells"])
        + int(settings["nearfield_radial_cells"])
    ) + sum(combined_cells) * int(settings["farfield_radial_cells"])
    maximum_blocks = int(settings["maximum_logical_blocks"])
    if total_blocks > maximum_blocks:
        raise ValueError(
            f"compact topology contains {total_blocks} logical blocks; limit is {maximum_blocks}"
        )
    metadata = {
        "schema_version": 2,
        "generator": "compact_airfoil_fitted_multiblock_v2",
        "config": config,
        "fixed_topology": {
            "main_ogrid_blocks": main_count,
            "flap_ogrid_blocks": flap_count,
            "ogrid_blocks": main_count + flap_count,
            "slot_interface_blocks": len(shared) - 1,
            "nearfield_transition_blocks": transition_stages
            * (main_count + flap_count),
            "nearfield_transition_stages": transition_stages,
            "farfield_transition_blocks": far_count,
            "wake_blocks": 2,
            "slot_blocks": len(shared) - 1,
            "core_blocks": far_count,
            "total_transfinite_blocks": total_blocks,
            "maximum_logical_blocks": maximum_blocks,
            "expected_2d_quadrilaterals": expected_quads,
            "all_blocks_four_sided": True,
            "all_blocks_transfinite": True,
            "airfoil_fitted_continuous_ogrids": True,
            "triangle_seed_blocks": 0,
            "dedicated_wake_blocks": True,
            "dedicated_slot_blocks": True,
        },
        "block_polygons": writer.block_records,
        "partition_geometry": {
            "separator": separator.tolist(),
            "main_partition": main_partition.tolist(),
            "flap_partition": flap_partition.tolist(),
            "combined_nearfield": combined_near.tolist(),
            "farfield": combined_far.tolist(),
        },
        "topology_refinement": refinement,
    }
    return "\n".join(writer.output) + "\n", metadata


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--main", type=Path, required=True)
    parser.add_argument("--flap", type=Path, required=True)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--metadata", type=Path, required=True)
    parser.add_argument("--refinement", type=Path)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    config = json.loads(args.config.read_text(encoding="utf-8"))
    refinement = (
        json.loads(args.refinement.read_text(encoding="utf-8"))
        if args.refinement and args.refinement.exists()
        else None
    )
    geometry, metadata = generate(
        config,
        load_profile(args.main),
        load_profile(args.flap),
        refinement,
    )
    args.output.write_text(geometry, encoding="utf-8")
    args.metadata.write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(metadata["fixed_topology"], indent=2))


if __name__ == "__main__":
    main()
