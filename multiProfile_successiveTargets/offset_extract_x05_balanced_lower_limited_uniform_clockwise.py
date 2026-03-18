#!/usr/bin/env python3
"""
Read a 2-column XY contour, build an outward offset curve, and extract points
that are exactly symmetric about the vertical axis x = axis_x.

Constraints kept from offset_extract_x05_balanced_lower_limited.py
---------------------------------------------------------------
- exact symmetry about x = axis_x
- same number of point pairs above and below the profile
- lower extracted points are limited to x in [lower_x_min, lower_x_max]
- upper and lower do NOT need matching x coordinates

Changes in this version
-----------------------
- the upper and lower sampled points are now spaced uniformly along the FULL
  symmetric branch, so the central gap matches the other point spacings
- exports a raw clockwise XY contour built from the extracted points,
  starting at the minimum x coordinate

Important note
--------------
For a generic profile, exact symmetry about x = axis_x and "all extracted
points lying on the true offset curve on both left and right sides" are usually
incompatible.

This script therefore guarantees:
- the RIGHT points lie on the real offset curve
- the LEFT points are the exact mirror of the RIGHT points

Example
-------
python offset_extract_x05_balanced_lower_limited_uniform_clockwise.py profile0 \
    --offset 0.07 \
    --n-pairs 40 \
    --axis-x 0.5 \
    --lower-x-min 0.1 \
    --lower-x-max 0.9 \
    --prefix profile0_x05_uniform_clockwise \
    --plot
"""

from __future__ import annotations

import argparse
import csv
from pathlib import Path

import numpy as np


def read_xy_file(path: Path) -> np.ndarray:
    pts = []
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            s = line.strip()
            if not s or s.startswith("#"):
                continue
            s = s.replace(",", " ")
            parts = s.split()
            if len(parts) < 2:
                continue
            try:
                x = float(parts[0])
                y = float(parts[1])
            except ValueError:
                continue
            pts.append((x, y))
    if len(pts) < 4:
        raise ValueError("Not enough valid XY points in input file.")
    return np.asarray(pts, dtype=float)


def ensure_closed(poly: np.ndarray) -> np.ndarray:
    if np.linalg.norm(poly[0] - poly[-1]) < 1e-12:
        return poly.copy()
    return np.vstack([poly, poly[0]])


def remove_duplicate_successive(poly: np.ndarray, tol: float = 1e-12) -> np.ndarray:
    keep = [0]
    for i in range(1, len(poly)):
        if np.linalg.norm(poly[i] - poly[keep[-1]]) > tol:
            keep.append(i)
    out = poly[keep]
    if len(out) >= 2 and np.linalg.norm(out[0] - out[-1]) < tol:
        out = out[:-1]
    return out


def polygon_signed_area(poly_closed: np.ndarray) -> float:
    x = poly_closed[:, 0]
    y = poly_closed[:, 1]
    return 0.5 * np.sum(x[:-1] * y[1:] - x[1:] * y[:-1])


def line_intersection(
    p1: np.ndarray, p2: np.ndarray, p3: np.ndarray, p4: np.ndarray
) -> np.ndarray | None:
    x1, y1 = p1
    x2, y2 = p2
    x3, y3 = p3
    x4, y4 = p4
    den = (x1 - x2) * (y3 - y4) - (y1 - y2) * (x3 - x4)
    if abs(den) < 1e-14:
        return None
    px = ((x1 * y2 - y1 * x2) * (x3 - x4) - (x1 - x2) * (x3 * y4 - y3 * x4)) / den
    py = ((x1 * y2 - y1 * x2) * (y3 - y4) - (y1 - y2) * (x3 * y4 - y3 * x4)) / den
    return np.array([px, py], dtype=float)


def offset_closed_polygon(poly_in: np.ndarray, offset: float) -> np.ndarray:
    poly = ensure_closed(remove_duplicate_successive(poly_in))
    n = len(poly) - 1
    area = polygon_signed_area(poly)

    out = []
    for i in range(n):
        p_prev = poly[(i - 1) % n]
        p = poly[i]
        p_next = poly[(i + 1) % n]

        t1 = p - p_prev
        t2 = p_next - p
        n1_len = np.linalg.norm(t1)
        n2_len = np.linalg.norm(t2)
        if n1_len < 1e-14 or n2_len < 1e-14:
            continue
        t1 = t1 / n1_len
        t2 = t2 / n2_len

        if area > 0:
            nn1 = np.array([t1[1], -t1[0]])
            nn2 = np.array([t2[1], -t2[0]])
        else:
            nn1 = np.array([-t1[1], t1[0]])
            nn2 = np.array([-t2[1], t2[0]])

        a1 = p_prev + offset * nn1
        a2 = p + offset * nn1
        b1 = p + offset * nn2
        b2 = p_next + offset * nn2

        inter = line_intersection(a1, a2, b1, b2)
        if inter is None:
            avg = nn1 + nn2
            navg = np.linalg.norm(avg)
            inter = p + offset * nn1 if navg < 1e-14 else p + offset * avg / navg
        out.append(inter)

    return ensure_closed(np.asarray(out, dtype=float))


def unique_sorted_by_x(arr: np.ndarray) -> np.ndarray:
    order = np.argsort(arr[:, 0], kind="mergesort")
    arr = arr[order]
    xs = arr[:, 0]
    ys = arr[:, 1]
    x_unique = []
    y_unique = []
    i = 0
    n = len(xs)
    while i < n:
        j = i + 1
        while j < n and abs(xs[j] - xs[i]) < 1e-12:
            j += 1
        x_unique.append(np.mean(xs[i:j]))
        y_unique.append(np.mean(ys[i:j]))
        i = j
    return np.column_stack([x_unique, y_unique])


def split_upper_lower_by_le(poly_closed: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    poly = poly_closed[:-1].copy()
    i_le = int(np.argmin(poly[:, 0]))
    rolled = np.roll(poly, -i_le, axis=0)
    i_te = int(np.argmax(rolled[:, 0]))

    branch_a = rolled[: i_te + 1]
    branch_b = np.vstack([rolled[i_te:], rolled[:1]])

    ya = np.mean(branch_a[:, 1])
    yb = np.mean(branch_b[:, 1])
    if ya >= yb:
        upper = branch_a
        lower = branch_b
    else:
        upper = branch_b
        lower = branch_a

    return unique_sorted_by_x(upper), unique_sorted_by_x(lower)


def clip_surface_to_x_range(surface: np.ndarray, x_min: float, x_max: float) -> np.ndarray:
    if x_min > x_max:
        raise ValueError("x_min must be <= x_max.")

    x = surface[:, 0]
    if x_min < x[0] - 1e-12 or x_max > x[-1] + 1e-12:
        raise ValueError(
            f"Requested x-range [{x_min}, {x_max}] is outside the surface x-range [{x[0]}, {x[-1]}]."
        )

    def point_at_x(x_target: float) -> np.ndarray:
        idx = int(np.searchsorted(x, x_target, side="left"))
        if idx < len(surface) and abs(surface[idx, 0] - x_target) < 1e-12:
            return surface[idx].copy()
        if idx == 0:
            return surface[0].copy()
        if idx >= len(surface):
            return surface[-1].copy()
        x1, y1 = surface[idx - 1]
        x2, y2 = surface[idx]
        if abs(x2 - x1) < 1e-14:
            return np.array([x_target, 0.5 * (y1 + y2)], dtype=float)
        t = (x_target - x1) / (x2 - x1)
        return np.array([x_target, y1 + t * (y2 - y1)], dtype=float)

    i0 = int(np.searchsorted(x, x_min, side="left"))
    i1 = int(np.searchsorted(x, x_max, side="right"))

    pts = [point_at_x(x_min)]
    for p in surface[i0:i1]:
        if x_min + 1e-12 < p[0] < x_max - 1e-12:
            pts.append(p.copy())
    pts.append(point_at_x(x_max))

    out = [pts[0]]
    for p in pts[1:]:
        if np.linalg.norm(p - out[-1]) > 1e-12:
            out.append(p)
    return np.asarray(out, dtype=float)


def cumulative_arclength(poly: np.ndarray) -> np.ndarray:
    ds = np.sqrt(np.sum(np.diff(poly, axis=0) ** 2, axis=1))
    return np.concatenate([[0.0], np.cumsum(ds)])


def sample_polyline_uniform(poly: np.ndarray, n: int) -> np.ndarray:
    if n < 2:
        raise ValueError("Need at least 2 points for full-branch uniform sampling.")
    s = cumulative_arclength(poly)
    total = float(s[-1])
    if total <= 0.0:
        raise ValueError("Cannot sample a zero-length polyline.")
    targets = np.linspace(0.0, total, n)
    x = np.interp(targets, s, poly[:, 0])
    y = np.interp(targets, s, poly[:, 1])
    return np.column_stack([x, y])


def mirror_about_vertical_axis(pts: np.ndarray, axis_x: float) -> np.ndarray:
    mirrored = pts.copy()
    mirrored[:, 0] = 2.0 * axis_x - mirrored[:, 0]
    return mirrored


def make_symmetric_full_branch(right_branch: np.ndarray, axis_x: float) -> np.ndarray:
    left_branch = mirror_about_vertical_axis(right_branch, axis_x)[::-1]
    # Skip the duplicated axis point on the right branch.
    return np.vstack([left_branch, right_branch[1:]])


def extract_uniform_symmetric_sets(
    right_branch: np.ndarray,
    total_points: int,
    axis_x: float,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    if total_points < 2 or total_points % 2 != 0:
        raise ValueError("total_points must be an even integer >= 2.")

    full_branch = make_symmetric_full_branch(right_branch, axis_x)
    sampled_full = sample_polyline_uniform(full_branch, total_points)

    n_half = total_points // 2
    left_sorted = sampled_full[:n_half].copy()
    right_sorted = sampled_full[n_half:].copy()

    # Pair order: near center -> outer end, matching the original convention.
    left_pair_order = left_sorted[::-1].copy()
    right_pair_order = right_sorted.copy()

    return left_pair_order, right_pair_order, sampled_full


def spacing_stats_along_sequence(pts: np.ndarray) -> tuple[float, float, float]:
    if len(pts) < 2:
        return 0.0, 0.0, 0.0
    d = np.sqrt(np.sum(np.diff(pts, axis=0) ** 2, axis=1))
    return float(np.min(d)), float(np.mean(d)), float(np.max(d))


def write_dat(path: Path, pts: np.ndarray) -> None:
    with open(path, "w", encoding="utf-8") as f:
        for x, y in pts:
            f.write(f"{x:.10f} {y:.10f}\n")


def write_pairs_csv(
    path: Path,
    upper_left: np.ndarray,
    upper_right: np.ndarray,
    lower_left: np.ndarray,
    lower_right: np.ndarray,
    axis_x: float,
) -> None:
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow([
            "branch",
            "pair_index",
            "x_left",
            "y_left",
            "x_right",
            "y_right",
            "x_left_plus_x_right",
            "axis_error",
        ])
        for i, (lp, rp) in enumerate(zip(upper_left, upper_right)):
            w.writerow(["upper", i, lp[0], lp[1], rp[0], rp[1], lp[0] + rp[0], lp[0] + rp[0] - 2.0 * axis_x])
        for i, (lp, rp) in enumerate(zip(lower_left, lower_right)):
            w.writerow(["lower", i, lp[0], lp[1], rp[0], rp[1], lp[0] + rp[0], lp[0] + rp[0] - 2.0 * axis_x])


def build_raw_clockwise_xy(upper_full: np.ndarray, lower_full: np.ndarray) -> np.ndarray:
    # Candidate 1: upper left->right, then lower right->left.
    raw = np.vstack([upper_full, lower_full[::-1]])
    # Remove the closing duplicate if the two ends coincide numerically.
    cleaned = [raw[0]]
    for p in raw[1:]:
        if np.linalg.norm(p - cleaned[-1]) > 1e-12:
            cleaned.append(p)
    raw = np.asarray(cleaned, dtype=float)

    # Enforce clockwise orientation.
    raw_closed = ensure_closed(raw)
    if polygon_signed_area(raw_closed) > 0.0:
        raw = raw[::-1].copy()

    # Rotate to start at minimum x; for ties, choose the highest y.
    x = raw[:, 0]
    min_x = np.min(x)
    idx_candidates = np.where(np.abs(x - min_x) <= 1e-12)[0]
    if len(idx_candidates) > 1:
        idx0 = int(idx_candidates[np.argmax(raw[idx_candidates, 1])])
    else:
        idx0 = int(idx_candidates[0])
    raw = np.vstack([raw[idx0:], raw[:idx0]])
    return raw


def plot_result(
    original_closed: np.ndarray,
    offset_curve: np.ndarray,
    upper_left: np.ndarray,
    upper_right: np.ndarray,
    lower_left: np.ndarray,
    lower_right: np.ndarray,
    raw_clockwise: np.ndarray,
    axis_x: float,
    lower_x_min: float,
    lower_x_max: float,
    out_path: Path,
) -> None:
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(9, 5.5))
    ax.plot(original_closed[:, 0], original_closed[:, 1], label="original")
    ax.plot(offset_curve[:, 0], offset_curve[:, 1], label="offset")
    ax.plot(
        np.r_[raw_clockwise[:, 0], raw_clockwise[0, 0]],
        np.r_[raw_clockwise[:, 1], raw_clockwise[0, 1]],
        linewidth=1.0,
        label="raw clockwise export",
    )

    if len(upper_left):
        ax.scatter(upper_left[:, 0], upper_left[:, 1], s=18, label="upper left")
        ax.scatter(upper_right[:, 0], upper_right[:, 1], s=18, label="upper right")
    if len(lower_left):
        ax.scatter(lower_left[:, 0], lower_left[:, 1], s=18, label="lower left")
        ax.scatter(lower_right[:, 0], lower_right[:, 1], s=18, label="lower right")

    ax.axvline(axis_x, linestyle="--", linewidth=1.0, label=f"x = {axis_x:g}")
    ax.axvline(lower_x_min, linestyle=":", linewidth=1.0, label=f"lower x min = {lower_x_min:g}")
    ax.axvline(lower_x_max, linestyle=":", linewidth=1.0, label=f"lower x max = {lower_x_max:g}")
    ax.set_aspect("equal", adjustable="box")
    ax.set_xlabel("x")
    ax.set_ylabel("y")
    ax.grid(True, alpha=0.3)
    ax.legend()
    fig.tight_layout()
    fig.savefig(out_path, dpi=180)
    plt.close(fig)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("input_file", type=Path, help="Input XY coordinate file")
    ap.add_argument("--offset", type=float, default=0.07, help="Offset distance")
    ap.add_argument(
        "--n-pairs",
        type=int,
        default=40,
        help=(
            "Total number of extracted points on the upper branch and also on the lower branch. "
            "Must be even so each branch has the same number of left and right points."
        ),
    )
    ap.add_argument("--axis-x", type=float, default=0.5, help="Vertical symmetry axis x = axis_x")
    ap.add_argument("--lower-x-min", type=float, default=0.1, help="Combined lower points start at this x value")
    ap.add_argument("--lower-x-max", type=float, default=0.9, help="Combined lower points end at this x value")
    ap.add_argument("--prefix", type=str, default="offset_x05_balanced_lower_limited_uniform_clockwise")
    ap.add_argument("--plot", action="store_true")
    args = ap.parse_args()

    if args.n_pairs < 2 or args.n_pairs % 2 != 0:
        raise SystemExit("--n-pairs must be an even integer >= 2.")
    if args.lower_x_min >= args.lower_x_max:
        raise SystemExit("Require lower_x_min < lower_x_max.")
    target_sum = args.lower_x_min + args.lower_x_max
    if abs(target_sum - 2.0 * args.axis_x) > 1e-10:
        raise SystemExit(
            "For exact symmetry about x = axis_x, lower_x_min + lower_x_max must equal 2*axis_x. "
            f"Got lower_x_min + lower_x_max = {target_sum} and 2*axis_x = {2.0 * args.axis_x}."
        )

    pts = read_xy_file(args.input_file)
    pts_closed = ensure_closed(pts)
    offset_curve = offset_closed_polygon(pts_closed, args.offset)

    upper_surface, lower_surface = split_upper_lower_by_le(offset_curve)
    upper_right_branch = clip_surface_to_x_range(upper_surface, args.axis_x, float(upper_surface[-1, 0]))
    lower_right_branch = clip_surface_to_x_range(lower_surface, args.axis_x, args.lower_x_max)

    upper_left, upper_right, upper_full = extract_uniform_symmetric_sets(
        upper_right_branch,
        args.n_pairs,
        args.axis_x,
    )
    lower_left, lower_right, lower_full = extract_uniform_symmetric_sets(
        lower_right_branch,
        args.n_pairs,
        args.axis_x,
    )

    upper_points = upper_full.copy()
    lower_points = lower_full.copy()
    raw_clockwise = build_raw_clockwise_xy(upper_points, lower_points)

    prefix = Path(args.prefix)
    write_dat(prefix.with_name(prefix.name + "_upper_left_points.dat"), upper_left)
    write_dat(prefix.with_name(prefix.name + "_upper_right_points.dat"), upper_right)
    write_dat(prefix.with_name(prefix.name + "_lower_left_points.dat"), lower_left)
    write_dat(prefix.with_name(prefix.name + "_lower_right_points.dat"), lower_right)
    write_dat(prefix.with_name(prefix.name + "_upper_points.dat"), upper_points)
    write_dat(prefix.with_name(prefix.name + "_lower_points.dat"), lower_points)
    write_dat(prefix.with_name(prefix.name + "_offset_curve_xy.dat"), offset_curve[:-1])
    write_dat(prefix.with_name(prefix.name + "_raw_clockwise_xy.dat"), raw_clockwise)
    write_pairs_csv(
        prefix.with_name(prefix.name + "_paired_points.csv"),
        upper_left,
        upper_right,
        lower_left,
        lower_right,
        args.axis_x,
    )

    if args.plot:
        plot_result(
            pts_closed,
            offset_curve,
            upper_left,
            upper_right,
            lower_left,
            lower_right,
            raw_clockwise,
            args.axis_x,
            args.lower_x_min,
            args.lower_x_max,
            prefix.with_name(prefix.name + "_plot.png"),
        )

    symmetry_error = 0.0
    if len(upper_left):
        symmetry_error = max(
            symmetry_error,
            float(np.max(np.abs((upper_left[:, 0] + upper_right[:, 0]) - 2.0 * args.axis_x))),
            float(np.max(np.abs(upper_left[:, 1] - upper_right[:, 1]))),
        )
    if len(lower_left):
        symmetry_error = max(
            symmetry_error,
            float(np.max(np.abs((lower_left[:, 0] + lower_right[:, 0]) - 2.0 * args.axis_x))),
            float(np.max(np.abs(lower_left[:, 1] - lower_right[:, 1]))),
        )

    umin, umean, umax = spacing_stats_along_sequence(upper_points)
    lmin, lmean, lmax = spacing_stats_along_sequence(lower_points)

    print(f"Wrote: {prefix.name}_upper_left_points.dat")
    print(f"Wrote: {prefix.name}_upper_right_points.dat")
    print(f"Wrote: {prefix.name}_lower_left_points.dat")
    print(f"Wrote: {prefix.name}_lower_right_points.dat")
    print(f"Wrote: {prefix.name}_upper_points.dat")
    print(f"Wrote: {prefix.name}_lower_points.dat")
    print(f"Wrote: {prefix.name}_offset_curve_xy.dat")
    print(f"Wrote: {prefix.name}_raw_clockwise_xy.dat")
    print(f"Wrote: {prefix.name}_paired_points.csv")
    if args.plot:
        print(f"Wrote: {prefix.name}_plot.png")

    print()
    print(f"Upper total points: {len(upper_points)}")
    print(f"Lower total points: {len(lower_points)}")
    print(f"Lower combined x-range target: [{args.lower_x_min:.6f}, {args.lower_x_max:.6f}]")
    if len(lower_points):
        print(f"Lower combined x-range actual: [{np.min(lower_points[:, 0]):.6f}, {np.max(lower_points[:, 0]):.6f}]")
    print(f"Upper full-branch spacing stats (min / mean / max): {umin:.6f} / {umean:.6f} / {umax:.6f}")
    print(f"Lower full-branch spacing stats (min / mean / max): {lmin:.6f} / {lmean:.6f} / {lmax:.6f}")
    print(f"Max symmetry error: {symmetry_error:.6e}")


if __name__ == "__main__":
    main()
