#!/usr/bin/env python3
"""Convert a coarse constrained seed into an explicit transfinite block mesh."""

from __future__ import annotations

import argparse
import json
import re
from collections import defaultdict
from pathlib import Path

import numpy as np


def parse_msh2(path: Path) -> tuple[dict[int, np.ndarray], list[tuple[int, int, int, str]], list[tuple[int, int, str]]]:
    lines = path.read_text(encoding="utf-8", errors="strict").splitlines()
    physical: dict[tuple[int, int], str] = {}
    if "$PhysicalNames" in lines:
        index = lines.index("$PhysicalNames")
        count = int(lines[index + 1])
        for row in lines[index + 2 : index + 2 + count]:
            match = re.match(r'\s*(\d+)\s+(\d+)\s+"(.*)"\s*$', row)
            if match:
                physical[(int(match.group(1)), int(match.group(2)))] = match.group(3)

    node_index = lines.index("$Nodes")
    node_count = int(lines[node_index + 1])
    nodes: dict[int, np.ndarray] = {}
    for row in lines[node_index + 2 : node_index + 2 + node_count]:
        fields = row.split()
        nodes[int(fields[0])] = np.asarray([float(fields[1]), float(fields[2])])

    element_index = lines.index("$Elements")
    element_count = int(lines[element_index + 1])
    triangles: list[tuple[int, int, int, str]] = []
    boundary: list[tuple[int, int, str]] = []
    for row in lines[element_index + 2 : element_index + 2 + element_count]:
        fields = row.split()
        element_type = int(fields[1])
        tag_count = int(fields[2])
        tags = [int(value) for value in fields[3 : 3 + tag_count]]
        connectivity = [int(value) for value in fields[3 + tag_count :]]
        physical_name = physical.get((1 if element_type == 1 else 2, tags[0] if tags else -1), "")
        if element_type == 1:
            boundary.append((connectivity[0], connectivity[1], physical_name))
        elif element_type == 2:
            first, second, third = connectivity
            first_edge = nodes[second] - nodes[first]
            second_edge = nodes[third] - nodes[first]
            cross = first_edge[0] * second_edge[1] - first_edge[1] * second_edge[0]
            if cross < 0.0:
                second, third = third, second
            triangles.append((first, second, third, physical_name))
    if not triangles:
        raise ValueError("seed mesh contains no triangles")
    required = {"inoutSeed", "elementCoreBoundary"}
    found = {name for _, _, name in boundary}
    if not required <= found:
        raise ValueError(f"seed boundary groups are incomplete: missing {sorted(required - found)}")
    return nodes, triangles, boundary


def coordinate_key(point: np.ndarray) -> tuple[float, float]:
    return round(float(point[0]), 11), round(float(point[1]), 11)


class GeoWriter:
    def __init__(self, default_cells: int) -> None:
        self.output: list[str] = []
        self.point_id = 0
        self.curve_id = 0
        self.loop_id = 0
        self.surface_id = 0
        self.default_cells = default_cells
        self.point_coordinates: dict[int, np.ndarray] = {}
        self.coordinate_points: dict[tuple[float, float], int] = {}
        self.lines: dict[tuple[int, int], tuple[int, int, int, float | None]] = {}
        self.transfinite: dict[int, tuple[int, float | None]] = {}
        self.surfaces: list[int] = []

    def emit(self, text: str = "") -> None:
        self.output.append(text)

    def point(self, xy: np.ndarray, *, reuse: bool = True) -> int:
        xy = np.asarray(xy, dtype=float)
        key = coordinate_key(xy)
        if reuse and key in self.coordinate_points:
            return self.coordinate_points[key]
        self.point_id += 1
        self.point_coordinates[self.point_id] = xy
        if reuse:
            self.coordinate_points[key] = self.point_id
        self.emit(
            f"Point({self.point_id}) = {{{xy[0]:.16e}, {xy[1]:.16e}, 0, 1.0}};"
        )
        return self.point_id

    def _set_transfinite(
        self, curve: int, cells: int, progression: float | None = None
    ) -> None:
        existing = self.transfinite.get(curve)
        requested = (cells, progression)
        if existing is not None and existing != requested:
            raise ValueError(
                f"curve {curve} received incompatible transfinite counts {existing} and {requested}"
            )
        if existing is None:
            suffix = f" Using Progression {progression:.16e}" if progression else ""
            self.emit(f"Transfinite Curve {{{curve}}} = {cells + 1}{suffix};")
            self.transfinite[curve] = requested

    def line(
        self,
        start: int,
        end: int,
        cells: int | None = None,
        progression: float | None = None,
    ) -> int:
        if start == end:
            raise ValueError("cannot create a zero-length block edge")
        cells = self.default_cells if cells is None else cells
        key = (min(start, end), max(start, end))
        if key in self.lines:
            curve, stored_start, _, stored_progression = self.lines[key]
            if stored_progression is not None and progression is not None:
                requested_progression = progression if stored_start == start else 1.0 / progression
                if abs(requested_progression - stored_progression) > 1.0e-10:
                    raise ValueError(f"incompatible progression on shared curve {curve}")
            self._set_transfinite(curve, cells, stored_progression)
            return curve if stored_start == start else -curve
        self.curve_id += 1
        self.emit(f"Line({self.curve_id}) = {{{start}, {end}}};")
        self.lines[key] = (self.curve_id, start, end, progression)
        self._set_transfinite(self.curve_id, cells, progression)
        return self.curve_id

    def spline(self, points: list[int], cells: int) -> int:
        self.curve_id += 1
        self.emit(f"Spline({self.curve_id}) = {{{', '.join(map(str, points))}}};")
        self._set_transfinite(self.curve_id, cells)
        return self.curve_id

    def surface(self, corners: list[int], curves: list[int] | None = None) -> int:
        if len(corners) != 4:
            raise ValueError("every final block must have exactly four corners")
        if curves is None:
            curves = [
                self.line(corners[index], corners[(index + 1) % 4])
                for index in range(4)
            ]
        if len(curves) != 4:
            raise ValueError("every final block must have exactly four curves")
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
        return self.surface_id


def seed_node_for_coordinate(
    point: np.ndarray, seed_lookup: dict[tuple[float, float], int], name: str
) -> int:
    key = coordinate_key(point)
    if key not in seed_lookup:
        raise ValueError(f"could not locate {name} seed vertex at {point.tolist()}")
    return seed_lookup[key]


def add_wall_spline(
    writer: GeoWriter,
    support: list[list[float]],
    start: int,
    end: int,
    cells: int,
) -> int:
    support_array = np.asarray(support, dtype=float)
    interior = [writer.point(point, reuse=False) for point in support_array[1:-1]]
    return writer.spline([start, *interior, end], cells)


def build_local_ogrid(
    writer: GeoWriter,
    region: dict[str, object],
    seed_to_final: dict[int, int],
    seed_lookup: dict[tuple[float, float], int],
    edge_midpoints: dict[tuple[int, int], int],
    tangential_cells: int,
    radial_cells: int,
    radial_growth: float,
) -> tuple[list[int], dict[str, object]]:
    wall = region["wall"]
    wall_vertices = np.asarray(wall["vertices"], dtype=float)
    wall_midpoints = np.asarray(wall["midpoints"], dtype=float)
    half_support = wall["half_support"]
    envelope = np.asarray(region["envelope_vertices"], dtype=float)
    count = len(wall_vertices)
    trailing_index = int(region["trailing_edge_macro_index"])

    wall_vertex_ids = [writer.point(point) for point in wall_vertices]
    wall_midpoint_ids = [writer.point(point) for point in wall_midpoints]
    envelope_vertex_seed = [seed_lookup.get(coordinate_key(point)) for point in envelope]
    envelope_vertex_ids = [
        seed_to_final[node] if node is not None else writer.point(point)
        for node, point in zip(envelope_vertex_seed, envelope)
    ]
    envelope_midpoint_ids: list[int] = []
    for index in range(count):
        following = (index + 1) % count
        if index == trailing_index:
            envelope_midpoint_ids.append(
                writer.point(0.5 * (envelope[index] + envelope[following]))
            )
        else:
            if envelope_vertex_seed[index] is None or envelope_vertex_seed[following] is None:
                raise ValueError(
                    f"external {region['name']} envelope edge {index} is absent from the seed"
                )
            edge = tuple(sorted((envelope_vertex_seed[index], envelope_vertex_seed[following])))
            envelope_midpoint_ids.append(edge_midpoints[edge])

    wall_curves: list[int] = []
    for index in range(count):
        following = (index + 1) % count
        first_wall = add_wall_spline(
            writer,
            half_support[2 * index],
            wall_vertex_ids[index],
            wall_midpoint_ids[index],
            tangential_cells,
        )
        second_wall = add_wall_spline(
            writer,
            half_support[2 * index + 1],
            wall_midpoint_ids[index],
            wall_vertex_ids[following],
            tangential_cells,
        )
        wall_curves.extend((first_wall, second_wall))

        radial_start = writer.line(
            wall_vertex_ids[index],
            envelope_vertex_ids[index],
            radial_cells,
            radial_growth,
        )
        radial_middle = writer.line(
            wall_midpoint_ids[index],
            envelope_midpoint_ids[index],
            radial_cells,
            radial_growth,
        )
        radial_end = writer.line(
            wall_vertex_ids[following],
            envelope_vertex_ids[following],
            radial_cells,
            radial_growth,
        )
        outer_first = writer.line(
            envelope_vertex_ids[index], envelope_midpoint_ids[index], tangential_cells
        )
        outer_second = writer.line(
            envelope_midpoint_ids[index], envelope_vertex_ids[following], tangential_cells
        )
        writer.surface(
            [
                wall_vertex_ids[index],
                wall_midpoint_ids[index],
                envelope_midpoint_ids[index],
                envelope_vertex_ids[index],
            ],
            [first_wall, radial_middle, -outer_first, -radial_start],
        )
        writer.surface(
            [
                wall_midpoint_ids[index],
                wall_vertex_ids[following],
                envelope_vertex_ids[following],
                envelope_midpoint_ids[index],
            ],
            [second_wall, radial_end, -outer_second, -radial_middle],
        )

    return wall_curves, {
        "envelope_vertex_ids": envelope_vertex_ids,
        "envelope_midpoint_ids": envelope_midpoint_ids,
    }


def build_wake_blocks(
    writer: GeoWriter,
    region: dict[str, object],
    ogrid: dict[str, object],
    seed_to_final: dict[int, int],
    seed_lookup: dict[tuple[float, float], int],
    edge_midpoints: dict[tuple[int, int], int],
    cells: int,
) -> int:
    lower = np.asarray(region["wake"]["lower"], dtype=float)
    upper = np.asarray(region["wake"]["upper"], dtype=float)
    segment_count = len(lower) - 1
    envelope_vertex_ids = ogrid["envelope_vertex_ids"]
    envelope_midpoint_ids = ogrid["envelope_midpoint_ids"]
    lower_ids: list[int] = [envelope_vertex_ids[-1]]
    upper_ids: list[int] = [envelope_vertex_ids[0]]
    for index in range(1, segment_count + 1):
        lower_seed = seed_node_for_coordinate(lower[index], seed_lookup, "wake lower")
        upper_seed = seed_node_for_coordinate(upper[index], seed_lookup, "wake upper")
        lower_ids.append(seed_to_final[lower_seed])
        upper_ids.append(seed_to_final[upper_seed])

    lower_half_ids: list[int] = []
    upper_half_ids: list[int] = []
    for index in range(segment_count):
        lower_seed_a = seed_node_for_coordinate(lower[index], seed_lookup, "wake lower")
        lower_seed_b = seed_node_for_coordinate(lower[index + 1], seed_lookup, "wake lower")
        upper_seed_a = seed_node_for_coordinate(upper[index], seed_lookup, "wake upper")
        upper_seed_b = seed_node_for_coordinate(upper[index + 1], seed_lookup, "wake upper")
        lower_half_ids.append(edge_midpoints[tuple(sorted((lower_seed_a, lower_seed_b)))])
        upper_half_ids.append(edge_midpoints[tuple(sorted((upper_seed_a, upper_seed_b)))])

    center_ids: list[int] = [envelope_midpoint_ids[-1]]
    for index in range(1, segment_count):
        center_ids.append(writer.point(0.5 * (lower[index] + upper[index])))
    downstream_edge = tuple(
        sorted(
            (
                seed_node_for_coordinate(lower[-1], seed_lookup, "wake downstream"),
                seed_node_for_coordinate(upper[-1], seed_lookup, "wake downstream"),
            )
        )
    )
    center_ids.append(edge_midpoints[downstream_edge])
    center_half_ids = [
        writer.point(
            0.25
            * (lower[index] + lower[index + 1] + upper[index] + upper[index + 1])
        )
        for index in range(segment_count)
    ]

    block_count = 0
    for index in range(segment_count):
        sections = [
            (
                lower_ids[index],
                lower_half_ids[index],
                center_half_ids[index],
                center_ids[index],
                upper_ids[index],
                upper_half_ids[index],
            ),
            (
                lower_half_ids[index],
                lower_ids[index + 1],
                center_ids[index + 1],
                center_half_ids[index],
                upper_half_ids[index],
                upper_ids[index + 1],
            ),
        ]
        for lower_start, lower_end, center_end, center_start, upper_start, upper_end in sections:
            writer.surface([lower_start, lower_end, center_end, center_start])
            writer.surface([center_start, center_end, upper_end, upper_start])
            block_count += 2
    return block_count


def generate(
    seed_msh: Path, seed_metadata: dict[str, object]
) -> tuple[str, dict[str, object]]:
    nodes, triangles, boundary = parse_msh2(seed_msh)
    settings = seed_metadata["config"]["multiblock"]
    core_cells = int(settings["core_cells_per_half_edge"])
    writer = GeoWriter(core_cells)
    writer.emit("// Explicit conformal multi-block mesh generated from a frozen seed topology")
    writer.emit('SetFactory("Built-in");')
    writer.emit("Geometry.Tolerance = 1e-12;")
    writer.emit("Mesh.MshFileVersion = 2.2;")
    writer.emit("Mesh.Binary = 0;")
    writer.emit("Mesh.Algorithm = 5;")
    writer.emit("Mesh.RecombineAll = 1;")

    seed_to_final = {tag: writer.point(point) for tag, point in sorted(nodes.items())}
    seed_lookup = {coordinate_key(point): tag for tag, point in nodes.items()}
    edge_midpoints: dict[tuple[int, int], int] = {}
    for first, second, third, _ in triangles:
        for start, end in ((first, second), (second, third), (third, first)):
            edge = tuple(sorted((start, end)))
            if edge not in edge_midpoints:
                edge_midpoints[edge] = writer.point(0.5 * (nodes[start] + nodes[end]))

    core_blocks = 0
    slot_blocks = 0
    for first, second, third, region_name in triangles:
        first_id = seed_to_final[first]
        second_id = seed_to_final[second]
        third_id = seed_to_final[third]
        midpoint_first_second = edge_midpoints[tuple(sorted((first, second)))]
        midpoint_second_third = edge_midpoints[tuple(sorted((second, third)))]
        midpoint_third_first = edge_midpoints[tuple(sorted((third, first)))]
        centroid = writer.point((nodes[first] + nodes[second] + nodes[third]) / 3.0)
        writer.surface([first_id, midpoint_first_second, centroid, midpoint_third_first])
        writer.surface([second_id, midpoint_second_third, centroid, midpoint_first_second])
        writer.surface([third_id, midpoint_third_first, centroid, midpoint_second_third])
        if region_name == "slotSeed":
            slot_blocks += 3
        elif region_name == "coreSeed":
            core_blocks += 3
        else:
            raise ValueError(f"unexpected seed surface group {region_name!r}")

    inout_curves: set[int] = set()
    for start, end, group in boundary:
        midpoint = edge_midpoints[tuple(sorted((start, end)))]
        first_curve = abs(writer.line(seed_to_final[start], midpoint, core_cells))
        second_curve = abs(writer.line(midpoint, seed_to_final[end], core_cells))
        if group == "inoutSeed":
            inout_curves.update((first_curve, second_curve))

    wall_groups: dict[str, list[int]] = {}
    ogrids: dict[str, dict[str, object]] = {}
    ogrid_blocks = 0
    wake_blocks = 0
    for name in ("main", "flap"):
        region = seed_metadata["local_regions"][name]
        surface_count_before = len(writer.surfaces)
        wall_curves, ogrid = build_local_ogrid(
            writer,
            region,
            seed_to_final,
            seed_lookup,
            edge_midpoints,
            core_cells,
            int(settings["radial_cells"]),
            float(settings["radial_growth_ratio"]),
        )
        ogrid_blocks += len(writer.surfaces) - surface_count_before
        wall_groups[name] = wall_curves
        ogrids[name] = ogrid
        wake_blocks += build_wake_blocks(
            writer,
            region,
            ogrid,
            seed_to_final,
            seed_lookup,
            edge_midpoints,
            core_cells,
        )
    writer.emit(
        f'Physical Curve("inout") = {{{", ".join(map(str, sorted(inout_curves)))}}};'
    )
    for name, curves in wall_groups.items():
        writer.emit(
            f'Physical Curve("{name}") = {{{", ".join(map(str, curves))}}};'
        )
    writer.emit(
        f'Physical Surface("fluid2d") = {{{", ".join(map(str, writer.surfaces))}}};'
    )

    total_blocks = len(writer.surfaces)
    expected_quads = (
        core_blocks * core_cells * core_cells
        + ogrid_blocks * core_cells * int(settings["radial_cells"])
        + wake_blocks * core_cells * core_cells
        + slot_blocks * core_cells * core_cells
    )
    metadata = dict(seed_metadata)
    metadata["fixed_topology"] = {
        "seed_nodes": len(nodes),
        "seed_triangles": len(triangles),
        "core_blocks": core_blocks,
        "ogrid_blocks": ogrid_blocks,
        "wake_blocks": wake_blocks,
        "slot_blocks": slot_blocks,
        "total_transfinite_blocks": total_blocks,
        "core_cells_per_half_edge": core_cells,
        "expected_2d_quadrilaterals": expected_quads,
        "all_blocks_four_sided": True,
        "all_blocks_transfinite": True,
        "dedicated_wake_blocks": True,
        "dedicated_slot_blocks": True,
    }
    return "\n".join(writer.output) + "\n", metadata


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed-msh", type=Path, required=True)
    parser.add_argument("--seed-metadata", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--metadata", type=Path, required=True)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    seed_metadata = json.loads(args.seed_metadata.read_text(encoding="utf-8"))
    geo, metadata = generate(args.seed_msh, seed_metadata)
    args.output.write_text(geo, encoding="utf-8")
    args.metadata.write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(metadata["fixed_topology"], indent=2))


if __name__ == "__main__":
    main()
