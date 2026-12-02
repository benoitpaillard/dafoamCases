#!/usr/bin/env python3
"""List materially distinct feasible major designs in descending lift order."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

from design_scaling import design_variable_scales
from constraint_feasibility import validation_candidate_class
from export_best_design import (
    lift_coefficient,
    load_constraint_info,
    physical_design,
)
from export_shapes import load_function_records


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--history", type=Path, required=True)
    parser.add_argument("--metadata", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--max-candidates", type=int, default=10)
    args = parser.parse_args()

    records = load_function_records(args.history.resolve())
    constraints = load_constraint_info(args.history.resolve()).get("conInfo", {})
    metadata = json.loads(args.metadata.read_text(encoding="utf-8"))
    dv_scales = design_variable_scales(args.history)
    eligible = []
    for record in records:
        if not record.get("isMajor", False):
            continue
        feasibility_class = validation_candidate_class(record, constraints)
        if feasibility_class is not None:
            eligible.append((record, feasibility_class))
    eligible.sort(key=lambda item: lift_coefficient(item[0]), reverse=True)

    # UNO records many nearly identical major iterates near a small trust
    # radius. Remeshing all of them would repeat the same expensive test.
    # Retain candidates that differ materially in at least one rigid DV.
    selected = []
    for record, feasibility_class in eligible:
        design = physical_design(record, metadata, dv_scales=dv_scales)
        signature = np.array(
            [
                design["aoa_deg"] / 0.15,
                float(design["flapRotation"][0]) / 0.50,
                float(design["flapTranslation"][0]) / 1.5e-4,
                float(design["flapTranslation"][1]) / 1.5e-4,
                *list(np.ravel(design["mainShape"]) / 2.0e-3),
                *list(np.ravel(design["flapShape"]) / 1.0e-3),
            ],
            dtype=float,
        )
        if any(np.max(np.abs(signature - item["signature"])) < 1.0 for item in selected):
            continue
        selected.append(
            {
                "iteration": int(record.get("iter", -1)),
                "optimizer_cl": lift_coefficient(record),
                "optimizer_feasibility": feasibility_class,
                "signature": signature,
            }
        )
        if len(selected) >= max(args.max_candidates, 1):
            break

    output = [
        {
            "iteration": item["iteration"],
            "optimizer_cl": item["optimizer_cl"],
            "optimizer_feasibility": item["optimizer_feasibility"],
        }
        for item in selected
    ]
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(output, indent=2) + "\n", encoding="utf-8")
    for item in output:
        print(f"{item['iteration']}\t{item['optimizer_cl']:.12g}")


if __name__ == "__main__":
    main()
