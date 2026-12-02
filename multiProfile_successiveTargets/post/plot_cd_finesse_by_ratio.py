#!/usr/bin/env python3
import csv
import sys
import warnings
from pathlib import Path

with warnings.catch_warnings():
    warnings.filterwarnings("ignore", message="Unable to import Axes3D.*")
    import matplotlib.pyplot as plt

def read_points(in_path: Path):
    """
    Returns dict: ratio -> sorted list of (CL, CD)
    """
    points = {}  # ratio -> list[(cl, cd)]
    with in_path.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        needed = {"ratio", "CL", "CD"}
        if not reader.fieldnames or not needed.issubset(set(reader.fieldnames)):
            raise SystemExit(f"Input CSV must contain columns: {sorted(needed)}")

        for row in reader:
            try:
                ratio = row["ratio"]
                cl = float(row["CL"])
                cd = float(row["CD"])
            except Exception:
                continue
            if cd == 0.0:
                continue
            points.setdefault(ratio, []).append((cl, cd))

    # sort by CL for each ratio
    for r in list(points.keys()):
        points[r] = sorted(points[r], key=lambda t: t[0])

    return points

def plot_cd(points, out_path: Path):
    fig = plt.figure()
    for ratio, pts in sorted(points.items(), key=lambda kv: kv[0]):
        xs = [cl for cl, _ in pts]
        ys = [cd for _, cd in pts]
        plt.plot(xs, ys, label=ratio)  # default colors

    plt.xlabel("CL")
    plt.ylabel("CD")
    plt.title("CD vs CL (best per CL bin), one curve per ratio")
    plt.grid(True)
    plt.legend(fontsize="small")
    plt.tight_layout()
    fig.savefig(out_path, dpi=200)
    plt.close(fig)
    print(f"Saved: {out_path}")

def plot_finesse(points, out_path: Path):
    fig = plt.figure()
    for ratio, pts in sorted(points.items(), key=lambda kv: kv[0]):
        xs = [cl for cl, _ in pts]
        ys = [cl / cd for cl, cd in pts]
        plt.plot(xs, ys, label=ratio)  # default colors

    plt.xlabel("CL")
    plt.ylabel("CL/CD (finesse)")
    plt.title("Finesse (CL/CD) vs CL (best per CL bin), one curve per ratio")
    plt.grid(True)
    plt.legend(fontsize="small")
    plt.tight_layout()
    fig.savefig(out_path, dpi=200)
    plt.close(fig)
    print(f"Saved: {out_path}")

def main():
    # Usage:
    #   python plot_cd_finesse_by_ratio.py best_by_ratio_and_CL_bin.csv cd.png finesse.png
    in_path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("best_by_ratio_and_CL_bin.csv")
    out_cd = Path(sys.argv[2]) if len(sys.argv) > 2 else Path("cd_vs_cl_by_ratio.png")
    out_fin = Path(sys.argv[3]) if len(sys.argv) > 3 else Path("finesse_vs_cl_by_ratio.png")

    points = read_points(in_path)
    if not points:
        raise SystemExit("No valid points found to plot.")

    plot_cd(points, out_cd)
    plot_finesse(points, out_fin)

if __name__ == "__main__":
    main()
