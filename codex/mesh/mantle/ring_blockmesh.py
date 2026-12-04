#!/usr/bin/env python3
"""blockMeshDict of the graded ring that extends a Mantle mesh to +-L m.

Port of ``studies/cfd_validity/cfdv.py blockmesh --ring``. Eight graded
blocks surround a hole equal to the reference inner block (-8..12 x -6..6 m);
the hole boundary ``ringInner`` carries the reference 0.25 m lattice (80 x 48
cells), which matches face for face the 0.25 m outer edge of the Mantle mesh,
so ``stitchMesh -perfect mantleOuter ringInner`` joins them. Cells grow
geometrically (ratio about RING_GROWTH) from 0.25 m to the far field. Patches:
inlet, outlet, bottom, top (outer), back, front (symmetry), ringInner.

Usage: python mesh/mantle/ring_blockmesh.py --half 100 --output ring/system/blockMeshDict
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import recipe  # noqa: E402


def graded(length: float, first: float, r_target: float = recipe.RING_GROWTH):
    """Cells and total expansion for a geometric block starting at `first`."""
    n = max(1, math.ceil(math.log(1.0 + length * (r_target - 1.0) / first) / math.log(r_target)))

    def total(r):
        return first * n if abs(r - 1.0) < 1e-12 else first * (r ** n - 1.0) / (r - 1.0)

    lo, hi = 1.0, 2.0
    if total(1.0) >= length:  # uniform is enough
        return max(1, round(length / first)), 1.0
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        if total(mid) < length:
            lo = mid
        else:
            hi = mid
    r = 0.5 * (lo + hi)
    return n, r ** (n - 1)


def ring_dict(half: float, span: float = recipe.SPAN_M):
    x0, x1, y0, y1 = recipe.INNER_DOMAIN_M
    base = recipe.BASE_CELL_M
    L = float(half)
    xs, ys = [-L, x0, x1, L], [-L, y0, y1, L]
    nxl, gxl = graded(x0 + L, base)
    nxr, gxr = graded(L - x1, base)
    nyb, gyb = graded(y0 + L, base)
    nyt, gyt = graded(L - y1, base)
    nx, gx = [nxl, recipe.INNER_CELLS[0], nxr], [1.0 / gxl, 1.0, gxr]
    ny, gy = [nyb, recipe.INNER_CELLS[1], nyt], [1.0 / gyb, 1.0, gyt]
    verts, idx = [], {}
    for k, z in enumerate((0.0, span)):
        for j, y in enumerate(ys):
            for i, x in enumerate(xs):
                idx[(i, j, k)] = len(verts)
                verts.append(f"    ({x:.10g} {y:.10g} {z:g})")
    blocks, inlet, outlet, bottom, top, back, front, hole = [], [], [], [], [], [], [], []
    for j in range(3):
        for i in range(3):
            if i == 1 and j == 1:
                c = [idx[(1, 1, 0)], idx[(2, 1, 0)], idx[(2, 2, 0)], idx[(1, 2, 0)],
                     idx[(1, 1, 1)], idx[(2, 1, 1)], idx[(2, 2, 1)], idx[(1, 2, 1)]]
                hole += [f"({c[0]} {c[1]} {c[5]} {c[4]})", f"({c[1]} {c[2]} {c[6]} {c[5]})",
                         f"({c[2]} {c[3]} {c[7]} {c[6]})", f"({c[3]} {c[0]} {c[4]} {c[7]})"]
                continue
            v = [idx[(i, j, 0)], idx[(i + 1, j, 0)], idx[(i + 1, j + 1, 0)], idx[(i, j + 1, 0)],
                 idx[(i, j, 1)], idx[(i + 1, j, 1)], idx[(i + 1, j + 1, 1)], idx[(i, j + 1, 1)]]
            blocks.append(f"    hex ({' '.join(map(str, v))}) ({nx[i]} {ny[j]} 1) "
                          f"simpleGrading ({gx[i]:.10g} {gy[j]:.10g} 1)")
            back.append(f"({v[0]} {v[3]} {v[2]} {v[1]})")
            front.append(f"({v[4]} {v[5]} {v[6]} {v[7]})")
            if i == 0:
                inlet.append(f"({v[0]} {v[4]} {v[7]} {v[3]})")
            if i == 2:
                outlet.append(f"({v[1]} {v[2]} {v[6]} {v[5]})")
            if j == 0:
                bottom.append(f"({v[0]} {v[1]} {v[5]} {v[4]})")
            if j == 2:
                top.append(f"({v[3]} {v[7]} {v[6]} {v[2]})")

    def patch(name, kind, faces):
        return f"    {name} {{ type {kind}; faces ({' '.join(faces)}); }}"

    text = f"""FoamFile
{{
    version 2.0;
    format ascii;
    class dictionary;
    location "system";
    object blockMeshDict;
}}
// Mantle backend ring (mesh/mantle/ring_blockmesh.py): hole = reference inner
// block (-8..12 x -6..6, 0.25 m lattice) inside graded blocks out to +-{L:g} m.
convertToMeters 1;
vertices
(
{chr(10).join(verts)}
);
blocks
(
{chr(10).join(blocks)}
);
edges ();
boundary
(
{patch('inlet', 'patch', inlet)}
{patch('outlet', 'patch', outlet)}
{patch('bottom', 'patch', bottom)}
{patch('top', 'patch', top)}
{patch('back', 'symmetry', back)}
{patch('front', 'symmetry', front)}
{patch('ringInner', 'patch', hole)}
);
mergePatchPairs ();
"""
    layout = {"half_size_m": L, "cells_x": nx, "cells_y": ny, "ring_inner_faces": 2 * sum(recipe.INNER_CELLS),
              "ring_cells": sum(nx) * sum(ny) - recipe.INNER_CELLS[0] * recipe.INNER_CELLS[1],
              "outer_last_cell_m": [base * gxl, base * gxr, base * gyb, base * gyt]}
    return text, layout


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--half", required=True)
    parser.add_argument("--output", required=True, type=Path)
    a = parser.parse_args(argv)
    half = recipe.parse_domain_half(a.half)
    if half is None:
        raise SystemExit("the reference domain has no ring")
    text, layout = ring_dict(half)
    a.output.parent.mkdir(parents=True, exist_ok=True)
    a.output.write_text(text)
    print(json.dumps(layout))


if __name__ == "__main__":
    main()
