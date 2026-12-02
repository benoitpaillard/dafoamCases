#!/usr/bin/env python3
"""Report whether a remesh cycle is constrained by profile fairness."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from validation_recovery import fairness_limit_state


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--candidate-dir", type=Path, required=True)
    parser.add_argument("--selected-regularity", type=Path, required=True)
    parser.add_argument("--limit", type=float, required=True)
    parser.add_argument("--boundary-fraction", type=float, default=0.95)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    report = fairness_limit_state(
        args.candidate_dir,
        args.selected_regularity,
        args.limit,
        args.boundary_fraction,
    )
    text = json.dumps(report, indent=2) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text, encoding="utf-8")
    print(text, end="")


if __name__ == "__main__":
    main()
