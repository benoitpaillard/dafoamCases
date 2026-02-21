#!/usr/bin/env python3
import re
import sys
from pathlib import Path

PAT = re.compile(
    r"""['"](?P<key>[^'"]+)\.aero_post\.functionals\.(?P<coef>CL|CD)['"]\s*:\s*array\(\[\s*(?P<val>[-+]?(\d+(\.\d*)?|\.\d+)([eE][-+]?\d+)?)\s*\]\)""",
    re.VERBOSE,
)

def extract_pairs_from_text(text: str):
    """
    Pairing rule: within each scenario key, pair each CL with the next CD
    in the order they appear.
    Returns list of (scenario_key, cl, cd).
    """
    per_scenario = {}
    for m in PAT.finditer(text):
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

def main():
    # Usage:
    #   python collect_logs.py ROOT_FOLDER OUTPUT_FILE
    root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(".")
    out_path = Path(sys.argv[2]) if len(sys.argv) > 2 else Path("all_CL_CD.csv")

    matches = sorted(root.glob("**/ratio*/iter*/logOpt*"))
    matches = [p for p in matches if p.is_file()]

    if not matches:
        print(f"No files found under {root} matching **/ratio*/iter*/logOpt*")
        sys.exit(2)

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

            fpp = csv_escape(str(fp))
            for scenario, cl, cd in rows:
                out.write(f"{fpp},{csv_escape(scenario)},{cl:.10g},{cd:.10g}\n")
                total_pairs += 1

    print(f"Scanned {len(matches)} files.")
    print(f"Wrote {total_pairs} (path, scenario, CL, CD) rows to: {out_path}")

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python collect_logs.py ROOT_FOLDER [OUTPUT_FILE]")
        print("Example: python collect_logs.py . combined_CL_CD.csv")
        sys.exit(1)
    main()

