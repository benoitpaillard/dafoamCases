#!/usr/bin/env python3
"""Render full, near-body, and slot views of the front-plane quad mesh."""

from __future__ import annotations

import argparse
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.collections import LineCollection


def read_front_quads(path: Path) -> tuple[np.ndarray, list[list[int]]]:
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    nodes: dict[int, tuple[float, float, float]] = {}
    quads: list[list[int]] = []
    index = 0
    while index < len(lines):
        if lines[index] == "$Nodes":
            count = int(lines[index + 1])
            for row in lines[index + 2 : index + 2 + count]:
                values = row.split()
                nodes[int(values[0])] = tuple(float(value) for value in values[1:4])
            index += count + 2
        elif lines[index] == "$Elements":
            count = int(lines[index + 1])
            for row in lines[index + 2 : index + 2 + count]:
                values = row.split()
                element_type = int(values[1])
                tag_count = int(values[2])
                if element_type == 3:
                    node_ids = [int(value) for value in values[3 + tag_count :]]
                    if all(abs(nodes[node_id][2]) < 1.0e-12 for node_id in node_ids):
                        quads.append(node_ids)
            index += count + 2
        index += 1
    if not quads:
        raise ValueError(f"No front-plane quadrilaterals found in {path}")
    ordered_ids = sorted(nodes)
    id_to_index = {node_id: offset for offset, node_id in enumerate(ordered_ids)}
    coordinates = np.asarray([nodes[node_id][:2] for node_id in ordered_ids])
    indexed_quads = [[id_to_index[node_id] for node_id in quad] for quad in quads]
    return coordinates, indexed_quads


def unique_segments(coordinates: np.ndarray, quads: list[list[int]]) -> np.ndarray:
    edges: set[tuple[int, int]] = set()
    for quad in quads:
        for start, end in zip(quad, quad[1:] + quad[:1]):
            edges.add((start, end) if start < end else (end, start))
    return np.asarray([[coordinates[start], coordinates[end]] for start, end in edges])


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--msh", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--title", default="Conformal quad/hex mesh")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    coordinates, quads = read_front_quads(args.msh)
    segments = unique_segments(coordinates, quads)
    views = [
        ("Full domain", (-8.2, 12.2), (-6.2, 6.2), 0.10),
        ("Elements and merged wake", (-0.25, 5.1), (-0.9, 0.75), 0.18),
        ("Slot and boundary layers", (0.62, 1.10), (-0.30, 0.20), 0.32),
    ]
    fig, axes = plt.subplots(1, 3, figsize=(18, 5.2), constrained_layout=True)
    fig.patch.set_facecolor("#0f172a")
    for axis, (title, xlim, ylim, width) in zip(axes, views):
        axis.set_facecolor("#111827")
        axis.add_collection(
            LineCollection(segments, colors="#67e8f9", linewidths=width, alpha=0.9)
        )
        axis.set_xlim(*xlim)
        axis.set_ylim(*ylim)
        axis.set_aspect("equal", adjustable="box")
        axis.set_title(title, color="#f8fafc")
        axis.set_xlabel("x [m]", color="#cbd5e1")
        axis.set_ylabel("y [m]", color="#cbd5e1")
        axis.tick_params(colors="#94a3b8")
        for spine in axis.spines.values():
            spine.set_color("#334155")
    fig.suptitle(
        f"{args.title} · {len(quads):,} front-plane quads",
        color="#f8fafc",
        fontsize=14,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(args.output, dpi=180, facecolor=fig.get_facecolor())
    plt.close(fig)
    print(f"Rendered {len(quads)} quads to {args.output}")


if __name__ == "__main__":
    main()
