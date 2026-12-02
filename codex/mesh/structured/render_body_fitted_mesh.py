#!/usr/bin/env python3
"""Render full-domain and detailed snapshots of the body-fitted mesh."""

from __future__ import annotations

import argparse
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.collections import LineCollection

from merge_body_fitted_mesh import read_msh2


def unique_edges(cells: list[list[int]]) -> list[tuple[int, int]]:
    edges: set[tuple[int, int]] = set()
    for cell in cells:
        for first, second in zip(cell, cell[1:] + cell[:1]):
            edges.add(tuple(sorted((first, second))))
    return sorted(edges)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--msh", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    nodes, elements, _ = read_msh2(args.msh)
    cells = [connectivity for kind, _, connectivity in elements if kind in (2, 3)]
    edges = unique_edges(cells)
    segments = np.asarray([[nodes[a][:2], nodes[b][:2]] for a, b in edges])
    figure, axes = plt.subplots(1, 3, figsize=(18, 6), dpi=180)
    views = [
        ("Full domain", (-8.2, 12.2), (-6.2, 6.2)),
        ("Two fitted O-grids", (-0.12, 1.13), (-0.31, 0.22)),
        ("Slot and trailing edges", (0.70, 1.08), (-0.27, 0.08)),
    ]
    for axis, (title, xlim, ylim) in zip(axes, views):
        collection = LineCollection(segments, linewidths=0.18, colors="#19337a")
        axis.add_collection(collection)
        axis.set_xlim(*xlim)
        axis.set_ylim(*ylim)
        axis.set_aspect("equal", adjustable="box")
        axis.set_title(title)
        axis.set_xlabel("x [m]")
        axis.set_ylabel("y [m]")
        axis.grid(False)
    figure.suptitle(
        "Two continuous wall-fitted O-grid zones with a conformal outer core",
        fontsize=13,
    )
    figure.tight_layout()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    figure.savefig(args.output, bbox_inches="tight")
    plt.close(figure)


if __name__ == "__main__":
    main()
