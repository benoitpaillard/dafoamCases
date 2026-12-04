#!/usr/bin/env python3
"""Run the vendored, unmodified Mantle 2-D prototype (sfhm2d_v7) on the case CAD.

Production port of studies/mesh_study/mesh_mantle.py and
studies/cfd_validity/mantle_family.py. Replaced at run time, without editing
the vendored file:

* the geometry source: the closed polylines of cad/main.dat and cad/flap.dat
  written by cad/generate_geometry.py for the current candidate (the same
  contours snappy receives through constant/triSurface/*.stl);
* the polyMesh writer: patches main, flap (wall), sym (symmetry) and one outer
  patch (``inout``, or ``mantleOuter`` when a blockMesh ring is stitched on);
* the square quadtree, which becomes the 5 x 3 forest of 4 m roots covering the
  reference inner block -8..12 x -6..6 m (one checked line of build()).

Every setting comes from mesh/mantle/recipe.py.

Usage: python mesh/mantle/mesh_mantle.py OUT --main cad/main.dat --flap cad/flap.dat
           --offset K [--grade G] [--outer-patch inout|mantleOuter] [--record FILE]
"""

from __future__ import annotations

import argparse
import inspect
import json
import sys
from pathlib import Path

import numpy as np

sys.dont_write_bytecode = True   # never leave caches in mesh/mantle or its vendored directory
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import recipe  # noqa: E402

PROVENANCE = recipe.verify_vendored_source()
sys.path.insert(0, str(HERE / "vendor"))
import sfhm2d_v7 as m  # noqa: E402

X0, X1, Y0, Y1 = recipe.INNER_DOMAIN_M
NX, NY = (round((X1 - X0) / recipe.ROOT_SIZE_M), round((Y1 - Y0) / recipe.ROOT_SIZE_M))


def load_profile(path):
    """Closed counter-clockwise polyline of a CAD .dat file (one title line); last->first is the blunt TE."""
    points = np.loadtxt(path, skiprows=1)
    if points.ndim != 2 or points.shape[1] != 2 or len(points) < 3 or not np.all(np.isfinite(points)):
        raise ValueError(f"{path}: expected at least three finite (x, y) rows after one title line")
    return points


def segment_distance(points, polyline):
    a, b = polyline, np.roll(polyline, -1, axis=0)
    ab = b - a
    out = np.empty(len(points))
    for k, p in enumerate(points):
        t = np.clip(((p - a) * ab).sum(1) / np.maximum((ab * ab).sum(1), 1e-30), 0, 1)
        out[k] = np.min(np.linalg.norm(p - a - t[:, None] * ab, axis=1))
    return out


class RectangularForest(m.Quadtree):
    """Quadtree with NX x NY level-0 cells; (level, i, j) keys and balancing are unchanged."""

    def __init__(self, x0, y0, size, lmax):
        # The square origin and size requested by build() are replaced by the rectangle.
        self.x0, self.y0, self.size, self.lmax = X0, Y0, recipe.ROOT_SIZE_M, lmax
        self.nx, self.ny = NX, NY
        self.leaves = {(0, i, j) for i in range(self.nx) for j in range(self.ny)}
        self.occ = [set() for _ in range(lmax + 1)]
        self.occ[0] = {(i, j) for _, i, j in self.leaves}


def use_rectangular_domain():
    m.Quadtree = RectangularForest
    source = inspect.getsource(m.build)
    square = "xmin, xmax = qt.x0, qt.x0 + D; ymin, ymax = qt.y0, qt.y0 + D"
    if source.count(square) != 1:
        raise RuntimeError("upstream build() changed: domain bounds line not found")
    exec(source.replace(square, "xmin, xmax = qt.x0, qt.x0 + qt.size * qt.nx; "
                                "ymin, ymax = qt.y0, qt.y0 + qt.size * qt.ny"), m.__dict__)


def header(cls, obj):
    return (f"FoamFile\n{{\n    version 2.0;\n    format ascii;\n    class {cls};\n"
            f"    location \"constant/polyMesh\";\n    object {obj};\n}}\n")


def make_writer(profiles, outer_patch):
    def write_polymesh(case, P, cells, box, dz):
        xmin, xmax, ymin, ymax = box
        n = len(P)
        edges = {}
        for ci, cell in enumerate(cells):
            for k in range(len(cell)):
                u, v = cell[k], cell[(k + 1) % len(cell)]
                edges.setdefault((min(u, v), max(u, v)), []).append((ci, u, v))
        internal, boundary = [], []
        for uses in edges.values():
            if len(uses) == 2:
                first, second = sorted(uses)
                internal.append((first[0], second[0], first[1], first[2]))
            elif len(uses) == 1:
                boundary.append(uses[0])
            else:
                raise RuntimeError("non-manifold edge")
        mids = np.array([0.5 * (P[u] + P[v]) for _, u, v in boundary])
        far = ((np.abs(mids[:, 0] - xmin) < 1e-9) | (np.abs(mids[:, 0] - xmax) < 1e-9)
               | (np.abs(mids[:, 1] - ymin) < 1e-9) | (np.abs(mids[:, 1] - ymax) < 1e-9))
        nearer_flap = segment_distance(mids, profiles["flap"]) < segment_distance(mids, profiles["main"])
        kind = np.where(far, "outer", np.where(nearer_flap, "flap", "main"))

        internal.sort()
        faces = [[u, v, v + n, u + n] for _, _, u, v in internal]
        owner = [t[0] for t in internal]
        neighbour = [t[1] for t in internal]
        patches = []
        for name, ptype in (("main", "wall"), ("flap", "wall")):
            start = len(faces)
            for (ci, u, v), k in zip(boundary, kind):
                if k == name:
                    faces.append([u, v, v + n, u + n])
                    owner.append(ci)
            patches.append((name, ptype, start, len(faces) - start))
        start = len(faces)
        for ci, cell in enumerate(cells):
            faces.append(list(reversed(cell)))
            owner.append(ci)
            faces.append([q + n for q in cell])
            owner.append(ci)
        patches.append(("sym", "symmetry", start, len(faces) - start))
        start = len(faces)
        for (ci, u, v), k in zip(boundary, kind):
            if k == "outer":
                faces.append([u, v, v + n, u + n])
                owner.append(ci)
        patches.append((outer_patch, "patch", start, len(faces) - start))

        d = Path(case) / "constant/polyMesh"
        d.mkdir(parents=True, exist_ok=True)
        points = "".join(f"({p[0]:.12g} {p[1]:.12g} {z})\n" for z in (0.0, dz) for p in P)
        (d / "points").write_text(header("vectorField", "points") + f"{2 * n}\n(\n{points})\n")
        (d / "faces").write_text(header("faceList", "faces") + f"{len(faces)}\n(\n"
                                 + "".join(f"{len(f)}({' '.join(map(str, f))})\n" for f in faces) + ")\n")
        for obj, data in (("owner", owner), ("neighbour", neighbour)):
            (d / obj).write_text(header("labelList", obj) + f"{len(data)}\n(\n" + "\n".join(map(str, data)) + "\n)\n")
        (d / "boundary").write_text(header("polyBoundaryMesh", "boundary") + f"{len(patches)}\n(\n" + "".join(
            f"    {name} {{ type {ptype}; nFaces {count}; startFace {first}; }}\n"
            for name, ptype, first, count in patches) + ")\n")
    return write_polymesh


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("out")
    parser.add_argument("--main", required=True, type=Path)
    parser.add_argument("--flap", required=True, type=Path)
    parser.add_argument("--offset", default="0")
    parser.add_argument("--grade", default="")
    parser.add_argument("--outer-patch", default="inout", choices=("inout", "mantleOuter"))
    parser.add_argument("--record", type=Path)
    a = parser.parse_args(argv)
    params = recipe.parameters(a.offset, a.grade)
    profiles = {"main": load_profile(a.main), "flap": load_profile(a.flap)}
    source_sha = PROVENANCE["files"]["sfhm2d_v7.py"]
    # Provenance marker read by post/validation_recovery.py (cached_mesh_provenance).
    print(f"Mantle : sfhm2d_v7 sha256={source_sha} upstream={PROVENANCE['upstream_commit']}", flush=True)
    print("Mantle parameters: " + json.dumps({k: v for k, v in params.items() if k != "mantle_args"}), flush=True)
    m._geometry = lambda name: [(profiles["main"], True), (profiles["flap"], True)]
    m.write_polymesh = make_writer(profiles, a.outer_patch)
    use_rectangular_domain()
    args = argparse.Namespace(out=a.out, **params["mantle_args"])
    info = m.build(args)
    info["settings"] = vars(args)
    info["recipe_parameters"] = params
    info["cad"] = {"main": str(a.main), "flap": str(a.flap),
                   "main_sha256": recipe.sha256_file(a.main), "flap_sha256": recipe.sha256_file(a.flap)}
    info["mantle_source_sha256"] = source_sha
    text = json.dumps(info, indent=1, default=str)
    if a.record:
        a.record.write_text(text + "\n")
    print(text)


if __name__ == "__main__":
    main()
