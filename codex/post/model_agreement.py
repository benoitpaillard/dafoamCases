#!/usr/bin/env python3
"""Measure deformed-mesh/fresh-mesh agreement and update a trust window."""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path


def finite(value):
    try:
        return math.isfinite(float(value))
    except (TypeError, ValueError):
        return False


def validation_points(candidate_dir: Path, base_cl: float, exploration_base_cl=None):
    """Return every restartable candidate with comparable predicted/actual lift."""
    points = []
    if exploration_base_cl is None:
        exploration_base_cl = base_cl
    for report_path in sorted(candidate_dir.glob("*/validation.json")):
        report = json.loads(report_path.read_text(encoding="utf-8"))
        predicted = report.get("optimizer_cl")
        actual = report.get("validated_cl")
        if not (
            report.get("restartable", False)
            and finite(predicted)
            and finite(actual)
        ):
            continue
        predicted = float(predicted)
        actual = float(actual)
        predicted_gain = predicted - exploration_base_cl
        actual_gain = actual - base_cl
        ratio = (
            actual_gain / predicted_gain
            if abs(predicted_gain) > 1.0e-10
            else None
        )
        points.append(
            {
                "candidate": report_path.parent.name,
                "candidate_iteration": report.get("candidate_iteration"),
                "optimizer_cl": predicted,
                "validated_cl": actual,
                "predicted_gain": predicted_gain,
                "actual_gain": actual_gain,
                "agreement_ratio": ratio,
                "branch_seeded": bool(report.get("branch_seed", {}).get("succeeded", False)),
            }
        )
    return points


def agreement_decision(points, base_cl, required_gain, accept_ratio, expand_ratio):
    """Select shrink/keep/expand from the best physically validated point."""
    if not points:
        return {
            "decision": "shrink",
            "reason": "no_restartable_fresh_mesh_candidate",
            "best_candidate": None,
            "best_validated_cl": base_cl,
            "best_actual_gain": 0.0,
            "agreement_ratio": None,
        }

    best = max(points, key=lambda item: item["validated_cl"])
    gain = best["actual_gain"]
    ratio = best["agreement_ratio"]
    if gain < required_gain:
        decision = "shrink"
        reason = "no_required_fresh_mesh_gain"
    elif ratio is None or best["predicted_gain"] <= 0.0:
        # A mirrored probe can discover a useful direction that the optimizer
        # predicted would be downhill. Accept the geometry, but rebuild the
        # local model before expanding the window.
        decision = "keep"
        reason = "gain_opposes_local_model"
    elif ratio < accept_ratio:
        decision = "shrink"
        reason = "poor_model_agreement"
    elif ratio >= expand_ratio:
        decision = "expand"
        reason = "good_model_agreement"
    else:
        decision = "keep"
        reason = "acceptable_model_agreement"
    return {
        "decision": decision,
        "reason": reason,
        "best_candidate": best["candidate"],
        "best_validated_cl": best["validated_cl"],
        "best_actual_gain": gain,
        "agreement_ratio": ratio,
    }


def update_radius(value, decision, minimum, maximum, shrink_factor, expand_factor):
    value, minimum, maximum = map(float, (value, minimum, maximum))
    if not (0.0 < minimum <= value <= maximum):
        raise ValueError("Trust radius must satisfy 0 < minimum <= value <= maximum")
    if decision == "shrink":
        return max(minimum, value * float(shrink_factor))
    if decision == "expand":
        return min(maximum, value * float(expand_factor))
    if decision == "keep":
        return value
    raise ValueError(f"Unknown trust decision {decision!r}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--candidate-dir", type=Path, required=True)
    parser.add_argument("--base-cl", type=float, required=True)
    parser.add_argument("--exploration-base-cl", type=float,
                        help="Optimizer-mesh baseline; defaults to --base-cl")
    parser.add_argument("--required-gain", type=float, default=0.002)
    parser.add_argument("--accept-ratio", type=float, default=0.10)
    parser.add_argument("--expand-ratio", type=float, default=0.75)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if not (
        math.isfinite(args.base_cl)
        and (args.exploration_base_cl is None or math.isfinite(args.exploration_base_cl))
        and args.required_gain >= 0.0
        and 0.0 <= args.accept_ratio <= args.expand_ratio
    ):
        parser.error("gain must be nonnegative and 0 <= accept-ratio <= expand-ratio")

    exploration_base = args.base_cl if args.exploration_base_cl is None else args.exploration_base_cl
    points = validation_points(args.candidate_dir, args.base_cl, exploration_base)
    result = {
        "base_cl": args.base_cl,
        "exploration_base_cl": exploration_base,
        "required_gain": args.required_gain,
        "accept_ratio": args.accept_ratio,
        "expand_ratio": args.expand_ratio,
        **agreement_decision(
            points,
            args.base_cl,
            args.required_gain,
            args.accept_ratio,
            args.expand_ratio,
        ),
        "points": points,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
