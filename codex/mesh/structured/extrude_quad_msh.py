#!/usr/bin/env python3
"""Extrude a physical all-quad MSH2 surface into one layer of hexahedra."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

import numpy as np


def read_msh2(
    path: Path,
) -> tuple[dict[int, np.ndarray], list[tuple[int, int, str]], list[tuple[int, int, int, int]]]:
    lines = path.read_text(encoding="utf-8", errors="strict").splitlines()
    physical: dict[tuple[int, int], str] = {}
    physical_index = lines.index("$PhysicalNames")
    physical_count = int(lines[physical_index + 1])
    for row in lines[physical_index + 2 : physical_index + 2 + physical_count]:
        match = re.match(r'\s*(\d+)\s+(\d+)\s+"(.*)"\s*$', row)
        if match:
            physical[(int(match.group(1)), int(match.group(2)))] = match.group(3)

    node_index = lines.index("$Nodes")
    node_count = int(lines[node_index + 1])
    nodes: dict[int, np.ndarray] = {}
    for row in lines[node_index + 2 : node_index + 2 + node_count]:
        fields = row.split()
        nodes[int(fields[0])] = np.asarray(
            [float(fields[1]), float(fields[2]), float(fields[3])]
        )

    element_index = lines.index("$Elements")
    element_count = int(lines[element_index + 1])
    boundary: list[tuple[int, int, str]] = []
    quads: list[tuple[int, int, int, int]] = []
    for row in lines[element_index + 2 : element_index + 2 + element_count]:
        fields = row.split()
        element_type = int(fields[1])
        tag_count = int(fields[2])
        tags = [int(value) for value in fields[3 : 3 + tag_count]]
        connectivity = [int(value) for value in fields[3 + tag_count :]]
        if element_type == 1:
            name = physical.get((1, tags[0] if tags else -1), "")
            boundary.append((connectivity[0], connectivity[1], name))
        elif element_type == 3:
            first, second, third, fourth = connectivity
            coordinates = [nodes[tag][:2] for tag in connectivity]
            area = 0.5 * sum(
                coordinates[index][0] * coordinates[(index + 1) % 4][1]
                - coordinates[(index + 1) % 4][0] * coordinates[index][1]
                for index in range(4)
            )
            if area < 0.0:
                second, fourth = fourth, second
            quads.append((first, second, third, fourth))
    if not quads:
        raise ValueError("input mesh has no quadrilateral cells")
    boundary_names = {name for _, _, name in boundary}
    required = {"inout", "main", "flap"}
    if not required <= boundary_names:
        raise ValueError(f"missing 2-D physical boundaries: {sorted(required - boundary_names)}")
    if any(not name for _, _, name in boundary):
        raise ValueError("an unclassified 2-D boundary edge was saved")
    return nodes, boundary, quads


def write_extruded(
    path: Path,
    nodes: dict[int, np.ndarray],
    boundary: list[tuple[int, int, str]],
    quads: list[tuple[int, int, int, int]],
    span: float,
) -> dict[str, int]:
    ordered_tags = sorted(nodes)
    remap = {tag: index + 1 for index, tag in enumerate(ordered_tags)}
    count = len(ordered_tags)
    physical_tag = {
        "inout": 1,
        "main": 2,
        "flap": 3,
        "front": 4,
        "back": 5,
        "fluid": 6,
    }
    element_count = len(boundary) + 2 * len(quads) + len(quads)
    output = [
        "$MeshFormat",
        "2.2 0 8",
        "$EndMeshFormat",
        "$PhysicalNames",
        "6",
        '2 1 "inout"',
        '2 2 "main"',
        '2 3 "flap"',
        '2 4 "front"',
        '2 5 "back"',
        '3 6 "fluid"',
        "$EndPhysicalNames",
        "$Nodes",
        str(2 * count),
    ]
    for tag in ordered_tags:
        index = remap[tag]
        x, y, _ = nodes[tag]
        output.append(f"{index} {x:.16e} {y:.16e} 0.0000000000000000e+00")
    for tag in ordered_tags:
        index = remap[tag] + count
        x, y, _ = nodes[tag]
        output.append(f"{index} {x:.16e} {y:.16e} {span:.16e}")
    output.extend(("$EndNodes", "$Elements", str(element_count)))

    element_id = 0
    boundary_counts = {"inout": 0, "main": 0, "flap": 0}
    for first, second, name in boundary:
        element_id += 1
        first_id = remap[first]
        second_id = remap[second]
        output.append(
            f"{element_id} 3 2 {physical_tag[name]} {physical_tag[name]} "
            f"{first_id} {second_id} {second_id + count} {first_id + count}"
        )
        boundary_counts[name] += 1
    for quad in quads:
        element_id += 1
        first, second, third, fourth = (remap[tag] for tag in quad)
        output.append(
            f"{element_id} 3 2 4 4 {first} {fourth} {third} {second}"
        )
    for quad in quads:
        element_id += 1
        first, second, third, fourth = (remap[tag] + count for tag in quad)
        output.append(
            f"{element_id} 3 2 5 5 {first} {second} {third} {fourth}"
        )
    for quad in quads:
        element_id += 1
        first, second, third, fourth = (remap[tag] for tag in quad)
        output.append(
            f"{element_id} 5 2 6 6 {first} {second} {third} {fourth} "
            f"{first + count} {second + count} {third + count} {fourth + count}"
        )
    output.extend(("$EndElements", ""))
    path.write_text("\n".join(output), encoding="utf-8")
    return {
        "source_2d_nodes": count,
        "extruded_nodes": 2 * count,
        "hexahedra": len(quads),
        "front_faces": len(quads),
        "back_faces": len(quads),
        **{f"{name}_faces": value for name, value in boundary_counts.items()},
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--span", type=float, required=True)
    parser.add_argument("--metadata", type=Path, required=True)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    if args.span <= 0.0:
        raise ValueError("span must be positive")
    nodes, boundary, quads = read_msh2(args.input)
    metadata = write_extruded(args.output, nodes, boundary, quads, args.span)
    args.metadata.write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(metadata, indent=2))


if __name__ == "__main__":
    main()
