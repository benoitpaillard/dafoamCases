#!/usr/bin/env python3
"""Tighten optimizer shear guards when fresh-remesh validation exposes bias."""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path


def load_report(candidate_dir: Path):
    for name in ("validation.json", "cold_validation.json"):
        path = candidate_dir / name
        if path.is_file():
            return json.loads(path.read_text(encoding="utf-8"))
    return None


def peak_separation(report, element):
    values = []
    for state_name in ("cold_start", "strict_residual"):
        state = report.get(state_name) or {}
        value = state.get(f"{element}_separation")
        if value is not None and math.isfinite(float(value)):
            values.append(float(value))
    return max(values) if values else None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--validation-dir", type=Path, required=True)
    parser.add_argument("--main-current", type=float, required=True)
    parser.add_argument("--flap-current", type=float, required=True)
    parser.add_argument("--main-physical", type=float, required=True)
    parser.add_argument("--flap-physical", type=float, required=True)
    parser.add_argument("--minimum-gain", type=float, default=2.0e-3)
    parser.add_argument("--step", type=float, default=5.0e-4)
    parser.add_argument("--floor-fraction", type=float, default=0.80)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()

    if args.step <= 0.0 or not 0.0 < args.floor_fraction <= 1.0:
        parser.error("step must be positive and floor-fraction must be in (0, 1]")

    selected = json.loads(
        (args.validation_dir / "validation.json").read_text(encoding="utf-8")
    )
    selected_cl = float(selected["validated_cl"])
    promising_invalid = []
    separation_near_misses = []
    for candidate_dir in sorted((args.validation_dir / "candidates").glob("iteration_*")):
        report = load_report(candidate_dir)
        if not report or report.get("validated", False):
            continue
        optimizer_cl = report.get("optimizer_cl")
        if optimizer_cl is None or float(optimizer_cl) <= selected_cl + args.minimum_gain:
            continue
        promising_invalid.append(candidate_dir.name)
        peaks = {
            "main": peak_separation(report, "main"),
            "flap": peak_separation(report, "flap"),
        }
        physical = {"main": args.main_physical, "flap": args.flap_physical}
        excess = {
            name: max((value - physical[name]) if value is not None else 0.0, 0.0)
            for name, value in peaks.items()
        }
        if max(excess.values()) <= 0.0:
            continue
        relative = max(excess[name] / physical[name] for name in excess)
        separation_near_misses.append(
            {
                "candidate": candidate_dir.name,
                "optimizer_cl": float(optimizer_cl),
                "peaks": peaks,
                "excess": excess,
                "score": relative,
            }
        )

    chosen = min(
        separation_near_misses,
        key=lambda item: (item["score"], -item["optimizer_cl"]),
        default=None,
    )
    current = {"main": args.main_current, "flap": args.flap_current}
    physical = {"main": args.main_physical, "flap": args.flap_physical}
    updated = dict(current)
    tightened = []
    if chosen is not None:
        for element, excess in chosen["excess"].items():
            if excess <= 0.0:
                continue
            decrement = max(args.step, 1.25 * excess)
            floor = args.floor_fraction * physical[element]
            candidate_limit = max(floor, current[element] - decrement)
            if candidate_limit < current[element] - 1.0e-12:
                updated[element] = candidate_limit
                tightened.append(element)

    result = {
        "validation_mismatch": bool(promising_invalid),
        "promising_invalid_candidates": promising_invalid,
        "chosen_near_miss": chosen,
        "guard_tightened": bool(tightened),
        "tightened_elements": tightened,
        "current_main_limit": current["main"],
        "current_flap_limit": current["flap"],
        "next_main_limit": updated["main"],
        "next_flap_limit": updated["flap"],
        "physical_main_limit": physical["main"],
        "physical_flap_limit": physical["flap"],
        "step": args.step,
        "floor_fraction": args.floor_fraction,
    }
    text = json.dumps(result, indent=2) + "\n"
    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text, encoding="utf-8")
    print(text, end="")


if __name__ == "__main__":
    main()
