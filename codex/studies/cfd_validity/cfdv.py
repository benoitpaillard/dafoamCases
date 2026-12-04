#!/usr/bin/env python3
"""Helpers for the codex CFD-validity study (domain, mesh, unsteady).

Runs inside the exact solver image. Subcommands:
  blockmesh  write a blockMeshDict whose inner block is the reference
             background (-8..12 x -6..6 m, 0.25 m cells) surrounded by graded
             blocks out to +-L, so snappy refines an identical inner lattice.
  snappydict write the snappyHexMeshDict for a refinement offset (any integer;
             reuses mesh/snappy_refinement.py shift_levels).
  setu       set U internalField (and inletValue) to the freestream at AOA.
  meshinfo   cells and wall-face counts of a case (JSON).
  samemesh   compare two polyMesh directories by content (headers ignored).
  result     condense a run_model case into result.json.
  clwindow   CL-window convergence label of a native forceCoeffs history.
  summarize  collect every case result into results.csv / results.json.
"""

from __future__ import annotations

import argparse
import csv
import glob
import gzip
import hashlib
import json
import math
import os
import re
import sys
from pathlib import Path

INNER_X = (-8.0, 12.0)
INNER_Y = (-6.0, 6.0)
INNER_N = (80, 48)
BASE = 0.25
REF_CL = 3.394693148763606
REF_MARGIN = 0.029035246192844255


# ----------------------------------------------------------------- blockMesh
def graded(length: float, first: float, r_target: float = 1.12):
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


def cmd_blockmesh(a):
    L = float(a.half)
    zt = float(a.z)
    if L <= max(abs(INNER_X[0]), INNER_X[1], INNER_Y[1]):
        raise SystemExit("half-size must exceed the reference inner block")
    xs = [-L, INNER_X[0], INNER_X[1], L]
    ys = [-L, INNER_Y[0], INNER_Y[1], L]
    nxl, gxl = graded(INNER_X[0] + L, BASE)
    nxr, gxr = graded(L - INNER_X[1], BASE)
    nyb, gyb = graded(INNER_Y[0] + L, BASE)
    nyt, gyt = graded(L - INNER_Y[1], BASE)
    nx = [nxl, INNER_N[0], nxr]
    gx = [1.0 / gxl, 1.0, gxr]
    ny = [nyb, INNER_N[1], nyt]
    gy = [1.0 / gyb, 1.0, gyt]
    verts = []
    idx = {}
    for k, z in enumerate((0.0, zt)):
        for j, y in enumerate(ys):
            for i, x in enumerate(xs):
                idx[(i, j, k)] = len(verts)
                verts.append(f"    ({x:.10g} {y:.10g} {z:g})")
    blocks, inlet, outlet, bottom, top, back, front, hole = [], [], [], [], [], [], [], []
    for j in range(3):
        for i in range(3):
            if a.ring and i == 1 and j == 1:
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
// cfd_validity study: reference inner block (-8..12 x -6..6, 0.25 m cells,
// identical lattice) inside graded blocks out to +-{L:g} m.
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
{patch('front', 'symmetry' if a.ring else 'patch', front)}
{patch('ringInner', 'patch', hole) if a.ring else ''}
);
mergePatchPairs ();
"""
    Path(a.output).write_text(text)
    print(json.dumps({"half_size_m": L, "cells_x": nx, "cells_y": ny,
                      "outer_last_cell_m": [BASE * gxl, BASE * gxr, BASE * gyb, BASE * gyt]}))


# ------------------------------------------------------------------- snappy
def cmd_snappydict(a):
    sys.path.insert(0, str(Path(a.case) / "mesh"))
    import snappy_refinement as sr  # noqa: E402

    template = Path(a.case) / "system" / "snappyHexMeshDict"
    text, levels = sr.shift_levels(template.read_text(), int(a.offset))
    if int(a.offset) != 0:
        text = f"// cfd_validity: snappy_refinement.shift_levels offset {a.offset}\n" + text
    if a.max_global_cells:
        text = re.sub(r"maxGlobalCells\s+\d+;", f"maxGlobalCells {int(a.max_global_cells)};", text)
        text = re.sub(r"maxLocalCells\s+\d+;", f"maxLocalCells {int(a.max_global_cells)};", text)
    Path(a.output).write_text(text)
    print(json.dumps(levels))


# ------------------------------------------------------------------------ U
def cmd_setu(a):
    aoa = math.radians(float(a.aoa))
    u = float(a.speed)
    vec = f"({u * math.cos(aoa):.12g} {u * math.sin(aoa):.12g} 0)"
    path = Path(a.file)
    text = path.read_text()
    text = re.sub(r"internalField\s+uniform\s+\([^)]*\);", f"internalField   uniform {vec};", text, count=1)
    if a.freestream:
        text = re.sub(r"inout\s*\{[^}]*\}",
                      f"inout {{ type freestreamVelocity; freestreamValue uniform {vec}; value uniform {vec}; }}",
                      text, count=1)
    path.write_text(text)


# ------------------------------------------------------------------ meshinfo
def read_foam(path: Path) -> str:
    gz = Path(str(path) + ".gz")
    if path.is_file():
        return path.read_text(errors="replace")
    if gz.is_file():
        with gzip.open(gz, "rt", errors="replace") as fh:
            return fh.read()
    raise FileNotFoundError(path)


def boundary_info(mesh_dir: Path):
    text = read_foam(mesh_dir / "boundary")
    out = {}
    for name, body in re.findall(r"\n\s*(\w+)\s*\{([^}]*)\}", text):
        nf = re.search(r"nFaces\s+(\d+);", body)
        if nf:
            out[name] = int(nf.group(1))
    return out


def body_after_header(text: str) -> str:
    end = text.find("}", text.find("FoamFile"))
    body = text[end + 1:] if end >= 0 else text
    body = re.sub(r"//.*", "", body)
    return " ".join(body.split())


def n_cells(mesh_dir: Path):
    owner = read_foam(mesh_dir / "owner")
    m = re.search(r"nCells:\s*(\d+)", owner)
    return int(m.group(1)) if m else None


def cmd_meshinfo(a):
    mesh = Path(a.case) / "constant" / "polyMesh"
    b = boundary_info(mesh)
    info = {"cells": n_cells(mesh), "wall_faces": {k: b.get(k) for k in ("main", "flap")},
            "boundary_faces": b}
    print(json.dumps(info))


def cmd_samemesh(a):
    res = {}
    for name in ("points", "faces", "owner", "neighbour", "boundary"):
        try:
            x = body_after_header(read_foam(Path(a.mesh_a) / name))
            y = body_after_header(read_foam(Path(a.mesh_b) / name))
            res[name] = hashlib.sha256(x.encode()).hexdigest() == hashlib.sha256(y.encode()).hexdigest()
        except FileNotFoundError as exc:
            res[name] = f"missing: {exc}"
    res["identical"] = all(v is True for v in res.values())
    print(json.dumps(res))


# -------------------------------------------------------------------- result
def cmd_result(a):
    case = Path(a.case)
    meta = json.loads(Path(a.meta).read_text()) if a.meta and Path(a.meta).is_file() else {}
    out = dict(meta)
    base = case / "logs" / "baseline.json"
    if base.is_file():
        r = json.loads(base.read_text())
        keep = ("CL", "CD", "aoa_deg", "stall_probe_aoa_deg", "stall_probe_CL", "lift_slope_margin",
                "main_separation", "flap_separation", "mesh_nonortho", "mesh_skewness")
        out.update({k: r.get(k) for k in keep})
        stops = r.get("primal_stops") or []
        out["primal_stops"] = [
            {k: s.get(k) for k in ("scenario", "criterion", "iterations", "cumulative_iterations",
                                     "accepted", "basis", "reason") if k in s} for s in stops]
        out["status"] = "ok"
        # DAFoam accepts a cap stop when min residual < tol * primalMinResTolDiff (1e-5):
        # flag every solve that reached the iteration cap as not residual-converged.
        log = case / "logs" / "run_model.log"
        if log.is_file():
            ends, t = [], None
            for line in log.read_text(errors="replace").splitlines():
                if line.startswith("Time = "):
                    t = line.split()[2]
                elif line.strip() == "End" and t is not None:
                    ends.append(int(float(t)))
            solves = [e for e in ends if e > 0]
            out["solve_iterations"] = solves
            cap = int(meta.get("iteration_cap") or 8000)
            if any(e >= cap for e in solves):
                out["status"] = "cap_not_residual_converged"
    else:
        out["status"] = "no_result"
        log = case / "logs" / "run_model.log"
        if log.is_file():
            text = log.read_text(errors="replace")
            for key in ("CL", "CD", "mainSeparation", "flapSeparation"):
                vals = [float(v) for v in re.findall(rf"^{key}: (\S+) final", text, re.M)]
                if vals:
                    tail = vals[-max(1, len(vals) // 5):]
                    out[f"{key}_last_iter"] = vals[-1]
                    out[f"{key}_tail_min"], out[f"{key}_tail_max"] = min(tail), max(tail)
            res = re.findall(r"Primal min residual (\S+)", text)
            if res:
                out["primal_min_residual"] = float(res[-1])
                out["status"] = "not_converged_at_cap"
            out["iterations_logged"] = len(re.findall(r"^Time = ", text, re.M))
    try:
        mesh = case / "constant" / "polyMesh"
        b = boundary_info(mesh)
        out["cells"] = n_cells(mesh)
        out["wall_faces_main"] = b.get("main")
        out["wall_faces_flap"] = b.get("flap")
    except Exception as exc:  # noqa: BLE001
        out["mesh_info_error"] = str(exc)
    if out.get("CL") is not None and meta.get("compare_reference"):
        out["dCL_vs_oct5"] = out["CL"] - REF_CL
        if out.get("lift_slope_margin") is not None:
            out["dmargin_vs_oct5"] = out["lift_slope_margin"] - REF_MARGIN
    Path(a.output).write_text(json.dumps(out, indent=2) + "\n")
    print(json.dumps(out))


# ------------------------------------------------------------------ clwindow
def load_coeffs(case: Path):
    rows = {}
    for f in sorted(glob.glob(str(case / "postProcessing" / "forceCoeffs" / "*" / "coefficient*.dat"))):
        header = None
        for line in open(f):
            if line.startswith("#"):
                cols = line[1:].split()
                if cols and cols[0] == "Time":
                    header = cols
                continue
            if header is None:
                continue
            vals = line.split()
            if len(vals) != len(header):
                continue
            d = dict(zip(header, map(float, vals)))
            rows[d["Time"]] = d
    return [rows[t] for t in sorted(rows)]


def cmd_clwindow(a):
    rows = load_coeffs(Path(a.case))
    out = {"samples": len(rows)}
    if not rows:
        out["label"] = "no_data"
    else:
        t = [r["Time"] for r in rows]
        cl = [r["Cl"] for r in rows]
        cd = [r["Cd"] for r in rows]
        if a.unsteady:
            t_end = t[-1]
            sel = [i for i, x in enumerate(t) if x >= t_end * (1.0 - a.fraction)]
        else:
            sel = [i for i, x in enumerate(t) if x > t[-1] - a.window]
        w_cl = [cl[i] for i in sel]
        w_t = [t[i] for i in sel]
        mean = sum(w_cl) / len(w_cl)
        std = (sum((c - mean) ** 2 for c in w_cl) / len(w_cl)) ** 0.5
        tm = sum(w_t) / len(w_t)
        den = sum((x - tm) ** 2 for x in w_t) or 1.0
        slope = sum((x - tm) * (c - mean) for x, c in zip(w_t, w_cl)) / den
        out.update({"last_time": t[-1], "CL_last": cl[-1], "CD_last": cd[-1], "CL_mean": mean,
                    "CL_std": std, "CL_min": min(w_cl), "CL_max": max(w_cl),
                    "CD_mean": sum(cd[i] for i in sel) / len(sel),
                    "CD_min": min(cd[i] for i in sel), "CD_max": max(cd[i] for i in sel),
                    "CL_slope_per_unit": slope, "window_samples": len(sel)})
        if not a.unsteady:
            ok = (len(sel) >= 8 and std / max(1.0, abs(mean)) <= 1e-4
                  and abs(slope) / max(1.0, abs(mean)) <= 1e-7 and t[-1] - t[0] >= a.window)
            out["label"] = "converged" if ok else "not_converged"
        else:
            out["label"] = "statistics"
    if a.output:
        Path(a.output).write_text(json.dumps(out, indent=2) + "\n")
    print(json.dumps(out))
    if not a.unsteady and out.get("label") == "converged":
        sys.exit(0)
    sys.exit(0 if a.unsteady else 1)


# ----------------------------------------------------------------- summarize
def cmd_summarize(a):
    root = Path(a.root)
    rows = []
    for f in sorted(root.glob("cases/*/result.json")):
        try:
            rows.append(json.loads(f.read_text()))
        except Exception:  # noqa: BLE001
            continue
    cols = ["case", "phase", "solver", "mesh", "domain_half_m", "bc", "refinement_offset", "aoa_deg", "status",
            "cells", "wall_faces_main", "wall_faces_flap", "CL", "CD", "stall_probe_aoa_deg",
            "stall_probe_CL", "lift_slope_margin", "main_separation", "flap_separation",
            "dCL_vs_oct5", "dmargin_vs_oct5", "CL_last_iter", "CL_tail_min", "CL_tail_max",
            "mainSeparation_last_iter", "primal_min_residual", "label", "CL_mean", "CL_min", "CL_max", "CD_mean",
            "CD_min", "CD_max", "wall_seconds"]
    with open(root / "results.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow(r)
    fit = {}
    for family in ("snappy", "mantle"):
        dom = [r for r in rows if r.get("phase") == "domain" and r.get("CL") is not None
               and r.get("status") == "ok" and r.get("domain_half_m")
               and str(r.get("domain_half_m")).replace(".", "").isdigit()
               and r.get("bc", "inletOutlet") == "inletOutlet"
               and (str(r.get("case", "")).startswith("m_") == (family == "mantle"))]
        for key in ("CL", "CD", "lift_slope_margin"):
            pts = [(1.0 / float(r["domain_half_m"]), float(r[key])) for r in dom if r.get(key) is not None]
            if len(pts) >= 2:
                n = len(pts)
                mx = sum(p[0] for p in pts) / n
                my = sum(p[1] for p in pts) / n
                sxx = sum((p[0] - mx) ** 2 for p in pts) or 1e-30
                k = sum((p[0] - mx) * (p[1] - my) for p in pts) / sxx
                fit.setdefault(family, {})[key] = {"inf": my - k * mx, "k_m": k, "points": n}
    (root / "results.json").write_text(json.dumps({"cases": rows, "domain_fit_1_over_L": fit}, indent=2) + "\n")
    print(json.dumps(fit))


def main():
    p = argparse.ArgumentParser()
    s = p.add_subparsers(dest="cmd", required=True)
    b = s.add_parser("blockmesh"); b.add_argument("--half", required=True); b.add_argument("--output", required=True)
    b.add_argument("--z", default="0.5"); b.add_argument("--ring", action="store_true")
    b.set_defaults(fn=cmd_blockmesh)
    b = s.add_parser("snappydict"); b.add_argument("--case", required=True); b.add_argument("--offset", required=True)
    b.add_argument("--output", required=True); b.add_argument("--max-global-cells", type=int)
    b.set_defaults(fn=cmd_snappydict)
    b = s.add_parser("setu"); b.add_argument("--file", required=True); b.add_argument("--aoa", required=True)
    b.add_argument("--speed", default="50"); b.add_argument("--freestream", action="store_true")
    b.set_defaults(fn=cmd_setu)
    b = s.add_parser("meshinfo"); b.add_argument("--case", required=True); b.set_defaults(fn=cmd_meshinfo)
    b = s.add_parser("samemesh"); b.add_argument("mesh_a"); b.add_argument("mesh_b"); b.set_defaults(fn=cmd_samemesh)
    b = s.add_parser("result"); b.add_argument("--case", required=True); b.add_argument("--meta")
    b.add_argument("--output", required=True); b.set_defaults(fn=cmd_result)
    b = s.add_parser("clwindow"); b.add_argument("--case", required=True); b.add_argument("--window", type=float, default=500)
    b.add_argument("--unsteady", action="store_true"); b.add_argument("--fraction", type=float, default=0.5)
    b.add_argument("--output"); b.set_defaults(fn=cmd_clwindow)
    b = s.add_parser("summarize"); b.add_argument("--root", required=True); b.set_defaults(fn=cmd_summarize)
    a = p.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
