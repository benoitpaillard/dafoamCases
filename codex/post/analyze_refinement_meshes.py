#!/usr/bin/env python3
"""Summarize and preview the snappy refinement-study meshes (no CFD).

Reads the evidence collected by ``migration/refinement_mesh_check.sh``:
``<evidence>/offset_<k>/{mesh.log,mesh_refinement.json,run.json,polyMesh/}``
for each MESH_REFINEMENT_LEVEL_OFFSET k, and writes ``analysis.json``,
``summary.md`` and preview PNGs into the output directory.

Per level it reports the final checkMesh statistics (cells and cell types,
max non-orthogonality, skewness, aspect ratio, minimum volume, determinant
and concave-cell failures, every ``***`` failure line), snappy's layer
coverage table and illegal-face count, the 2-D wall-face fingerprint
(main/flap faces) and the wall-adjacent cell-centre distance. The y+ column is
an *estimate* that scales the October 5 mean y+ (56.6117, offset 0) by that
distance ratio; only a solve measures y+.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import re
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
FLOAT = r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?"
REFERENCE_MEAN_YPLUS = 56.6117  # October 5 control, offset 0 (findings section 13)
REFERENCE_WALL_FACES = {"main": 417, "flap": 99}  # family A (findings section 21)


def read_text(path: Path) -> str:
    gz = path.with_name(path.name + ".gz")
    if path.is_file():
        return path.read_text(errors="replace")
    if gz.is_file():
        return gzip.decompress(gz.read_bytes()).decode(errors="replace")
    raise FileNotFoundError(path)


def list_body(text: str) -> str:
    """Return the text of the outer OpenFOAM list (after the FoamFile header)."""
    header_end = text.find("}", text.find("FoamFile"))
    match = re.search(r"(?m)^\s*(\d+)\s*\n\s*\(", text[header_end + 1:])
    if not match:
        raise ValueError("No OpenFOAM list found")
    start = header_end + 1 + match.end()
    return text[start:text.rfind(")")]


def read_points(poly: Path) -> np.ndarray:
    body = list_body(read_text(poly / "points"))
    return np.array(re.findall(r"\(\s*(" + FLOAT + r")\s+(" + FLOAT + r")\s+(" + FLOAT + r")\s*\)", body),
                    dtype=float)


def read_faces(poly: Path) -> list[list[int]]:
    body = list_body(read_text(poly / "faces"))
    return [[int(v) for v in m.split()] for m in re.findall(r"\d+\(([^)]*)\)", body)]


def read_labels(poly: Path, name: str) -> np.ndarray:
    return np.array(list_body(read_text(poly / name)).split(), dtype=np.int64)


def read_boundary(poly: Path) -> dict:
    text = read_text(poly / "boundary")
    patches = {}
    for name, block in re.findall(r"(?ms)^\s*(\w+)\s*\n\s*\{(.*?)\}", text[text.find("}", text.find("FoamFile")) + 1:]):
        values = dict(re.findall(r"\b(type|nFaces|startFace)\s+([^;\s]+)\s*;", block))
        if "nFaces" in values:
            patches[name] = {"type": values.get("type"), "nFaces": int(values["nFaces"]),
                             "startFace": int(values["startFace"])}
    return patches


def mesh_digest(poly: Path) -> str:
    """Same as post/validation_recovery.content_digest (relative path + bytes)."""
    value = hashlib.sha256()
    for item in sorted(p for p in poly.rglob("*") if p.is_file()):
        value.update(str(item.relative_to(poly)).encode())
        value.update(item.read_bytes())
    return value.hexdigest()


def wall_distance(points, faces, owner, neighbour, patch) -> dict:
    """Normal distance from wall faces to their owner cell's point centroid."""
    start, count = patch["startFace"], patch["nFaces"]
    wall_cells = owner[start:start + count]
    wanted = set(int(c) for c in wall_cells)
    cell_points: dict[int, set] = {c: set() for c in wanted}
    n_internal = len(neighbour)
    for index, face in enumerate(faces):
        for cell in (int(owner[index]), int(neighbour[index]) if index < n_internal else -1):
            if cell in wanted:
                cell_points[cell].update(face)
    distances = []
    for offset in range(count):
        face = np.array(faces[start + offset])
        xyz = points[face]
        centre = xyz.mean(axis=0)
        normal = np.zeros(3)
        for i in range(len(face)):  # Newell normal
            a, b = xyz[i], xyz[(i + 1) % len(face)]
            normal += np.cross(a, b)
        normal /= np.linalg.norm(normal)
        cell_centre = points[sorted(cell_points[int(wall_cells[offset])])].mean(axis=0)
        distances.append(abs(float(np.dot(cell_centre - centre, normal))))
    d = np.array(distances)
    return {"faces": int(count), "min_m": float(d.min()), "median_m": float(np.median(d)),
            "mean_m": float(d.mean()), "max_m": float(d.max())}


def back_plane_edges(points, faces, patch):
    """2-D cell edges on the z=min symmetry plane (one face per cell)."""
    zmin = points[:, 2].min()
    segments = []
    for face in faces[patch["startFace"]:patch["startFace"] + patch["nFaces"]]:
        xyz = points[face]
        if np.all(np.abs(xyz[:, 2] - zmin) < 1e-9):
            xy = xyz[:, :2]
            segments.extend(np.stack([xy, np.roll(xy, -1, axis=0)], axis=1))
    return np.array(segments)


def parse_mesh_log(text: str) -> dict:
    tail = text[text.rfind("Exec   : checkMesh"):] if "Exec   : checkMesh" in text else ""

    def num(pattern, source=tail, cast=float, last=False):
        found = re.findall(pattern, source)
        if not found:
            return None
        value = found[-1] if last else found[0]
        return cast(value[0] if isinstance(value, tuple) else value)

    types = {}
    for name in ("hexahedra", "prisms", "wedges", "pyramids", "tet wedges", "tetrahedra", "polyhedra"):
        value = num(r"(?m)^\s*" + re.escape(name) + r":\s*(\d+)\s*$", cast=int)
        if value is not None:
            types[name] = value
    layers = {}
    table = re.findall(r"(?ms)^patch faces\s+layers\s+overall thickness.*?^-----.*?\n(.*?)\n\s*\n", text)
    for row in (table[-1].splitlines() if table else []):
        parts = row.split()
        if len(parts) == 6:
            layers[parts[0]] = {"faces": int(parts[1]), "target_layers": int(parts[2]),
                                "mean_layers": float(parts[3]), "overall_thickness_m": float(parts[4]),
                                "thickness_percent_of_target": float(parts[5])}
    levels = {}
    level_blocks = re.findall(r"(?ms)^Cells per refinement level:\n((?:\s+\d+\s+\d+\n)+)", text)
    if level_blocks:
        for line in level_blocks[-1].splitlines():
            level, cells = line.split()
            levels[int(level)] = int(cells)
    failures = [line.strip() for line in tail.splitlines() if line.strip().startswith("***")]
    return {
        "cells": num(r"(?m)^\s*cells:\s*(\d+)\s*$", cast=int),
        "cell_types": types,
        "max_non_orthogonality_deg": num(r"Mesh non-orthogonality Max:\s*(" + FLOAT + ")"),
        "mean_non_orthogonality_deg": num(r"Mesh non-orthogonality Max:\s*" + FLOAT + r"\s+average:\s*(" + FLOAT + ")"),
        "severely_non_orthogonal_faces": num(r"Number of severely non-orthogonal[^:]*faces:\s*(\d+)", cast=int) or 0,
        "max_skewness": num(r"Max skewness\s*=\s*(" + FLOAT + ")"),
        "highly_skew_faces": num(r"(\d+) highly skew faces", cast=int) or 0,
        "max_aspect_ratio": num(r"Max aspect ratio\s*=\s*(" + FLOAT + ")"),
        "min_volume_m3": num(r"Min volume\s*=\s*(" + FLOAT + ")"),
        "min_edge_length_m": num(r"Min/max edge length\s*=\s*(" + FLOAT + ")"),
        "min_determinant": num(r"Cell determinant \(wellposedness\) : minimum:\s*(" + FLOAT + ")"),
        "small_determinant_cells": num(r"small determinant[^:]*number of cells:\s*(\d+)", cast=int) or 0,
        "concave_cells": num(r"Concave cells[^:]*number of cells:\s*(\d+)", cast=int) or 0,
        "concave_angle_faces": num(r"There are (\d+) faces with concave angles", cast=int) or 0,
        "max_concave_angle_deg": num(r"Max concave angle\s*=\s*(" + FLOAT + ")"),
        "failed_checks": num(r"Failed (\d+) mesh checks", cast=int) or 0,
        "mesh_ok": "Mesh OK." in tail,
        "failure_lines": failures,
        "checkmesh_found": bool(tail),
        "snappy": {
            "snapped_cells_3d": num(r"Snapped mesh : cells:(\d+)", text, int, last=True),
            "layer_cells_3d": num(r"Layer mesh : cells:(\d+)", text, int, last=True),
            "final_illegal_faces": num(r"Detected (\d+) illegal faces", text, int, last=True),
            "layers": layers,
            "cells_per_refinement_level_3d": levels,
            "finished_seconds": num(r"Finished meshing in = (" + FLOAT + ") s", text, float, last=True),
        },
    }


def render(edges, walls, label, path, views):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.collections import LineCollection
    fig, axes = plt.subplots(1, len(views), figsize=(6 * len(views), 5.2))
    for ax, (title, box) in zip(axes, views):
        x0, x1, y0, y1 = box
        mid = edges.mean(axis=1)
        keep = (mid[:, 0] > x0 - 0.05 * (x1 - x0)) & (mid[:, 0] < x1 + 0.05 * (x1 - x0)) & \
               (mid[:, 1] > y0 - 0.05 * (y1 - y0)) & (mid[:, 1] < y1 + 0.05 * (y1 - y0))
        ax.add_collection(LineCollection(edges[keep], linewidths=0.25, colors="#333333"))
        for name, segs in walls.items():
            ax.add_collection(LineCollection(segs, linewidths=1.2, colors="#c0392b" if name == "main" else "#2e6fb7"))
        ax.set_xlim(x0, x1)
        ax.set_ylim(y0, y1)
        ax.set_aspect("equal")
        ax.set_title(title, fontsize=10)
        ax.tick_params(labelsize=7)
    fig.suptitle(label, fontsize=11)
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)


def analyze_level(directory: Path, output: Path) -> dict:
    run = json.loads((directory / "run.json").read_text()) if (directory / "run.json").is_file() else {}
    refinement = json.loads((directory / "mesh_refinement.json").read_text())
    offset = int(refinement["mesh_refinement_level_offset"])
    stats = parse_mesh_log((directory / "mesh.log").read_text(errors="replace"))
    poly = directory / "polyMesh"
    result = {"offset": offset, "run": run, "refinement": refinement, "checkmesh": stats,
              "mesh_digest": mesh_digest(poly) if poly.is_dir() else None}
    if not poly.is_dir():
        return result
    points, faces = read_points(poly), read_faces(poly)
    owner, neighbour = read_labels(poly, "owner"), read_labels(poly, "neighbour")
    boundary = read_boundary(poly)
    result["boundary"] = boundary
    result["wall_faces_2d"] = {name: boundary[name]["nFaces"] for name in ("main", "flap") if name in boundary}
    result["wall_distance"] = {name: wall_distance(points, faces, owner, neighbour, boundary[name])
                               for name in ("main", "flap") if name in boundary}
    edges = back_plane_edges(points, faces, boundary["sym"])
    walls = {}
    for name in ("main", "flap"):
        patch = boundary[name]
        segs = []
        for face in faces[patch["startFace"]:patch["startFace"] + patch["nFaces"]]:
            xyz = points[face]
            low = xyz[np.abs(xyz[:, 2] - points[:, 2].min()) < 1e-9][:, :2]
            if len(low) == 2:
                segs.append(low)
        walls[name] = np.array(segs)
    main_xy = np.concatenate(walls["main"])
    flap_xy = np.concatenate(walls["flap"])
    body = np.concatenate([main_xy, flap_xy])
    (bx0, by0), (bx1, by1) = body.min(axis=0), body.max(axis=0)
    te = main_xy[np.argmax(main_xy[:, 0])]
    views = [("Near body", (bx0 - 0.15, bx1 + 0.15, by0 - 0.25, by1 + 0.2)),
             ("Slot / main trailing edge", (te[0] - 0.08, te[0] + 0.08, te[1] - 0.07, te[1] + 0.05)),
             ("Domain", (-8, 12, -6, 6))]
    preview = output / f"mesh_preview_offset_{'m1' if offset < 0 else ('p1' if offset > 0 else '0')}.png"
    cells = stats["cells"]
    render(edges, walls, f"MESH_REFINEMENT_LEVEL_OFFSET={offset:+d}: {cells} cells, "
           f"main/flap wall faces {result['wall_faces_2d'].get('main')}/{result['wall_faces_2d'].get('flap')}",
           preview, views)
    result["preview"] = preview.name
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--evidence", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--reference-mesh-digest",
                        default="0bdba560ca08af6603c294d9053a730ef2c9825c2b6c4f2962aea799e760db2a")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    levels = [analyze_level(d, args.output) for d in sorted(args.evidence.glob("offset_*")) if d.is_dir()]
    levels.sort(key=lambda r: r["offset"])
    base = next((r for r in levels if r["offset"] == 0), None)
    for r in levels:
        r["matches_reference_mesh_digest"] = r["mesh_digest"] == args.reference_mesh_digest
        if base and "wall_distance" in r and "wall_distance" in base:
            ratio = np.mean([r["wall_distance"][n]["mean_m"] / base["wall_distance"][n]["mean_m"] for n in ("main", "flap")])
            r["estimated_mean_yplus"] = {"value": float(REFERENCE_MEAN_YPLUS * ratio), "distance_ratio_to_offset_0": float(ratio),
                                         "basis": "October 5 mean y+ 56.6117 scaled by wall-cell distance ratio; not measured"}
        if base and r["checkmesh"]["cells"] and base["checkmesh"]["cells"]:
            r["cell_ratio_to_offset_0"] = r["checkmesh"]["cells"] / base["checkmesh"]["cells"]
        faces = r.get("wall_faces_2d", {})
        r["reference_family_fingerprint"] = faces == REFERENCE_WALL_FACES
    analysis = {"scope": "mesh generation only; no primal, adjoint or CL", "reference_mesh_digest": args.reference_mesh_digest,
                "reference_wall_faces_2d": REFERENCE_WALL_FACES, "levels": levels}
    (args.output / "analysis.json").write_text(json.dumps(analysis, indent=2) + "\n")

    rows = ["| Offset | Cells (ratio) | hex/prism/poly | Max non-ortho [deg] | Max skewness | Max aspect | Min volume [m3] "
            "| Small-det. / concave cells | Failed checks | Main/flap wall faces | Layers main/flap (mean, % thick.) "
            "| Wall-cell distance main/flap mean [mm] | Est. mean y+ | Snappy [s] |",
            "|" + " --- |" * 14]
    for r in levels:
        c = r["checkmesh"]
        t = c["cell_types"]
        lay = c["snappy"]["layers"]
        layer_text = " / ".join(f"{lay[n]['mean_layers']:.2f}, {lay[n]['thickness_percent_of_target']:.0f}%" if n in lay else "n/a"
                                for n in ("main", "flap"))
        wd = r.get("wall_distance", {})
        rows.append(
            f"| {r['offset']:+d} | {c['cells']} ({r.get('cell_ratio_to_offset_0', float('nan')):.2f}) "
            f"| {t.get('hexahedra')}/{t.get('prisms')}/{t.get('polyhedra')} | {c['max_non_orthogonality_deg']:.2f} "
            f"| {c['max_skewness']:.3f} | {c['max_aspect_ratio']:.1f} | {c['min_volume_m3']:.3g} "
            f"| {c['small_determinant_cells']} / {c['concave_cells']} | {c['failed_checks']} "
            f"| {r.get('wall_faces_2d', {}).get('main')}/{r.get('wall_faces_2d', {}).get('flap')} | {layer_text} "
            f"| {wd.get('main', {}).get('mean_m', float('nan')) * 1e3:.3f} / {wd.get('flap', {}).get('mean_m', float('nan')) * 1e3:.3f} "
            f"| {r.get('estimated_mean_yplus', {}).get('value', float('nan')):.1f} "
            f"| {c['snappy']['finished_seconds']} |")
    (args.output / "stats_table.md").write_text("\n".join(rows) + "\n")
    print("\n".join(rows))


if __name__ == "__main__":
    sys.exit(main())
