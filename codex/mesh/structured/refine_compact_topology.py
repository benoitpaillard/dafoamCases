#!/usr/bin/env python3
"""Bisect compact transition sectors whose transfinite quads fold."""

from __future__ import annotations

import argparse
import json
import re
from collections import defaultdict
from pathlib import Path

import numpy as np


def parse_msh(path: Path) -> tuple[dict[int, np.ndarray], dict[int, list[float]]]:
    lines = path.read_text(encoding="utf-8").splitlines()
    node_index = lines.index("$Nodes")
    node_count = int(lines[node_index + 1])
    nodes: dict[int, np.ndarray] = {}
    for row in lines[node_index + 2 : node_index + 2 + node_count]:
        fields = row.split()
        nodes[int(fields[0])] = np.asarray(list(map(float, fields[1:3])))
    element_index = lines.index("$Elements")
    element_count = int(lines[element_index + 1])
    areas: dict[int, list[float]] = defaultdict(list)
    for row in lines[element_index + 2 : element_index + 2 + element_count]:
        fields = row.split()
        if int(fields[1]) != 3:
            continue
        tag_count = int(fields[2])
        tags = [int(value) for value in fields[3 : 3 + tag_count]]
        connectivity = [int(value) for value in fields[3 + tag_count :]]
        coordinates = np.asarray([nodes[tag] for tag in connectivity])
        area = 0.5 * float(
            np.sum(
                coordinates[:, 0] * np.roll(coordinates[:, 1], -1)
                - np.roll(coordinates[:, 0], -1) * coordinates[:, 1]
            )
        )
        surface = tags[1] if len(tags) > 1 else -1
        areas[surface].append(area)
    return nodes, areas


def key(point: list[float]) -> tuple[float, float]:
    return round(float(point[0]), 11), round(float(point[1]), 11)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--msh", type=Path, required=True)
    parser.add_argument("--topology", type=Path, required=True)
    parser.add_argument("--refinement", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    _, areas = parse_msh(args.msh)
    topology = json.loads(args.topology.read_text(encoding="utf-8"))
    refinement = (
        json.loads(args.refinement.read_text(encoding="utf-8"))
        if args.refinement.exists()
        else {"main": [], "flap": []}
    )
    mixed: list[int] = []
    for surface, values in areas.items():
        if any(value > 0.0 for value in values) and any(value < 0.0 for value in values):
            mixed.append(surface)
    block_by_surface = {
        int(block["surface"]): block for block in topology["block_polygons"]
    }
    added: dict[str, list[list[float]]] = {"main": [], "flap": []}
    unrecoverable: list[dict[str, object]] = []
    existing = {
        name: {key(point) for point in refinement.get(name, [])}
        for name in ("main", "flap")
    }
    for surface in mixed:
        block = block_by_surface.get(surface)
        if block is None or "_transition" not in str(block["region"]):
            unrecoverable.append(
                {
                    "surface": surface,
                    "region": block.get("region") if block else None,
                }
            )
            continue
        name = str(block["region"]).split("_", 1)[0]
        corners = np.asarray(block["corners"], dtype=float)
        midpoint = (0.5 * (corners[2] + corners[3])).tolist()
        if key(midpoint) not in existing[name]:
            refinement.setdefault(name, []).append(midpoint)
            existing[name].add(key(midpoint))
            added[name].append(midpoint)
    report = {
        "mixed_orientation_surfaces": sorted(mixed),
        "added_refinement_points": added,
        "unrecoverable": unrecoverable,
        "orientation_valid": not mixed,
    }
    args.output.write_text(json.dumps(refinement, indent=2) + "\n", encoding="utf-8")
    args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    if unrecoverable:
        raise SystemExit(2)
    if mixed:
        raise SystemExit(10)


if __name__ == "__main__":
    main()
