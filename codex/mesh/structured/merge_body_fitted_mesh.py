#!/usr/bin/env python3
"""Merge a Gmsh outer-core mesh with two periodic structured O-grid zones."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

import numpy as np


def read_msh2(
    path: Path,
) -> tuple[dict[int, np.ndarray], list[tuple[int, list[int], list[int]]], dict[tuple[int, int], str]]:
    lines = path.read_text(encoding="utf-8").splitlines()
    physical: dict[tuple[int, int], str] = {}
    if "$PhysicalNames" in lines:
        start = lines.index("$PhysicalNames")
        count = int(lines[start + 1])
        for row in lines[start + 2 : start + 2 + count]:
            match = re.match(r'\s*(\d+)\s+(\d+)\s+"(.*)"\s*$', row)
            if match:
                physical[(int(match.group(1)), int(match.group(2)))] = match.group(3)
    start = lines.index("$Nodes")
    count = int(lines[start + 1])
    nodes: dict[int, np.ndarray] = {}
    for row in lines[start + 2 : start + 2 + count]:
        fields = row.split()
        nodes[int(fields[0])] = np.asarray([float(value) for value in fields[1:4]])
    start = lines.index("$Elements")
    count = int(lines[start + 1])
    elements: list[tuple[int, list[int], list[int]]] = []
    for row in lines[start + 2 : start + 2 + count]:
        fields = [int(value) for value in row.split()]
        element_type = fields[1]
        tag_count = fields[2]
        tags = fields[3 : 3 + tag_count]
        connectivity = fields[3 + tag_count :]
        elements.append((element_type, tags, connectivity))
    return nodes, elements, physical


def coordinate_key(value: np.ndarray) -> tuple[int, int, int]:
    scale = 1.0e12
    return tuple(int(round(float(item) * scale)) for item in value)  # type: ignore[return-value]


def polygon_area(points: np.ndarray) -> float:
    return 0.5 * float(
        np.sum(
            points[:, 0] * np.roll(points[:, 1], -1)
            - np.roll(points[:, 0], -1) * points[:, 1]
        )
    )


def merge(
    core_msh: Path,
    rings_npz: Path,
    output: Path,
    metadata_path: Path,
    circumferential_refinement: int = 1,
) -> None:
    if circumferential_refinement < 1:
        raise ValueError("circumferential refinement must be positive")
    nodes, elements, physical = read_msh2(core_msh)
    core_2d = [item for item in elements if item[0] in (2, 3)]
    core_boundary = [item for item in elements if item[0] == 1]
    if not core_2d:
        raise ValueError("outer core mesh contains no 2-D cells")
    inout_tags = {
        tag for (dimension, tag), name in physical.items() if dimension == 1 and name == "inout"
    }
    if not inout_tags:
        raise ValueError("outer core mesh has no inout physical boundary")
    inout = [item for item in core_boundary if item[1] and item[1][0] in inout_tags]

    index = {coordinate_key(value): tag for tag, value in nodes.items()}
    rings_file = np.load(rings_npz)
    rings = {}
    for label in ("main", "flap"):
        coarse = np.asarray(rings_file[label])
        if circumferential_refinement == 1:
            rings[label] = coarse
            continue
        layers = []
        for radial in range(coarse.shape[0]):
            points = []
            for angular in range(coarse.shape[1]):
                start = coarse[radial, angular]
                end = coarse[radial, (angular + 1) % coarse.shape[1]]
                points.extend(
                    (1.0 - fraction) * start + fraction * end
                    for fraction in np.linspace(
                        0.0, 1.0, circumferential_refinement, endpoint=False
                    )
                )
            layers.append(points)
        rings[label] = np.asarray(layers)
    next_node = max(nodes) + 1
    ring_tags: dict[str, np.ndarray] = {}
    interface_matches: dict[str, int] = {}
    for label, ring in rings.items():
        tags = np.empty(ring.shape[:2], dtype=int)
        matches = 0
        for radial in range(ring.shape[0]):
            for angular in range(ring.shape[1]):
                xyz = np.asarray([*ring[radial, angular], 0.0])
                key = coordinate_key(xyz)
                if radial == ring.shape[0] - 1:
                    if key not in index:
                        raise ValueError(
                            f"{label} outer O-grid node {angular} is absent from core mesh"
                        )
                    tags[radial, angular] = index[key]
                    matches += 1
                else:
                    nodes[next_node] = xyz
                    tags[radial, angular] = next_node
                    next_node += 1
        ring_tags[label] = tags
        interface_matches[label] = matches

    # Element records contain (MSH type, physical tag, connectivity).
    output_elements: list[tuple[int, int, list[int]]] = []
    for element_type, _, connectivity in inout:
        output_elements.append((element_type, 1, connectivity))
    wall_counts: dict[str, int] = {}
    for label, physical_tag in (("main", 2), ("flap", 3)):
        tags = ring_tags[label]
        wall_counts[label] = tags.shape[1]
        for angular in range(tags.shape[1]):
            nxt = (angular + 1) % tags.shape[1]
            output_elements.append((1, physical_tag, [int(tags[0, angular]), int(tags[0, nxt])]))
    cell_counts = {"triangles": 0, "quadrilaterals": 0}
    for element_type, _, connectivity in core_2d:
        if element_type == 2:
            cell_counts["triangles"] += 1
        else:
            cell_counts["quadrilaterals"] += 1
        output_elements.append((element_type, 4, connectivity))
    structured_counts: dict[str, int] = {}
    minimum_area = np.inf
    for label, tags in ring_tags.items():
        structured_counts[label] = (tags.shape[0] - 1) * tags.shape[1]
        for radial in range(tags.shape[0] - 1):
            for angular in range(tags.shape[1]):
                nxt = (angular + 1) % tags.shape[1]
                connectivity = [
                    int(tags[radial, angular]),
                    int(tags[radial + 1, angular]),
                    int(tags[radial + 1, nxt]),
                    int(tags[radial, nxt]),
                ]
                area = polygon_area(np.asarray([nodes[tag][:2] for tag in connectivity]))
                minimum_area = min(minimum_area, area)
                if area <= 0.0:
                    raise ValueError(f"folded {label} O-grid cell at ({radial}, {angular})")
                output_elements.append((3, 4, connectivity))

    lines = [
        "$MeshFormat",
        "2.2 0 8",
        "$EndMeshFormat",
        "$PhysicalNames",
        "4",
        '1 1 "inout"',
        '1 2 "main"',
        '1 3 "flap"',
        '2 4 "fluid"',
        "$EndPhysicalNames",
        "$Nodes",
        str(len(nodes)),
    ]
    for tag in sorted(nodes):
        x, y, z = nodes[tag]
        lines.append(f"{tag} {x:.16e} {y:.16e} {z:.16e}")
    lines.extend(("$EndNodes", "$Elements", str(len(output_elements))))
    for element_id, (element_type, physical_tag, connectivity) in enumerate(
        output_elements, start=1
    ):
        values = " ".join(map(str, connectivity))
        lines.append(
            f"{element_id} {element_type} 2 {physical_tag} {physical_tag} {values}"
        )
    lines.extend(("$EndElements", ""))
    output.write_text("\n".join(lines), encoding="utf-8")

    report = {
        "generator": "two_continuous_body_fitted_ogrids_v1",
        "structured_zones": 2,
        "circumferential_refinement": circumferential_refinement,
        "interface_node_matches": interface_matches,
        "wall_edges": wall_counts,
        "structured_quad_cells": structured_counts,
        "minimum_structured_cell_area_m2": minimum_area,
        "outer_core_cells": cell_counts,
        "total_2d_cells": sum(cell_counts.values()) + sum(structured_counts.values()),
        "conformal": True,
        "overset": False,
        "ami": False,
    }
    metadata_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--core-msh", type=Path, required=True)
    parser.add_argument("--rings", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--metadata", type=Path, required=True)
    parser.add_argument("--circumferential-refinement", type=int, default=1)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    merge(
        args.core_msh,
        args.rings,
        args.output,
        args.metadata,
        args.circumferential_refinement,
    )


if __name__ == "__main__":
    main()
