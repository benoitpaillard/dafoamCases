#!/usr/bin/env python3
"""Report whether a selected joint design is limited by a local FFD window."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

import numpy as np


RECOVERY_SELECTION = re.compile(
    r"^(?P<kind>interpolation|probe)_(?P<iteration>[0-9]+)_"
    r"(?P<fraction>[-+]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][-+]?[0-9]+)?)$"
)


def parse_selection(value):
    """Return source optimizer iteration and local-design fraction."""
    if value == "base":
        return None, 0.0, "base"
    match = RECOVERY_SELECTION.fullmatch(value)
    if match:
        return (
            int(match.group("iteration")),
            float(match.group("fraction")),
            match.group("kind"),
        )
    try:
        return int(value), 1.0, "optimizer_iteration"
    except ValueError as error:
        raise ValueError(f"Unsupported selected-candidate identifier: {value!r}") from error


def active_components(values, lower, upper, relative_tolerance):
    values = np.ravel(np.asarray(values, dtype=float))
    lower = np.broadcast_to(np.ravel(np.asarray(lower, dtype=float)), values.shape)
    upper = np.broadcast_to(np.ravel(np.asarray(upper, dtype=float)), values.shape)
    width = upper - lower
    active = (values - lower <= relative_tolerance * width) | (
        upper - values <= relative_tolerance * width
    )
    return np.flatnonzero(active).astype(int).tolist()


def main():
    from export_best_design import load_constraint_info
    from export_shapes import load_function_records

    parser = argparse.ArgumentParser()
    parser.add_argument("--history", type=Path, required=True)
    parser.add_argument("--iteration", required=True)
    parser.add_argument("--relative-tolerance", type=float, default=1.0e-2)
    args = parser.parse_args()

    iteration, fraction, selection_type = parse_selection(args.iteration)
    result = {
        "shape_window_active": False,
        "active_components": {},
        "selection_type": selection_type,
        "source_iteration": iteration,
        "interpolation_fraction": fraction,
    }
    if iteration is None:
        print(json.dumps(result))
        return

    records = [
        item
        for item in load_function_records(args.history.resolve())
        if int(item.get("iter", -1)) == iteration and item.get("isMajor", False)
    ]
    if not records:
        raise RuntimeError(f"Major iteration {iteration} is absent from {args.history}")
    record = records[-1]
    variable_info = load_constraint_info(args.history.resolve()).get("varInfo", {})

    for name in ("mainShape", "flapShape"):
        if name not in record["xuser"] or name not in variable_info:
            continue
        # Recovery designs are generated from the remesh baseline, whose
        # local FFD variables are zero, toward (or opposite) one optimizer
        # iterate. Apply the same fraction used by export_best_design.py.
        values = fraction * np.ravel(
            np.asarray(record["xuser"][name], dtype=float)
        )
        indices = active_components(
            values,
            variable_info[name]["lower"],
            variable_info[name]["upper"],
            args.relative_tolerance,
        )
        if indices:
            result["active_components"][name] = indices
            result["shape_window_active"] = True

    print(json.dumps(result))


if __name__ == "__main__":
    main()
