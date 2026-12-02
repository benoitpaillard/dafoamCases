#!/usr/bin/env python3
"""Compact per-iteration primal history (CL, CD, native stats, residuals) from a solver log.

One CSV row per printed iteration block.  The print cadence is set by
PRIMAL_HISTORY_INTERVAL (default 0 keeps DAFoam's 100); iteration 1 and the
native-stop iteration are always printed.  Stop blocks carry no residual
lines, so those columns are empty there.
"""

from __future__ import annotations

import argparse
import csv
import re
import sys
from pathlib import Path

COLUMNS = ["scenario", "iteration", "CL", "CD", "native_std", "native_slope",
           "continuity", "p_initRes", "U_initRes", "nuTilda_initRes"]
SCENARIOS = ("high_lift", "stall_probe")

SOLVE = re.compile(r"^Running Primal Solver\s+(\d+)")
TIME = re.compile(r"^Time =\s*([-+0-9.eE]+)\s*$")
NUMBER = r"([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?|nan|-?inf)"
# Pre-native-stopping logs (e.g. the October 5 control) print CL without std/slope.
CL_LINE = re.compile(r"^CL:\s*" + NUMBER + r"\s+final:\s*\S+(?:\s+std:\s*" + NUMBER + r"\s+slope:\s*" + NUMBER + r")?")
CD_LINE = re.compile(r"^CD:\s*" + NUMBER)
INIT_RES = re.compile(r"^(p|nuTilda|U[0-2xyz]?)\s+initRes:\s*" + NUMBER)
CONTINUITY = re.compile(r"^Time step continuity errors\s*:\s*sum local\s*=\s*" + NUMBER)
GUARD = "Primal stopping guard: "


def scenario_name(index):
    return SCENARIOS[index - 1] if 1 <= index <= len(SCENARIOS) else f"solve{index}"


def _num(text):
    return float(text)


def parse_history(text):
    """Return row dicts. Solve 001 of each run is high_lift, 002 the stall probe."""
    rows, current, scenario = [], None, None

    def close():
        nonlocal current
        if current is not None and "CL" in current:
            rows.append(current)
        current = None

    for raw in text.splitlines():
        line = raw.strip()
        match = SOLVE.match(line)
        if match:
            close()
            scenario = scenario_name(int(match[1]))
            continue
        if scenario is None:
            continue
        if line.startswith(GUARD) or line == "End":
            close()
            continue
        match = TIME.match(line)
        if match:
            close()
            current = {"scenario": scenario, "iteration": int(float(match[1]))}
            continue
        if current is None:
            continue
        match = CL_LINE.match(line)
        if match:
            current["CL"] = _num(match[1])
            if match[2] is not None:
                current["native_std"], current["native_slope"] = _num(match[2]), _num(match[3])
            continue
        match = CD_LINE.match(line)
        if match:
            current["CD"] = _num(match[1])
            continue
        match = CONTINUITY.match(line)
        if match:
            current["continuity"] = _num(match[1])
            continue
        match = INIT_RES.match(line)
        if match:
            name, value = match[1], _num(match[2])
            if name in ("p", "nuTilda"):
                current[name + "_initRes"] = value
            elif name != "U2" and name != "Uz":  # out-of-plane component is not solved in 2-D
                current["U_initRes"] = max(value, current.get("U_initRes", value))
    close()
    return rows


def write_csv(rows, handle):
    writer = csv.DictWriter(handle, fieldnames=COLUMNS, restval="", lineterminator="\n")
    writer.writeheader()
    for row in rows:
        writer.writerow({k: (repr(v) if isinstance(v, float) else v) for k, v in row.items()})


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("log", type=Path)
    parser.add_argument("-o", "--output", type=Path,
                        help="CSV path (default: <log dir>/history/<log stem>.csv; '-' for stdout)")
    args = parser.parse_args(argv)
    rows = parse_history(args.log.read_text(errors="replace"))
    if str(args.output) == "-":
        write_csv(rows, sys.stdout)
    else:
        output = args.output or args.log.parent / "history" / (args.log.stem + ".csv")
        output.parent.mkdir(parents=True, exist_ok=True)
        with output.open("w", newline="") as handle:
            write_csv(rows, handle)
        print(f"{output}: {len(rows)} history rows")
    return 0 if rows else 1


if __name__ == "__main__":
    sys.exit(main())
