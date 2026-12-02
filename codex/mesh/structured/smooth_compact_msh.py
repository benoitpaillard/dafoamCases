#!/usr/bin/env python3
"""Harmonically smooth the core of a compact all-quad MSH2 mesh.

All nodes in the airfoil-fitted O-grid blocks and all physical boundary nodes
remain fixed.  The transition, slot-interface, wake, and far-field interiors
are solved together, so logical block interfaces move conformally instead of
each long transfinite surface folding independently.
"""

from __future__ import annotations

import argparse
import json
import re
from collections import defaultdict
from pathlib import Path

import numpy as np
from scipy.sparse import csr_matrix
from scipy.sparse.linalg import spsolve


def read_msh(path: Path) -> tuple[list[str], dict[int, np.ndarray], list[dict[str, object]], dict[tuple[int, int], str]]:
    lines = path.read_text(encoding="utf-8").splitlines()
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
        nodes[int(fields[0])] = np.asarray(list(map(float, fields[1:4])))

    element_index = lines.index("$Elements")
    element_count = int(lines[element_index + 1])
    elements: list[dict[str, object]] = []
    for row in lines[element_index + 2 : element_index + 2 + element_count]:
        fields = row.split()
        tag_count = int(fields[2])
        elements.append(
            {
                "type": int(fields[1]),
                "tags": [int(value) for value in fields[3 : 3 + tag_count]],
                "nodes": [int(value) for value in fields[3 + tag_count :]],
            }
        )
    return lines, nodes, elements, physical


def signed_area(connectivity: list[int], nodes: dict[int, np.ndarray]) -> float:
    points = np.asarray([nodes[tag][:2] for tag in connectivity])
    return 0.5 * float(
        np.sum(
            points[:, 0] * np.roll(points[:, 1], -1)
            - np.roll(points[:, 0], -1) * points[:, 1]
        )
    )


def write_nodes(path: Path, lines: list[str], nodes: dict[int, np.ndarray]) -> None:
    node_index = lines.index("$Nodes")
    node_count = int(lines[node_index + 1])
    replacement = [
        f"{tag} {nodes[tag][0]:.16e} {nodes[tag][1]:.16e} {nodes[tag][2]:.16e}"
        for tag in sorted(nodes)
    ]
    output = lines[: node_index + 2] + replacement + lines[node_index + 2 + node_count :]
    path.write_text("\n".join(output) + "\n", encoding="utf-8")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--topology", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--relaxation", type=float, default=1.0)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    if not 0.0 < args.relaxation <= 1.0:
        raise ValueError("relaxation must be in (0, 1]")
    lines, nodes, elements, physical = read_msh(args.input)
    topology = json.loads(args.topology.read_text(encoding="utf-8"))
    fixed_surfaces = {
        int(block["surface"])
        for block in topology["block_polygons"]
        if str(block["region"]).endswith("_ogrid")
    }

    fixed: set[int] = set()
    quads: list[tuple[int, list[int]]] = []
    adjacency: dict[int, set[int]] = defaultdict(set)
    for element in elements:
        element_type = int(element["type"])
        tags = element["tags"]
        connectivity = element["nodes"]
        if element_type == 1:
            physical_name = physical.get((1, tags[0] if tags else -1), "")
            if physical_name in {"main", "flap", "inout"}:
                fixed.update(connectivity)
        elif element_type == 3:
            surface = int(tags[1] if len(tags) > 1 else -1)
            quads.append((surface, connectivity))
            if surface in fixed_surfaces:
                fixed.update(connectivity)
            for first, second in zip(connectivity, connectivity[1:] + connectivity[:1]):
                adjacency[first].add(second)
                adjacency[second].add(first)
    if not quads:
        raise ValueError("mesh contains no quadrilaterals")

    free = sorted(set(nodes) - fixed)
    free_index = {tag: index for index, tag in enumerate(free)}
    row: list[int] = []
    column: list[int] = []
    values: list[float] = []
    rhs = np.zeros((len(free), 2))
    for tag in free:
        index = free_index[tag]
        neighbors = adjacency[tag]
        if not neighbors:
            raise ValueError(f"free node {tag} has no graph neighbors")
        row.append(index)
        column.append(index)
        values.append(float(len(neighbors)))
        for neighbor in neighbors:
            neighbor_index = free_index.get(neighbor)
            if neighbor_index is None:
                rhs[index] += nodes[neighbor][:2]
            else:
                row.append(index)
                column.append(neighbor_index)
                values.append(-1.0)
    matrix = csr_matrix((values, (row, column)), shape=(len(free), len(free)))
    harmonic = np.column_stack(
        (spsolve(matrix, rhs[:, 0]), spsolve(matrix, rhs[:, 1]))
    )
    original = np.asarray([nodes[tag][:2].copy() for tag in free])
    updated = original + args.relaxation * (harmonic - original)
    for tag, coordinates in zip(free, updated):
        nodes[tag][:2] = coordinates

    areas = np.asarray([signed_area(connectivity, nodes) for _, connectivity in quads])
    dominant_sign = -1.0 if np.sum(areas < 0.0) > np.sum(areas > 0.0) else 1.0
    inverted = int(np.sum(dominant_sign * areas <= 0.0))
    report = {
        "fixed_nodes": len(fixed),
        "smoothed_nodes": len(free),
        "relaxation": args.relaxation,
        "maximum_displacement_m": float(np.max(np.linalg.norm(updated - original, axis=1))),
        "minimum_oriented_quad_area_m2": float(np.min(dominant_sign * areas)),
        "inverted_quadrilaterals": inverted,
    }
    args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    if inverted:
        raise SystemExit(2)
    write_nodes(args.output, lines, nodes)


if __name__ == "__main__":
    main()
