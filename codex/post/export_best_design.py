#!/usr/bin/env python3
"""Rebase the case CAD on the best feasible design in a pyOptSparse history."""

from __future__ import annotations

import argparse
import json
import pickle
import shutil
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from constraint_feasibility import MESH_QUALITY_CONSTRAINTS, record_is_feasible
from design_scaling import design_variable_scales, optimizer_to_physical
from export_shapes import ROOT, build_geometry, load_function_records


def load_constraint_info(path):
    connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=3.0)
    try:
        connection.execute("PRAGMA query_only=ON")
        rows = connection.execute(
            "SELECT key, value FROM unnamed WHERE key IN ('conInfo', 'objInfo', 'varInfo')"
        ).fetchall()
    finally:
        connection.close()
    result = {}
    for key, blob in rows:
        try:
            result[key] = pickle.loads(blob)
        except (ModuleNotFoundError, pickle.UnpicklingError, AttributeError):
            pass
    return result


def lift_coefficient(record):
    key = next((name for name in record["funcs"] if name.endswith(".CL")), None)
    if key is None:
        raise RuntimeError("No CL objective was found in the optimization history")
    # The OpenMDAO objective scaler is -1, hence pyOptSparse stores -CL.
    return -float(np.ravel(record["funcs"][key])[0])


def physical_design(record, metadata, fixed_aoa=None, dv_scales=None):
    if dv_scales is None:
        # Legacy callers should pass the history-specific map.  The fallback
        # matches current runScript.py settings.
        dv_scales = design_variable_scales(ROOT / "OptView.hst")
    values = {}
    for name in ("flapRotation", "flapTranslation", "mainShape", "flapShape"):
        values[name] = optimizer_to_physical(record, name, dv_scales)

    aoa = float(metadata.get("operating_aoa_deg", 2.0) if fixed_aoa is None else fixed_aoa)
    if "patchV" in record["xuser"]:
        patch = np.ravel(optimizer_to_physical(record, "patchV", dv_scales))
        # Joint histories contain [velocity, AOA]; staged histories optimize
        # only index 1 and therefore contain AOA alone.
        aoa = float(patch[-1])
    values["aoa_deg"] = aoa
    return values


def write_profile(path, title, points):
    with path.open("w", encoding="utf-8") as stream:
        stream.write(f"{title}\n")
        np.savetxt(stream, points, fmt="%.12e")


def parse_args():
    parser = argparse.ArgumentParser()
    parser.add_argument("--history", type=Path, default=ROOT / "OptView.hst")
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--fixed-aoa", type=float)
    parser.add_argument(
        "--iteration",
        type=int,
        help="export this exact history iteration instead of selecting maximum lift",
    )
    parser.add_argument("--apply-to-case", action="store_true")
    parser.add_argument(
        "--accepted-only",
        action="store_true",
        help="select only optimizer major iterates rather than any completed feasible evaluation",
    )
    parser.add_argument(
        "--allow-mesh-only-infeasible",
        action="store_true",
        help=(
            "allow accepted records that satisfy every physical/geometric "
            "constraint but violate temporary deformed-mesh quality"
        ),
    )
    parser.add_argument(
        "--interpolation-fraction",
        type=float,
        default=1.0,
        help=(
            "scale the selected local design away from the remesh base; "
            "negative values create the mirrored directional probe"
        ),
    )
    return parser.parse_args()


def main():
    args = parse_args()
    if not -1.0 <= args.interpolation_fraction <= 1.0 or args.interpolation_fraction == 0.0:
        raise ValueError("--interpolation-fraction must be in [-1, 1] and nonzero")
    history = args.history.resolve()
    records = load_function_records(history)
    decoded = load_constraint_info(history)
    feasible = [
        record
        for record in records
        if record_is_feasible(
            record,
            decoded.get("conInfo", {}),
            ignored_constraints=(
                MESH_QUALITY_CONSTRAINTS
                if args.allow_mesh_only_infeasible
                else ()
            ),
        )
        and (not args.accepted_only or record.get("isMajor", False))
        and (args.iteration is None or int(record.get("iter", -1)) == args.iteration)
    ]
    if not feasible:
        selection = "" if args.iteration is None else f" at iteration {args.iteration}"
        raise RuntimeError(f"No feasible completed design{selection} was found in {history}")
    selected = max(feasible, key=lift_coefficient)

    metadata_path = ROOT / "cad" / "geometry.json"
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    dv_scales = design_variable_scales(history)
    design = physical_design(
        selected, metadata, fixed_aoa=args.fixed_aoa, dv_scales=dv_scales
    )
    fraction = float(args.interpolation_fraction)
    if fraction != 1.0:
        base_aoa = float(metadata.get("operating_aoa_deg", design["aoa_deg"]))
        design["aoa_deg"] = base_aoa + fraction * (design["aoa_deg"] - base_aoa)
        for name in ("flapRotation", "flapTranslation", "mainShape", "flapShape"):
            design[name] = fraction * np.asarray(design[name], dtype=float)

    geometry = build_geometry()
    geometry.setDesignVars(
        {
            name: design[name]
            for name in ("flapRotation", "flapTranslation", "mainShape", "flapShape")
        }
    )
    main_profile = geometry.update("mainProfile")[:, :2]
    flap_profile = geometry.update("flapProfile")[:, :2]

    new_metadata = json.loads(json.dumps(metadata))
    flap = new_metadata["flap"]
    old_origin = np.asarray(flap["origin_m"], dtype=float)
    old_angle = float(flap["angle_deg"])
    flap["origin_m"] = (old_origin + design["flapTranslation"]).tolist()
    flap["angle_deg"] = old_angle - float(design["flapRotation"][0])
    flap.setdefault("reference_origin_m", [0.76, -0.040])
    flap.setdefault("reference_angle_deg", -15.0)
    new_metadata["operating_aoa_deg"] = design["aoa_deg"]
    new_metadata["geometry_source"] = "optimization_history"
    if "mainShape" in selected["xuser"] or "flapShape" in selected["xuser"]:
        reference = new_metadata.setdefault("shape_reference", {})
        cumulative_specs = (
            ("main_thickness_ratio", "geometry.mainThickness", 50),
            ("main_volume_ratio", "geometry.mainVolume", 1),
            ("flap_thickness_ratio", "geometry.flapThickness", 36),
            ("flap_volume_ratio", "geometry.flapVolume", 1),
        )
        for metadata_name, function_name, size in cumulative_specs:
            if function_name not in selected["funcs"]:
                continue
            previous = np.ravel(
                np.asarray(reference.get(metadata_name, np.ones(size)), dtype=float)
            )
            if previous.size == 1:
                previous = np.full(size, float(previous[0]))
            current = np.ravel(np.asarray(selected["funcs"][function_name], dtype=float))
            if current.size != size or previous.size != size:
                raise RuntimeError(
                    f"Cannot update {metadata_name}: expected {size} constraint values"
                )
            local_ratio = 1.0 + fraction * (current - 1.0)
            reference[metadata_name] = (previous * local_ratio).tolist()
    lineage = new_metadata.setdefault("optimization_lineage", [])
    lineage.append(
        {
            "history": str(history),
            "exported_utc": datetime.now(timezone.utc).isoformat(),
            "history_iteration": int(selected.get("iter", -1)),
            "major_iteration": bool(selected.get("isMajor", False)),
            "lift_coefficient": lift_coefficient(selected),
        }
    )

    output_dir = args.output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    write_profile(output_dir / "main.dat", "optimized_main", main_profile)
    write_profile(output_dir / "flap.dat", "optimized_flap", flap_profile)
    (output_dir / "geometry.json").write_text(
        json.dumps(new_metadata, indent=2) + "\n", encoding="utf-8"
    )
    summary = {
        "history": str(history),
        "selected_iteration": int(selected.get("iter", -1)),
        "selected_major": bool(selected.get("isMajor", False)),
        "interpolation_fraction": fraction,
        "lift_coefficient": lift_coefficient(selected),
        "aoa_deg": design["aoa_deg"],
        "flap_angle_deg": flap["angle_deg"],
        "flap_origin_m": flap["origin_m"],
        "main_shape_max_mm": float(np.max(np.abs(design["mainShape"])) * 1000.0),
        "flap_shape_max_mm": float(np.max(np.abs(design["flapShape"])) * 1000.0),
        "applied_to_case": args.apply_to_case,
    }
    (output_dir / "selected_design.json").write_text(
        json.dumps(summary, indent=2) + "\n", encoding="utf-8"
    )

    if args.apply_to_case:
        for name in ("main.dat", "flap.dat", "geometry.json"):
            shutil.copy2(output_dir / name, ROOT / "cad" / name)

    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
