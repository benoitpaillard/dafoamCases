#!/usr/bin/env python3
import csv
import math
import sys
from pathlib import Path

def bin_lower_edge(cl: float, bin_width: float = 0.1) -> float:
    # Put cl into bins like [2.5,2.6), [2.6,2.7), etc.
    # Uses floor(cl/bin_width)*bin_width with a tiny epsilon to reduce float edge issues.
    eps = 1e-12
    return math.floor((cl + eps) / bin_width) * bin_width

def bin_label(value: float, bin_width: float) -> str:
    digits = max(1, len(f"{bin_width:.10f}".rstrip("0").split(".")[-1]))
    return f"{value:.{digits}f}"

def main():
    # Usage: python best_by_bin.py combined_CL_CD.csv best_by_bin.csv 2.5 4.0 0.1
    in_path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("combined_CL_CD.csv")
    out_path = Path(sys.argv[2]) if len(sys.argv) > 2 else Path("best_by_CL_bin.csv")

    cl_min = float(sys.argv[3]) if len(sys.argv) > 3 else -math.inf
    cl_max = float(sys.argv[4]) if len(sys.argv) > 4 else math.inf
    bin_width = float(sys.argv[5]) if len(sys.argv) > 5 else 0.1

    best = {}  # bin_low -> (ratio, path, scenario, CL, CD)

    with in_path.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        required = {"path", "scenario", "CL", "CD"}
        if not required.issubset(reader.fieldnames or []):
            raise SystemExit(f"Input CSV must have columns: {sorted(required)}")

        for row in reader:
            try:
                cl = float(row["CL"])
                cd = float(row["CD"])
            except (ValueError, TypeError):
                continue

            if not (cl_min <= cl < cl_max):
                continue
            if cd == 0.0:
                continue

            ratio = cl / cd
            b0 = bin_lower_edge(cl, bin_width)

            prev = best.get(b0)
            if prev is None or ratio > prev[0]:
                best[b0] = (ratio, row["path"], row["scenario"], cl, cd)

    # Write sorted by bin
    with out_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(["CL_bin_low", "CL_bin_high", "best_CL_over_CD", "path", "scenario", "CL", "CD"])
        for b0 in sorted(best.keys()):
            ratio, path, scenario, cl, cd = best[b0]
            writer.writerow([bin_label(b0, bin_width), bin_label(b0 + bin_width, bin_width), f"{ratio:.10g}", path, scenario, f"{cl:.10g}", f"{cd:.10g}"])

    print(f"Wrote {len(best)} bins to {out_path}")

if __name__ == "__main__":
    main()
