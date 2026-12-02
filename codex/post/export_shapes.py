#!/usr/bin/env python3
"""Export exact pyGeo-deformed profiles for each pyOptSparse evaluation."""

from __future__ import annotations

import argparse
import filecmp
import json
import os
import pickle
import sqlite3
from pathlib import Path

import numpy as np
from pygeo import DVGeometry
from pyspline import Curve

from design_scaling import (
    DEFAULT_DV_PHYSICAL_SCALE,
    design_variable_scales,
    optimizer_to_physical,
)


ROOT = Path(__file__).resolve().parents[1]
SPAN = 0.1
# Backward-compatible import for helper scripts.  Actual decoding below is
# history-specific through design_variable_scales().
DV_PHYSICAL_SCALE = DEFAULT_DV_PHYSICAL_SCALE


def fingerprint(values):
    array = np.round(np.concatenate([np.ravel(value) for value in values]), 12)
    return tuple(np.nan_to_num(array, nan=9.87654321e99, posinf=8.7654321e99, neginf=-8.7654321e99))


def load_function_records(path):
    connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=3.0)
    try:
        connection.execute("PRAGMA query_only=ON")
        rows = connection.execute("SELECT key, value FROM unnamed ORDER BY rowid").fetchall()
    finally:
        connection.close()

    unique = {}
    for key, blob in rows:
        if not key.isdigit():
            continue
        try:
            record = pickle.loads(blob)
        except (ModuleNotFoundError, pickle.UnpicklingError, AttributeError):
            continue
        if not isinstance(record, dict) or "funcs" not in record:
            continue
        signature = (
            record.get("iter"),
            bool(record.get("isMajor", False)),
            record.get("nMajor"),
            fingerprint(record["xuser"].values()),
            fingerprint(record["funcs"].values()),
        )
        if signature not in unique or record.get("time", 0.0) < unique[signature].get("time", 0.0):
            unique[signature] = record
    return sorted(unique.values(), key=lambda item: item.get("time", 0.0))


def flap_point(angle_deg, origin, x_local, y_local=0.0):
    theta = np.radians(angle_deg)
    x = origin[0] + x_local * np.cos(theta) - y_local * np.sin(theta)
    y = origin[1] + x_local * np.sin(theta) + y_local * np.cos(theta)
    return float(x), float(y)


def shape_functions(geometry, volume):
    points = geometry.getLocalIndex(volume)
    direction_y = np.array([0.0, 1.0, 0.0])
    functions = []
    for i in range(1, points.shape[0] - 1):
        for j in range(points.shape[1]):
            functions.append({points[i, j, 0]: direction_y, points[i, j, 1]: direction_y})
    for i in (0, points.shape[0] - 1):
        functions.append(
            {
                points[i, 0, 0]: direction_y,
                points[i, 0, 1]: direction_y,
                points[i, 1, 0]: -direction_y,
                points[i, 1, 1]: -direction_y,
            }
        )
    return functions


def build_geometry(base=ROOT):
    base = Path(base)
    metadata = json.loads((base / "cad" / "geometry.json").read_text())
    angle = float(metadata["flap"]["angle_deg"])
    origin = np.asarray(metadata["flap"]["origin_m"], dtype=float)
    geometry = DVGeometry(str(base / "FFD" / "twoElementFFD.xyz"))

    for name in ("main", "flap"):
        profile = np.loadtxt(base / "cad" / f"{name}.dat", skiprows=1)
        points = np.column_stack((profile, np.full(len(profile), SPAN * 0.5)))
        geometry.addPointSet(points, f"{name}Profile")

    axis_x, axis_y = flap_point(angle, origin, 0.015)
    flap_axis = Curve(x=[axis_x, axis_x], y=[axis_y, axis_y], z=[0.0, SPAN], k=2)
    geometry.addRefAxis(name="flapAxis", curve=flap_axis, axis="z", volumes=[1], raySize=5)

    def rotate_flap(value, geo):
        for idx in range(2):
            geo.rot_z["flapAxis"].coef[idx] = -value[0]

    def translate_flap(value, geo):
        coefficients = geo.extractCoef("flapAxis")
        coefficients[:, 0] += value[0]
        coefficients[:, 1] += value[1]
        geo.restoreCoef(coefficients, "flapAxis")

    geometry.addGlobalDV("flapRotation", value=[0.0], func=rotate_flap)
    geometry.addGlobalDV("flapTranslation", value=np.zeros(2), func=translate_flap)
    geometry.addShapeFunctionDV("mainShape", shapes=shape_functions(geometry, 0))
    geometry.addShapeFunctionDV("flapShape", shapes=shape_functions(geometry, 1))
    return geometry


def history_geometry_base(history):
    """Return the CAD/FFD on which a staged history's DVs were defined."""
    history = history.resolve()
    stage_dir = history.parent
    if history == (ROOT / "OptView.hst").resolve():
        run_pointer = ROOT / "logs" / "staged_run_dir"
        if run_pointer.is_file():
            run_root = ROOT / run_pointer.read_text(encoding="utf-8").strip()
            for joint_dir in sorted(run_root.glob("[0-9][0-9]_joint"), reverse=True):
                candidate_history = joint_dir / "OptView.hst"
                candidate_base = joint_dir / "base"
                if (
                    candidate_history.is_file()
                    and (candidate_base / "cad" / "geometry.json").is_file()
                    and filecmp.cmp(history, candidate_history, shallow=False)
                ):
                    return candidate_base
            for relative, base_relative in (
                ("02_position/OptView.hst", "01_shape/rebased"),
                ("01_shape/OptView.hst", "00_seed/rebased"),
            ):
                candidate_history = run_root / relative
                candidate_base = run_root / base_relative
                if (
                    candidate_history.is_file()
                    and (candidate_base / "cad" / "geometry.json").is_file()
                    and filecmp.cmp(history, candidate_history, shallow=False)
                ):
                    return candidate_base
    if stage_dir.name.endswith("_joint"):
        candidate = stage_dir / "base"
        if (candidate / "cad" / "geometry.json").is_file():
            return candidate
    elif stage_dir.name == "02_position":
        candidate = stage_dir.parent / "01_shape" / "rebased"
        if (candidate / "cad" / "geometry.json").is_file():
            return candidate
    elif stage_dir.name == "01_shape":
        candidate = stage_dir.parent / "00_seed" / "rebased"
        if (candidate / "cad" / "geometry.json").is_file():
            return candidate
    return ROOT


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--history", type=Path, default=ROOT / "OptView.hst")
    parser.add_argument("--output", type=Path, default=ROOT / "logs" / "optimization_shapes.json")
    args = parser.parse_args()

    records = load_function_records(args.history)
    dv_scales = design_variable_scales(args.history)
    geometry = build_geometry(history_geometry_base(args.history))
    evaluations = []
    for index, record in enumerate(records):
        design = {}
        for name in ("flapRotation", "flapTranslation", "mainShape", "flapShape"):
            design[name] = optimizer_to_physical(record, name, dv_scales)

        # Export a shape-only state at the baseline element positions. This
        # separates sub-millimetric FFD motion from the much larger rigid flap
        # rotation/translation for graphical inspection.
        shape_only_design = {name: value.copy() for name, value in design.items()}
        shape_only_design["flapRotation"][:] = 0.0
        shape_only_design["flapTranslation"][:] = 0.0
        geometry.setDesignVars(shape_only_design)
        main_shape_only = geometry.update("mainProfile")[:, :2]
        flap_shape_only = geometry.update("flapProfile")[:, :2]

        geometry.setDesignVars(design)
        main_profile = geometry.update("mainProfile")[:, :2]
        flap_profile = geometry.update("flapProfile")[:, :2]
        evaluations.append(
            {
                "evaluation": index,
                "main": np.round(main_profile, 9).tolist(),
                "flap": np.round(flap_profile, 9).tolist(),
                "main_shape_only": np.round(main_shape_only, 9).tolist(),
                "flap_shape_only": np.round(flap_shape_only, 9).tolist(),
            }
        )

    try:
        history_key = os.path.relpath(args.history.resolve(), ROOT)
    except ValueError:
        history_key = str(args.history)
    output = {
        "schema_version": 4,
        "history": history_key,
        "evaluation_count": len(evaluations),
        "evaluations": evaluations,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    temporary = args.output.with_suffix(args.output.suffix + ".tmp")
    temporary.write_text(json.dumps(output, separators=(",", ":")), encoding="utf-8")
    os.replace(temporary, args.output)
    print(json.dumps({"shape_evaluations": len(evaluations), "output": str(args.output)}))


if __name__ == "__main__":
    main()
