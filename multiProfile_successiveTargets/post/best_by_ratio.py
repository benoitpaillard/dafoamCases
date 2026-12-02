#!/usr/bin/env python3
import csv
import math
import re
import sys
from pathlib import Path

RATIO_RE = re.compile(r"^ratio(?!s).+", re.IGNORECASE)

def get_ratio_from_path(path_str: str) -> str:
    """
    Extracts the ratio case folder from a path like
    'ratio0.8/iter2/logOpt...' or 'oldRuns/ratio0.8/iter2/logOpt...'.
    If the ratio case lives inside another folder, prefix it with that
    folder so archived cases do not get collapsed together.
    Returns '(no_ratio)' if not found.
    """
    # split on both / and \ (windows + unix)
    parts = [p for p in re.split(r"[\\/]+", path_str.strip()) if p]
    for i, p in enumerate(parts):
        if RATIO_RE.match(p):
            if i > 0:
                return f"{parts[i - 1]}/{p}"
            return p
    return "(no_ratio)"

def bin_lower_edge(cl: float, bin_width: float = 0.1) -> float:
    eps = 1e-12
    return math.floor((cl + eps) / bin_width) * bin_width

def bin_label(value: float, bin_width: float) -> str:
    digits = max(1, len(f"{bin_width:.10f}".rstrip("0").split(".")[-1]))
    return f"{value:.{digits}f}"

def main():
    # Usage:
    #   python best_by_ratio.py combined_CL_CD.csv best_by_ratio_and_CL_bin.csv 2.5 4.0 0.1
    in_path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("combined_CL_CD.csv")
    out_path = Path(sys.argv[2]) if len(sys.argv) > 2 else Path("best_by_ratio_and_CL_bin.csv")

    cl_min = float(sys.argv[3]) if len(sys.argv) > 3 else -math.inf
    cl_max = float(sys.argv[4]) if len(sys.argv) > 4 else math.inf
    bin_width = float(sys.argv[5]) if len(sys.argv) > 5 else 0.1

    # best[(ratio, bin_low)] = (score, path, scenario, cl, cd)
    best = {}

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

            ratio_folder = get_ratio_from_path(row["path"])
            score = cl / cd
            b0 = bin_lower_edge(cl, bin_width)

            key = (ratio_folder, b0)
            prev = best.get(key)
            if prev is None or score > prev[0]:
                best[key] = (score, row["path"], row["scenario"], cl, cd)

    # Write sorted by ratio then bin
    with out_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow([
            "ratio", "CL_bin_low", "CL_bin_high", "best_CL_over_CD",
            "path", "scenario", "CL", "CD"
        ])

        for (ratio_folder, b0) in sorted(best.keys(), key=lambda x: (x[0], x[1])):
            score, path, scenario, cl, cd = best[(ratio_folder, b0)]
            writer.writerow([
                ratio_folder,
                bin_label(b0, bin_width),
                bin_label(b0 + bin_width, bin_width),
                f"{score:.10g}",
                path,
                scenario,
                f"{cl:.10g}",
                f"{cd:.10g}",
            ])

    print(f"Wrote {len(best)} (ratio,bin) best rows to {out_path}")

if __name__ == "__main__":
    main()
