#!/usr/bin/env python3
import argparse
import re
from pathlib import Path

FLOAT_RE = r"[-+]?(\d+(\.\d*)?|\.\d+)([eE][-+]?\d+)?"

OLD_PAT = re.compile(
    rf"""['"](?P<key>[^'"]+)\.aero_post\.functionals\.(?P<coef>CL|CD)['"]\s*:\s*array\(\[\s*(?P<val>{FLOAT_RE})\s*\]\)""",
    re.VERBOSE,
)

FLOW_ALIGNED_PAT = re.compile(
    rf"""['"](?P<key>flow_aligned_aero)\.(?P<coef>CL|CD)['"]\s*:\s*array\(\[\s*(?P<val>{FLOAT_RE})\s*\]\)""",
    re.VERBOSE,
)

def extract_pairs_from_text(text: str):
    """
    Pairing rule: within each scenario key, pair each CL with the next CD
    in the order they appear.
    Returns list of (scenario_key, cl, cd).
    """
    matches = []
    for pat in (OLD_PAT, FLOW_ALIGNED_PAT):
        for m in pat.finditer(text):
            matches.append((m.start(), m))

    per_scenario = {}
    for _, m in sorted(matches, key=lambda item: item[0]):
        key = m.group("key")
        coef = m.group("coef")
        val = float(m.group("val"))
        per_scenario.setdefault(key, []).append((coef, val))

    rows = []
    for scenario, seq in per_scenario.items():
        cl_pending = None
        for coef, val in seq:
            if coef == "CL":
                cl_pending = val
            else:  # CD
                if cl_pending is not None:
                    rows.append((scenario, cl_pending, val))
                    cl_pending = None
    return rows

def csv_escape(s: str) -> str:
    """Minimal CSV escaping for paths/scenario that might contain commas/quotes."""
    if any(ch in s for ch in [",", '"', "\n"]):
        return '"' + s.replace('"', '""') + '"'
    return s

def parse_args():
    parser = argparse.ArgumentParser(
        description="Collect CL/CD pairs from logOpt* files."
    )
    parser.add_argument("root", type=Path, help="Root folder containing the runs")
    parser.add_argument(
        "output",
        nargs="?",
        type=Path,
        default=Path("all_CL_CD.csv"),
        help="Output CSV (default: all_CL_CD.csv)",
    )
    parser.add_argument(
        "-i",
        "--include",
        action="append",
        default=[],
        type=Path,
        metavar="FOLDER",
        help="Scan only this folder below ROOT; may be repeated",
    )
    return parser.parse_args()

def find_log_files(root: Path, includes):
    search_roots = []
    for include in includes:
        search_root = include if include.is_absolute() else root / include
        search_root = search_root.expanduser().resolve()
        if not search_root.is_dir():
            raise SystemExit(f"Included folder does not exist or is not a directory: {search_root}")
        search_roots.append(search_root)

    if not search_roots:
        search_roots = [root]

    # A set avoids duplicate files when selected folders overlap.
    return sorted({
        path.resolve()
        for search_root in search_roots
        for path in search_root.glob("**/logOpt*")
        if path.is_file()
    })

def main():
    args = parse_args()
    root = args.root.expanduser().resolve()
    out_path = args.output

    if not root.is_dir():
        raise SystemExit(f"Root folder does not exist or is not a directory: {root}")

    matches = find_log_files(root, args.include)

    if not matches:
        selected = ", ".join(str(path) for path in args.include) or str(root)
        raise SystemExit(f"No files found under {selected} matching **/logOpt*")

    total_pairs = 0

    with out_path.open("w", encoding="utf-8", newline="") as out:
        out.write("path,scenario,CL,CD\n")

        for fp in matches:
            try:
                text = fp.read_text(encoding="utf-8", errors="ignore")
            except Exception as e:
                # If you want to record read errors as rows, uncomment below:
                # out.write(f'{csv_escape(str(fp))},(read_error),,\n')
                continue

            rows = extract_pairs_from_text(text)
            if not rows:
                continue

            try:
                display_path = fp.resolve().relative_to(root).as_posix()
            except ValueError:
                display_path = str(fp)
            fpp = csv_escape(display_path)
            for scenario, cl, cd in rows:
                out.write(f"{fpp},{csv_escape(scenario)},{cl:.10g},{cd:.10g}\n")
                total_pairs += 1

    print(f"Scanned {len(matches)} files.")
    print(f"Wrote {total_pairs} (path, scenario, CL, CD) rows to: {out_path}")

if __name__ == "__main__":
    main()
