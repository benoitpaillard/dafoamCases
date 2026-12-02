#!/usr/bin/env python3
"""Extrude a conformal triangle/quad MSH2 plane to prisms/hexahedra."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from merge_body_fitted_mesh import read_msh2


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--span", type=float, required=True)
    parser.add_argument("--metadata", type=Path, required=True)
    args = parser.parse_args()
    if args.span <= 0.0:
        raise ValueError("span must be positive")
    nodes, elements, physical = read_msh2(args.input)
    names = {tag: name for (dim, tag), name in physical.items() if dim == 1}
    boundaries = [item for item in elements if item[0] == 1]
    cells = [item for item in elements if item[0] in (2, 3)]
    if not cells:
        raise ValueError("input has no 2-D cells")
    ordered = sorted(nodes)
    remap = {tag: index + 1 for index, tag in enumerate(ordered)}
    layer_nodes = len(ordered)
    output_elements: list[tuple[int, int, list[int]]] = []
    boundary_tags = {"inout": 1, "main": 2, "flap": 3}
    boundary_counts = {name: 0 for name in boundary_tags}
    for _, tags, connectivity in boundaries:
        name = names.get(tags[0] if tags else -1)
        if name not in boundary_tags:
            continue
        first, second = [remap[tag] for tag in connectivity]
        output_elements.append(
            (3, boundary_tags[name], [first, second, second + layer_nodes, first + layer_nodes])
        )
        boundary_counts[name] += 1
    volume_counts = {"prisms": 0, "hexahedra": 0}
    for element_type, _, connectivity in cells:
        lower = [remap[tag] for tag in connectivity]
        upper = [tag + layer_nodes for tag in lower]
        if element_type == 2:
            # Front/back orientation is deliberately opposite.
            output_elements.append((2, 4, list(reversed(lower))))
            output_elements.append((2, 5, upper))
            output_elements.append((6, 6, lower + upper))
            volume_counts["prisms"] += 1
        else:
            output_elements.append((3, 4, list(reversed(lower))))
            output_elements.append((3, 5, upper))
            output_elements.append((5, 6, lower + upper))
            volume_counts["hexahedra"] += 1

    lines = [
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
        str(2 * layer_nodes),
    ]
    for tag in ordered:
        index = remap[tag]
        x, y, _ = nodes[tag]
        lines.append(f"{index} {x:.16e} {y:.16e} 0.0000000000000000e+00")
    for tag in ordered:
        index = remap[tag] + layer_nodes
        x, y, _ = nodes[tag]
        lines.append(f"{index} {x:.16e} {y:.16e} {args.span:.16e}")
    lines.extend(("$EndNodes", "$Elements", str(len(output_elements))))
    for element_id, (element_type, physical_tag, connectivity) in enumerate(
        output_elements, start=1
    ):
        values = " ".join(map(str, connectivity))
        lines.append(
            f"{element_id} {element_type} 2 {physical_tag} {physical_tag} {values}"
        )
    lines.extend(("$EndElements", ""))
    args.output.write_text("\n".join(lines), encoding="utf-8")
    report = {
        "source_2d_nodes": layer_nodes,
        "extruded_nodes": 2 * layer_nodes,
        **volume_counts,
        "total_volume_cells": sum(volume_counts.values()),
        **{f"{name}_faces": count for name, count in boundary_counts.items()},
    }
    args.metadata.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
