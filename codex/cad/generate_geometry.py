#!/usr/bin/env python3
"""Generate or refresh two-element CAD surfaces and FFD blocks."""

import argparse
from pathlib import Path
import json
import math
import numpy as np


ROOT = Path(__file__).resolve().parents[1]
CAD_DIR = ROOT / "cad"
SURFACE_DIR = ROOT / "constant" / "triSurface"
FFD_DIR = ROOT / "FFD"
SPAN_FOR_SNAPPY = 0.5
FINAL_SPAN = 0.1
BASELINE_FLAP_ANGLE_DEG = -15.0
BASELINE_FLAP_ORIGIN = (0.76, -0.040)
# Standard NACA four-digit open trailing-edge thickness is 0.252% chord.
# A finite edge prevents upper/lower prism layers from pinching together.
TRAILING_EDGE_THICKNESS_RATIO = 0.00252
FFD_PROFILE_PADDING_RATIO = 0.02
MAIN_FFD_BASE_BOUNDS = (-0.035, 0.835, -0.105, 0.105)
FLAP_FFD_BASE_BOUNDS = (-0.030, 0.350, -0.060, 0.060)
# No surface point may lie inside both FFD boxes: pyGeo embeds such a point in whichever volume the previous
# point used, so its parent box depends on point order and hence on the MPI decomposition (November 11, 2026
# chain check: a main trailing-edge node followed the flap on 16 ranks). The lattice edge facing the
# neighbouring element is a straight sloped line (collinear control points keep the B-spline edge exactly on
# it), placed with at least this fraction of the profile padding to both elements.
FFD_SEPARATION_CLEARANCE_RATIO = 0.5
FFD_SEPARATION_MAX_GROWTH_RATIO = 1.0


def naca4(code, n=181, closed_te=True):
    """Return a counter-clockwise NACA four-digit profile."""
    if len(code) != 4 or not code.isdigit():
        raise ValueError(f"Expected a four-digit NACA code, got {code!r}")
    m = int(code[0]) / 100.0
    p = int(code[1]) / 10.0
    t = int(code[2:]) / 100.0
    beta = np.linspace(0.0, math.pi, n)
    x = 0.5 * (1.0 - np.cos(beta))
    a4 = -0.1036 if closed_te else -0.1015
    yt = 5.0 * t * (
        0.2969 * np.sqrt(np.maximum(x, 0.0))
        - 0.1260 * x
        - 0.3516 * x**2
        + 0.2843 * x**3
        + a4 * x**4
    )
    yc = np.zeros_like(x)
    dyc = np.zeros_like(x)
    if m > 0.0 and p > 0.0:
        fore = x < p
        yc[fore] = m / p**2 * (2.0 * p * x[fore] - x[fore] ** 2)
        dyc[fore] = 2.0 * m / p**2 * (p - x[fore])
        aft = ~fore
        yc[aft] = m / (1.0 - p) ** 2 * (
            (1.0 - 2.0 * p) + 2.0 * p * x[aft] - x[aft] ** 2
        )
        dyc[aft] = 2.0 * m / (1.0 - p) ** 2 * (p - x[aft])
    theta = np.arctan(dyc)
    xu = x - yt * np.sin(theta)
    yu = yc + yt * np.cos(theta)
    xl = x + yt * np.sin(theta)
    yl = yc - yt * np.cos(theta)
    # TE -> upper -> LE -> lower -> TE; omit the duplicated LE.
    return np.column_stack(
        [np.concatenate((xu[::-1], xl[1:])), np.concatenate((yu[::-1], yl[1:]))]
    )


def transform(points, chord, origin, angle_deg):
    pts = np.asarray(points, dtype=float) * chord
    theta = math.radians(angle_deg)
    rotation = np.array([[math.cos(theta), -math.sin(theta)], [math.sin(theta), math.cos(theta)]])
    return pts @ rotation.T + np.asarray(origin)


def write_dat(path, points, title):
    with path.open("w", encoding="utf-8") as stream:
        stream.write(f"{title}\n")
        np.savetxt(stream, points, fmt="%.12e")


def normal(a, b, c):
    value = np.cross(b - a, c - a)
    mag = np.linalg.norm(value)
    return value / mag if mag > 0.0 else value


def write_sidewall_stl(path, name, profile, span):
    """Write the extruded profile side wall used directly by snappyHexMesh."""
    triangles = []
    for i in range(len(profile)):
        j = (i + 1) % len(profile)
        p0 = np.array([profile[i, 0], profile[i, 1], 0.0])
        p1 = np.array([profile[j, 0], profile[j, 1], 0.0])
        q0 = p0 + np.array([0.0, 0.0, span])
        q1 = p1 + np.array([0.0, 0.0, span])
        # Coincident closure points otherwise emit two zero-area triangles,
        # which confuse surfaceFeatureExtract and prism-layer extrusion.
        if np.linalg.norm(p1 - p0) < 1.0e-14:
            continue
        triangles.extend(((p0, p1, q1), (p0, q1, q0)))
    with path.open("w", encoding="ascii") as stream:
        stream.write(f"solid {name}\n")
        for tri in triangles:
            nvec = normal(*tri)
            stream.write(f"  facet normal {nvec[0]:.9e} {nvec[1]:.9e} {nvec[2]:.9e}\n")
            stream.write("    outer loop\n")
            for vertex in tri:
                stream.write(f"      vertex {vertex[0]:.12e} {vertex[1]:.12e} {vertex[2]:.12e}\n")
            stream.write("    endloop\n  endfacet\n")
        stream.write(f"endsolid {name}\n")


def ffd_block(local_bounds, nx, angle_deg=0.0, origin=(0.0, 0.0), edges=None):
    """Plot3D lattice (nx, 2, 2, 3) in the box frame; ``edges`` gives straight lower/upper edges.

    ``edges`` maps "lower"/"upper" to (slope, intercept) in the local frame; by default both edges are flat
    at ymin/ymax. Collinear control points keep each B-spline edge exactly on its line.
    """
    xmin, xmax, ymin, ymax = local_bounds
    edges = edges or {}
    lower = edges.get("lower", (0.0, ymin))
    upper = edges.get("upper", (0.0, ymax))
    xvals = np.linspace(xmin, xmax, nx)
    zvals = np.array([0.0, FINAL_SPAN])
    points = np.zeros((nx, 2, 2, 3))
    theta = math.radians(angle_deg)
    rotation = np.array([[math.cos(theta), -math.sin(theta)], [math.sin(theta), math.cos(theta)]])
    for i, xval in enumerate(xvals):
        for j, (slope, intercept) in enumerate((lower, upper)):
            yval = slope * xval + intercept
            xy = np.array([xval, yval]) @ rotation.T + np.asarray(origin)
            for k, zval in enumerate(zvals):
                points[i, j, k] = [xy[0], xy[1], zval]
    return points


def to_local(points, origin, angle_deg):
    theta = math.radians(angle_deg)
    rotation = np.array([[math.cos(theta), -math.sin(theta)], [math.sin(theta), math.cos(theta)]])
    return (np.asarray(points, dtype=float) - np.asarray(origin, dtype=float)) @ rotation


def inside_box(local, bounds, edges):
    """Exact membership in a box footprint whose edges are straight (local frame)."""
    xmin, xmax, ymin, ymax = bounds
    lower = edges.get("lower", (0.0, ymin))
    upper = edges.get("upper", (0.0, ymax))
    x, y = local[:, 0], local[:, 1]
    return (x >= xmin) & (x <= xmax) & (y >= lower[0] * x + lower[1]) & (y <= upper[0] * x + upper[1])


def _fit_facing_edge(own, other, xmin, xmax, side, rect_bound, clearance, allow_growth):
    """Straight edge between ``own`` and the neighbour points ``other`` (local frame).

    side "lower": the neighbour lies below the element. Maximizes the smaller of the two slacks beyond
    ``clearance``; without ``allow_growth`` the edge may only cut into the rectangle. Returns
    (slope, intercept, extra) or None when no neighbour point lies within [xmin, xmax].
    """
    sign = 1.0 if side == "lower" else -1.0
    other = other[(other[:, 0] >= xmin) & (other[:, 0] <= xmax)]
    if other.size == 0:
        return None
    slopes = np.linspace(-1.5, 1.5, 30001)[:, None]
    b_high = np.min(sign * own[:, 1] - clearance - slopes * own[:, 0], axis=1)
    b_neighbour = np.max(sign * other[:, 1] + clearance - slopes * other[:, 0], axis=1)
    limit = sign * rect_bound
    if allow_growth:
        limit -= FFD_SEPARATION_MAX_GROWTH_RATIO * abs(rect_bound)
    b_rect = np.maximum(limit - slopes[:, 0] * xmin, limit - slopes[:, 0] * xmax)
    b = np.minimum(np.maximum(0.5 * (b_high + b_neighbour), b_rect), b_high)
    extra = np.minimum(b_high - b, b - b_neighbour)
    extra[b < b_rect - 1.0e-15] = -np.inf
    k = int(np.argmax(extra))
    return sign * float(slopes[k, 0]), sign * float(b[k]), float(extra[k])


def separate_box(own_local, other_local, bounds, padding):
    """Return (bounds, edges, record) so that no neighbour point lies inside the own box."""
    own_local = np.asarray(own_local, dtype=float)
    other_local = np.asarray(other_local, dtype=float)
    xmin, xmax, ymin, ymax = bounds
    if not np.any(inside_box(other_local, bounds, {})):
        return bounds, {}, {"facing_edge": None, "neighbour_points_inside": 0}
    candidates = other_local[inside_box(other_local, bounds, {})]
    side = "lower" if np.mean(candidates[:, 1]) < np.mean(own_local[:, 1]) else "upper"
    downstream = np.mean(candidates[:, 0]) > np.mean(own_local[:, 0])
    tight = (xmin, min(xmax, float(own_local[:, 0].max()) + padding)) if downstream else \
        (max(xmin, float(own_local[:, 0].min()) - padding), xmax)
    clearance = FFD_SEPARATION_CLEARANCE_RATIO * padding
    rect_bound = ymin if side == "lower" else ymax
    for (x0, x1), grow in (((xmin, xmax), False), (tight, False), (tight, True)):
        fit = _fit_facing_edge(own_local, other_local, x0, x1, side, rect_bound, clearance, grow)
        new_bounds = (x0, x1, ymin, ymax)
        if fit is None:
            return new_bounds, {}, {"facing_edge": None, "neighbour_points_inside": 0}
        slope, intercept, extra = fit
        if extra >= 0.0:
            edges = {side: (slope, intercept)}
            if np.any(inside_box(other_local, new_bounds, edges)):
                continue
            return new_bounds, edges, {
                "facing_edge": side, "slope": slope, "intercept_m": intercept,
                "required_clearance_m": clearance, "achieved_clearance_m": clearance + extra,
                "facing_x_bound_tightened": (x0, x1) != (xmin, xmax), "rectangle_grown": grow,
                "neighbour_points_inside": 0,
            }
    raise RuntimeError("FFD boxes cannot be separated: a neighbouring profile point stays inside the box")


def enclosing_ffd_bounds(profile, chord, origin, angle_deg, base_bounds):
    """Expand an FFD box so every preserved CAD point remains embedded."""
    theta = math.radians(angle_deg)
    rotation = np.array(
        [[math.cos(theta), -math.sin(theta)], [math.sin(theta), math.cos(theta)]]
    )
    local = (np.asarray(profile, dtype=float) - np.asarray(origin, dtype=float)) @ rotation
    padding = FFD_PROFILE_PADDING_RATIO * float(chord)
    xmin, xmax, ymin, ymax = map(float, base_bounds)
    bounds = (
        min(xmin, float(np.min(local[:, 0])) - padding),
        max(xmax, float(np.max(local[:, 0])) + padding),
        min(ymin, float(np.min(local[:, 1])) - padding),
        max(ymax, float(np.max(local[:, 1])) + padding),
    )
    clearance = np.min(
        np.column_stack(
            (
                local[:, 0] - bounds[0],
                bounds[1] - local[:, 0],
                local[:, 1] - bounds[2],
                bounds[3] - local[:, 1],
            )
        ),
        axis=0,
    )
    if float(np.min(clearance)) <= 0.0:
        raise RuntimeError("Generated FFD bounds do not enclose every CAD point")
    return bounds, clearance


def build_ffd(main_profile, flap_profile, main_metadata, flap_metadata):
    """Main and flap FFD lattices whose footprints enclose their own profile and exclude the other one."""
    frames = {
        "main": (tuple(main_metadata.get("origin_m", [0.0, 0.0])), float(main_metadata.get("angle_deg", 0.0)),
                 float(main_metadata["chord_m"]), MAIN_FFD_BASE_BOUNDS, 8, np.asarray(main_profile, dtype=float)),
        "flap": (tuple(float(v) for v in flap_metadata["origin_m"]), float(flap_metadata["angle_deg"]),
                 float(flap_metadata["chord_m"]), FLAP_FFD_BASE_BOUNDS, 6, np.asarray(flap_profile, dtype=float)),
    }
    profiles = {name: frame[5] for name, frame in frames.items()}
    # Embedded point sets also include the GeoGrad prism cap centres (profile point centroids).
    probes = {name: np.vstack([profile, profile.mean(axis=0)]) for name, profile in profiles.items()}
    blocks, envelope = [], {"profile_padding_ratio": FFD_PROFILE_PADDING_RATIO,
                            "separation_clearance_ratio": FFD_SEPARATION_CLEARANCE_RATIO}
    boxes = {}
    for name, (origin, angle, chord, base, nx, profile) in frames.items():
        other = "flap" if name == "main" else "main"
        bounds, clearance = enclosing_ffd_bounds(profile, chord, origin, angle, base)
        padding = FFD_PROFILE_PADDING_RATIO * chord
        bounds, edges, record = separate_box(
            to_local(profile, origin, angle), to_local(probes[other], origin, angle), bounds, padding)
        own_local = to_local(probes[name], origin, angle)
        if not np.all(inside_box(own_local, bounds, edges)):
            raise RuntimeError(f"{name} FFD box no longer encloses its own profile")
        boxes[name] = (origin, angle, bounds, edges)
        blocks.append(ffd_block(bounds, nx=nx, angle_deg=angle, origin=origin, edges=edges))
        envelope[f"{name}_local_bounds_m"] = list(bounds)
        envelope[f"{name}_min_clearance_m"] = float(np.min(clearance))
        envelope[f"{name}_edges"] = {side: list(line) for side, line in edges.items()}
        envelope[f"{name}_separation"] = record
    overlap = {}
    for name, (origin, angle, bounds, edges) in boxes.items():
        other = "flap" if name == "main" else "main"
        overlap[f"{other}_points_in_{name}_box"] = int(np.sum(
            inside_box(to_local(probes[other], origin, angle), bounds, edges)))
    if any(overlap.values()):
        raise RuntimeError(f"FFD boxes overlap embedded points: {overlap}")
    envelope["cross_membership"] = overlap
    envelope["all_profile_points_embedded"] = True
    return blocks, envelope


def write_plot3d(path, blocks):
    with path.open("w", encoding="ascii") as stream:
        stream.write(f"{len(blocks)}\n")
        stream.write(" ".join(f"{b.shape[0]} {b.shape[1]} {b.shape[2]}" for b in blocks) + "\n")
        for block in blocks:
            for component in range(3):
                values = []
                for k in range(block.shape[2]):
                    for j in range(block.shape[1]):
                        for i in range(block.shape[0]):
                            values.append(f"{block[i, j, k, component]:.12e}")
                stream.write(" ".join(values) + "\n")


def minimum_profile_distance(first, second):
    # Dense baseline diagnostic only; optimization uses a differentiable tri-surface constraint.
    deltas = first[:, None, :] - second[None, :, :]
    return float(np.sqrt(np.min(np.sum(deltas * deltas, axis=2))))


def regularize_trailing_edge(profile, chord, origin, angle_deg):
    """Open a coincident TE smoothly to the standard finite NACA thickness."""
    points = np.asarray(profile, dtype=float).copy()
    theta = math.radians(angle_deg)
    rotation = np.array(
        [[math.cos(theta), -math.sin(theta)], [math.sin(theta), math.cos(theta)]]
    )
    local = (points - np.asarray(origin, dtype=float)) @ rotation
    target = TRAILING_EDGE_THICKNESS_RATIO * float(chord)
    current = abs(float(local[0, 1] - local[-1, 1]))
    if current >= 0.95 * target:
        return points, False, current

    le_index = int(np.argmin(local[:, 0]))
    te_x = 0.5 * (local[0, 0] + local[-1, 0])
    blend_start = te_x - 0.05 * float(chord)
    blend = np.clip((local[:, 0] - blend_start) / (te_x - blend_start), 0.0, 1.0)
    blend = blend * blend * (3.0 - 2.0 * blend)
    opening = 0.5 * (target - current) * blend

    # Profiles are ordered TE -> upper -> LE -> lower -> TE.
    local[: le_index + 1, 1] += opening[: le_index + 1]
    local[le_index + 1 :, 1] -= opening[le_index + 1 :]
    repaired = local @ rotation.T + np.asarray(origin, dtype=float)
    actual = float(np.linalg.norm(repaired[0] - repaired[-1]))
    return repaired, True, actual


def parse_args():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--preserve-profiles",
        action="store_true",
        help="reuse cad/main.dat, cad/flap.dat, and cad/geometry.json instead of restoring NACA profiles",
    )
    parser.add_argument(
        "--operating-aoa",
        type=float,
        help="store an operating angle without changing the physical CAD",
    )
    parser.add_argument(
        "--ffd-only",
        action="store_true",
        help="write only the FFD for --cad-dir (main.dat, flap.dat, geometry.json) to --ffd-output",
    )
    parser.add_argument("--cad-dir", type=Path, help="CAD directory read by --ffd-only")
    parser.add_argument("--ffd-output", type=Path, help="Plot3D file written by --ffd-only")
    return parser.parse_args()


def ffd_only(cad_dir, output):
    """Regenerate only the FFD of an existing CAD directory; the CAD itself is not touched."""
    metadata = json.loads((cad_dir / "geometry.json").read_text(encoding="utf-8"))
    main_profile = np.loadtxt(cad_dir / "main.dat", skiprows=1)
    flap_profile = np.loadtxt(cad_dir / "flap.dat", skiprows=1)
    blocks, envelope = build_ffd(main_profile, flap_profile, metadata["main"], metadata["flap"])
    output.parent.mkdir(parents=True, exist_ok=True)
    write_plot3d(output, blocks)
    return envelope


def main():
    args = parse_args()
    if args.ffd_only:
        if args.cad_dir is None or args.ffd_output is None:
            raise SystemExit("--ffd-only needs --cad-dir and --ffd-output")
        print(json.dumps(ffd_only(args.cad_dir, args.ffd_output), indent=2))
        return
    CAD_DIR.mkdir(parents=True, exist_ok=True)
    SURFACE_DIR.mkdir(parents=True, exist_ok=True)
    FFD_DIR.mkdir(parents=True, exist_ok=True)

    if args.preserve_profiles:
        metadata = json.loads((CAD_DIR / "geometry.json").read_text(encoding="utf-8"))
        main_profile = np.loadtxt(CAD_DIR / "main.dat", skiprows=1)
        flap_profile = np.loadtxt(CAD_DIR / "flap.dat", skiprows=1)
    else:
        main_profile = transform(
            naca4("2412", closed_te=False), chord=0.80, origin=(0.0, 0.0), angle_deg=0.0
        )
        flap_profile = transform(
            naca4("2412", closed_te=False),
            chord=0.32,
            origin=BASELINE_FLAP_ORIGIN,
            angle_deg=BASELINE_FLAP_ANGLE_DEG,
        )
        metadata = {
            "reference_chord_m": 1.0,
            "final_span_m": FINAL_SPAN,
            "operating_aoa_deg": 2.0,
            "main": {
                "profile": "NACA2412",
                "chord_m": 0.80,
                "origin_m": [0.0, 0.0],
                "angle_deg": 0.0,
            },
            "flap": {
                "profile": "NACA2412",
                "chord_m": 0.32,
                "origin_m": list(BASELINE_FLAP_ORIGIN),
                "angle_deg": BASELINE_FLAP_ANGLE_DEG,
                "reference_origin_m": list(BASELINE_FLAP_ORIGIN),
                "reference_angle_deg": BASELINE_FLAP_ANGLE_DEG,
            },
        }

    flap_metadata = metadata["flap"]
    flap_origin = tuple(float(value) for value in flap_metadata["origin_m"])
    flap_angle = float(flap_metadata["angle_deg"])
    flap_metadata.setdefault("reference_origin_m", list(BASELINE_FLAP_ORIGIN))
    flap_metadata.setdefault("reference_angle_deg", BASELINE_FLAP_ANGLE_DEG)
    metadata.setdefault("operating_aoa_deg", 2.0)
    if args.operating_aoa is not None:
        metadata["operating_aoa_deg"] = float(args.operating_aoa)

    main_metadata = metadata["main"]
    main_profile, main_repaired, main_te_thickness = regularize_trailing_edge(
        main_profile,
        main_metadata["chord_m"],
        main_metadata.get("origin_m", [0.0, 0.0]),
        main_metadata.get("angle_deg", 0.0),
    )
    flap_profile, flap_repaired, flap_te_thickness = regularize_trailing_edge(
        flap_profile,
        flap_metadata["chord_m"],
        flap_origin,
        flap_angle,
    )
    main_metadata["trailing_edge_thickness_m"] = main_te_thickness
    flap_metadata["trailing_edge_thickness_m"] = flap_te_thickness
    metadata["trailing_edge_regularized"] = bool(
        metadata.get("trailing_edge_regularized", False) or main_repaired or flap_repaired
    )

    write_dat(CAD_DIR / "main.dat", main_profile, "NACA2412_main_c0.80")
    write_dat(CAD_DIR / "flap.dat", flap_profile, "two_element_flap")
    write_sidewall_stl(SURFACE_DIR / "main.stl", "main", main_profile, SPAN_FOR_SNAPPY)
    write_sidewall_stl(SURFACE_DIR / "flap.stl", "flap", flap_profile, SPAN_FOR_SNAPPY)

    blocks, metadata["ffd_envelope"] = build_ffd(main_profile, flap_profile, main_metadata, flap_metadata)
    write_plot3d(FFD_DIR / "twoElementFFD.xyz", blocks)

    metadata["baseline_nearest_vertex_distance_m"] = minimum_profile_distance(
        main_profile, flap_profile
    )
    metadata["geometry_source"] = "preserved_profiles" if args.preserve_profiles else "analytic_naca"
    (CAD_DIR / "geometry.json").write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(metadata, indent=2))


if __name__ == "__main__":
    main()
