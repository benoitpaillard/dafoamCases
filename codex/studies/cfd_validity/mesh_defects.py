#!/usr/bin/env python3
"""Locate checkMesh face/cell sets of a 2-D mesh: position, nearest wall, local cell sizes, cell shapes."""
import gzip, re, sys
from pathlib import Path
import numpy as np
sys.path.insert(0, sys.argv[2])  # mesh_study dir
import common as c

mesh = Path(sys.argv[1]) / "constant" / "polyMesh"
P, F, own, nei, patches = c.read_polymesh(mesh)
prof = c.profiles()

def read_set(name):
    p = mesh / "sets" / name
    t = p.read_text() if p.exists() else gzip.open(str(p) + ".gz", "rt").read()
    t = t[t.index("}", t.index("FoamFile")) + 1:]
    m = re.search(r"(\d+)\s*\(", t)
    return [int(v) for v in t[m.end():t.rindex(")")].split()]

cells_faces = {}
for fi, o in enumerate(own):
    cells_faces.setdefault(o, []).append(fi)
for fi, n in enumerate(nei):
    cells_faces.setdefault(n, []).append(fi)

def cell_poly(ci):
    """2-D polygon of a cell: its faces lying in z=0 plane (the sym face)."""
    for fi in cells_faces[ci]:
        pts = P[F[fi]]
        if np.allclose(pts[:, 2], 0.0):
            return pts[:, :2]
    return None

def where(xy):
    dm = c.segment_distance(xy[None], prof["main"])[0]; df = c.segment_distance(xy[None], prof["flap"])[0]
    return ("main" if dm < df else "flap"), min(dm, df)

for name in sys.argv[3:]:
    try:
        ids = read_set(name)
    except FileNotFoundError:
        continue
    print(f"== {name}: {len(ids)}")
    for fi in ids[:12]:
        pts = P[F[fi]]; ctr = pts.mean(0)[:2]
        wall, d = where(ctr)
        cells = [own[fi]] + ([nei[fi]] if fi < len(nei) else [])
        desc = []
        for ci in cells:
            poly = cell_poly(ci)
            if poly is None:
                continue
            x, y = poly[:, 0], poly[:, 1]
            area = 0.5 * (np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1)))
            edges = np.linalg.norm(poly - np.roll(poly, -1, 0), axis=1)
            desc.append(f"cell {ci}: {len(poly)} vertices, area {area:.3e} m2, edges {edges.min()*1e3:.2f}-{edges.max()*1e3:.2f} mm")
        print(f"  face {fi} at ({ctr[0]:.4f}, {ctr[1]:.4f}), nearest wall {wall} at {d*1e3:.2f} mm; " + " | ".join(desc))
