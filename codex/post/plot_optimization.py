#!/usr/bin/env python3
"""Create a self-contained Plotly dashboard from a live pyOptSparse history."""

from __future__ import annotations

import argparse
import csv
import filecmp
import html
import json
import os
import pickle
import re
import sqlite3
import subprocess
from pathlib import Path

import numpy as np

from design_scaling import (
    DEFAULT_DV_PHYSICAL_SCALE,
    design_variable_scales,
    optimizer_to_physical,
)
from check_profile_regularity import regularity_metrics, surface_fairness_metrics
import plotly.graph_objects as go
from plotly.subplots import make_subplots


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_HISTORY = ROOT / "OptView.hst"
DEFAULT_OUTPUT = ROOT / "logs" / "optimization_dashboard.html"
DEFAULT_CSV = ROOT / "logs" / "optimization_progress.csv"
DEFAULT_SHAPES = ROOT / "logs" / "optimization_shapes.json"
CONTAINER_NAME = "dafoam-two-element-maxlift"

try:
    GEOMETRY_METADATA = json.loads((ROOT / "cad" / "geometry.json").read_text())
except (OSError, json.JSONDecodeError):
    GEOMETRY_METADATA = {}
BASE_AOA = float(GEOMETRY_METADATA.get("operating_aoa_deg", 2.0))
BASE_FLAP_ANGLE = float(GEOMETRY_METADATA.get("flap", {}).get("angle_deg", -15.0))

# OpenMDAO applies these scalers before pyOptSparse writes xuser to history.
DV_PHYSICAL_SCALE = DEFAULT_DV_PHYSICAL_SCALE

# OpenMDAO has already applied these response scalers to values and bounds in
# the pyOptSparse history. Divide by the scaler for engineering-unit display.
CONSTRAINT_RESPONSE_SCALE = {
    "high_lift.aero_post.nonOrtho": 0.02,
    "high_lift.aero_post.mainSeparation": 1.0 / 0.30,
    "high_lift.aero_post.flapSeparation": 1.0 / 0.30,
    "stall_margin.value": 10.0,
    "geometry.slotGeoGrad_KS": 40.0,
    "geometry.slotGeoGrad_perim": 10.0,
    "geometry.mainCumulativeFairness": 1.0 / 3.5,
    "geometry.flapCumulativeFairness": 1.0 / 3.5,
}


def display_name(name):
    labels = {
        "high_lift.aero_post.skewness": "Mesh skewness",
        "high_lift.aero_post.nonOrtho": "Mesh non-orthogonality",
        "high_lift.aero_post.mainSeparation": "Main separated area",
        "high_lift.aero_post.flapSeparation": "Flap separated area",
        "stall_margin.value": "Positive lift slope",
        "geometry.mainThickness": "Main thickness",
        "geometry.mainVolume": "Main volume",
        "geometry.flapThickness": "Flap thickness",
        "geometry.flapVolume": "Flap volume",
        "geometry.slotGeoGrad_KS": "GeoGrad slot clearance",
        "main_fairness.lower_second_difference": "Main pressure-side FFD fairness",
        "main_fairness.upper_second_difference": "Main suction-side FFD fairness",
        "flap_fairness.lower_second_difference": "Flap pressure-side FFD fairness",
        "flap_fairness.upper_second_difference": "Flap suction-side FFD fairness",
        "geometry.mainCumulativeFairness": "Main cumulative curvature fairness",
        "geometry.flapCumulativeFairness": "Flap cumulative curvature fairness",
        "mainShape": "Main FFD shape",
        "flapShape": "Flap FFD shape",
        "patchV": "Angle of attack",
        "flapRotation": "Flap rotation",
        "flapTranslation": "Flap translation",
    }
    return labels.get(name, name.replace("geometry.", "").replace("high_lift.aero_post.", ""))


def engineering_value(name, value, dv_scales=None):
    value = float(value)
    dv_scales = dv_scales or DV_PHYSICAL_SCALE
    if name == "high_lift.aero_post.nonOrtho":
        return value / CONSTRAINT_RESPONSE_SCALE[name], "°"
    if name.endswith("CumulativeFairness"):
        return value / CONSTRAINT_RESPONSE_SCALE[name], "× analytic"
    if name in CONSTRAINT_RESPONSE_SCALE:
        return value / CONSTRAINT_RESPONSE_SCALE[name], ""
    if name == "mainShape":
        return value / float(dv_scales[name][0]) * 1000.0, "mm"
    if name == "flapShape":
        return value / float(dv_scales[name][0]) * 1000.0, "mm"
    if name in {"patchV", "flapRotation"}:
        return value / float(dv_scales[name][-1]), "°"
    if name == "flapTranslation":
        return value / float(dv_scales[name][0]) * 1000.0, "mm"
    if "_fairness." in name:
        return value, "× limit"
    return value, ""


def bound_limiters(
    values, lower, upper, name, kind, all_components=False, dv_scales=None
):
    value = np.ravel(np.asarray(values, dtype=float))
    lower = np.broadcast_to(np.ravel(np.asarray(lower, dtype=float)), value.shape)
    upper = np.broadcast_to(np.ravel(np.asarray(upper, dtype=float)), value.shape)
    if not np.all(np.isfinite(value)):
        return []

    details = []
    finite_both = (lower > -1.0e20) & (upper < 1.0e20)
    interval = upper - lower
    for side, bound, finite, signed_distance in (
        ("lower", lower, lower > -1.0e20, value - lower),
        ("upper", upper, upper < 1.0e20, upper - value),
    ):
        if not np.any(finite):
            continue
        indices = np.flatnonzero(finite)
        reference = np.maximum(np.abs(bound[finite]), 1.0)
        if kind == "design bound":
            # A design-bound percentage must be independent of OpenMDAO's
            # arbitrary optimizer scaler. Use the full finite DV interval.
            valid_interval = finite_both[finite] & (interval[finite] > 0.0)
            reference = np.where(valid_interval, interval[finite], reference)
        margins = signed_distance[finite] / reference
        active_count = int(np.count_nonzero(margins <= 1.0e-4))
        selected_locals = range(len(indices)) if all_components else [int(np.argmin(margins))]
        for selected_local in selected_locals:
            component = int(indices[selected_local])
            display_value, unit = engineering_value(
                name, value[component], dv_scales=dv_scales
            )
            display_bound, _ = engineering_value(
                name, bound[component], dv_scales=dv_scales
            )
            display_distance, distance_unit = engineering_value(
                name, signed_distance[component], dv_scales=dv_scales
            )
            details.append(
                {
                    "kind": kind,
                    "name": name,
                    "label": display_name(name),
                    "side": side,
                    "component": component,
                    "components": int(value.size),
                    "active_count": active_count,
                    "value": display_value,
                    "bound": display_bound,
                    "distance": display_distance,
                    "distance_unit": distance_unit,
                    "unit": unit,
                    "margin": float(margins[selected_local]),
                }
            )
    return details


def evaluation_limiters(record, con_info, var_info, dv_scales):
    details = []
    for name, info in con_info.items():
        if name not in record["funcs"]:
            continue
        candidate = bound_limiters(
            record["funcs"][name],
            info["lower"],
            info["upper"],
            name,
            "constraint",
            dv_scales=dv_scales,
        )
        # The zero-overlap perimeter response is identically active when the
        # elements do not intersect and is not a useful limiting indicator.
        if name == "geometry.slotGeoGrad_perim":
            candidate = [item for item in candidate if item["margin"] < -1.0e-8]
        details.extend(candidate)
    for name, info in var_info.items():
        if name not in record["xuser"]:
            continue
        details.extend(
            bound_limiters(
                record["xuser"][name],
                info["lower"],
                info["upper"],
                name,
                "design bound",
                dv_scales=dv_scales,
            )
        )
    return sorted(details, key=lambda item: item["margin"])


def rigid_design_bounds(record, var_info, dv_scales):
    details = []
    for name in ("patchV", "flapRotation", "flapTranslation"):
        if name not in record["xuser"] or name not in var_info:
            continue
        info = var_info[name]
        details.extend(
            bound_limiters(
                record["xuser"][name],
                info["lower"],
                info["upper"],
                name,
                "design bound",
                all_components=True,
                dv_scales=dv_scales,
            )
        )
    return details


def component_label(item):
    names = {
        "flapTranslation": ("x", "y"),
    }
    labels = names.get(item["name"], ())
    if item["component"] < len(labels):
        return f"{item['label']} {labels[item['component']]}"
    if item["components"] > 1:
        return f"{item['label']} #{item['component'] + 1}"
    return item["label"]


def parse_args():
    parser = argparse.ArgumentParser()
    parser.add_argument("--history", type=Path, default=DEFAULT_HISTORY)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--csv", type=Path, default=DEFAULT_CSV)
    parser.add_argument("--refresh", type=int, default=20)
    return parser.parse_args()


def archived_history_candidates():
    """Yield histories from the active staged run before older archives."""
    run_pointer = ROOT / "logs" / "staged_run_dir"
    if run_pointer.is_file():
        try:
            run_dir = ROOT / run_pointer.read_text(encoding="utf-8").strip()
        except OSError:
            run_dir = None
        if run_dir is not None:
            yield from sorted(
                run_dir.glob("[0-9][0-9]_joint/OptView.hst"),
                key=lambda item: item.stat().st_mtime_ns if item.is_file() else 0,
                reverse=True,
            )
            for relative in (
                "02_position/OptView.hst",
                "01_shape/OptView.hst",
                "00_seed/OptView.hst",
            ):
                yield run_dir / relative

    archived = sorted(
        ROOT.glob("stages/**/OptView.hst"),
        key=lambda item: item.stat().st_mtime_ns if item.is_file() else 0,
        reverse=True,
    )
    yield from archived


def resolve_history(requested):
    """Use the live history, or the newest valid staged archive if it is absent."""
    if requested.is_file():
        return requested, False
    if requested.resolve() != DEFAULT_HISTORY.resolve():
        raise SystemExit(f"History not found: {requested}")

    seen = set()
    for candidate in archived_history_candidates():
        candidate = candidate.resolve()
        if candidate in seen or not candidate.is_file():
            continue
        seen.add(candidate)
        try:
            _, records = load_history(candidate)
        except (OSError, sqlite3.Error):
            continue
        if records:
            return candidate, True
    raise SystemExit(
        f"Live history not found: {requested}; no readable staged history with evaluations is available"
    )


def named_container_status(name):
    try:
        result = subprocess.run(
            [
                "docker",
                "inspect",
                "--format",
                "{{.State.Status}}|{{.State.ExitCode}}|{{.State.StartedAt}}",
                name,
            ],
            check=False,
            capture_output=True,
            text=True,
            timeout=2,
        )
        if result.returncode == 0:
            status, exit_code, started = result.stdout.strip().split("|", 2)
            return status, int(exit_code), started
    except (OSError, subprocess.SubprocessError, ValueError):
        pass
    return "unknown", -1, ""


def container_status():
    return named_container_status(CONTAINER_NAME)


def load_history(path):
    """Read committed rows without taking a write lock on the live database."""
    connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=3.0)
    try:
        connection.execute("PRAGMA query_only=ON")
        rows = connection.execute("SELECT key, value FROM unnamed ORDER BY rowid").fetchall()
    finally:
        connection.close()

    decoded = {}
    records = []
    for key, blob in rows:
        if key == "optProb":
            # This object requires pyOptSparse to unpickle and is not needed.
            continue
        try:
            value = pickle.loads(blob)
        except (ModuleNotFoundError, pickle.UnpicklingError, AttributeError):
            continue
        if key in {"varInfo", "conInfo", "objInfo", "metadata", "last"}:
            decoded[key] = value
        elif isinstance(value, dict) and "funcs" in value:
            records.append(value)

    # MPI can leave duplicate committed records with millisecond-separated times.
    unique = {}
    for record in records:
        design_array = np.round(np.concatenate([np.ravel(v) for v in record["xuser"].values()]), 12)
        function_array = np.round(np.concatenate([np.ravel(v) for v in record["funcs"].values()]), 12)
        design = tuple(
            np.nan_to_num(design_array, nan=9.87654321e99, posinf=8.7654321e99, neginf=-8.7654321e99)
        )
        functions = tuple(
            np.nan_to_num(function_array, nan=9.87654321e99, posinf=8.7654321e99, neginf=-8.7654321e99)
        )
        signature = (
            record.get("iter"),
            bool(record.get("isMajor", False)),
            record.get("nMajor"),
            design,
            functions,
        )
        if signature not in unique or record.get("time", 0.0) < unique[signature].get("time", 0.0):
            unique[signature] = record
    records = sorted(unique.values(), key=lambda item: item.get("time", 0.0))
    return decoded, records


def physical_dv(record, name, dv_scales):
    return optimizer_to_physical(record, name, dv_scales)


def constraint_metrics(values, info):
    value = np.ravel(np.asarray(values, dtype=float))
    if not np.all(np.isfinite(value)):
        return float("inf"), float("-inf")
    lower = np.broadcast_to(np.ravel(np.asarray(info["lower"], dtype=float)), value.shape)
    upper = np.broadcast_to(np.ravel(np.asarray(info["upper"], dtype=float)), value.shape)
    finite_lower = lower > -1.0e20
    finite_upper = upper < 1.0e20

    violations = []
    margins = []
    if np.any(finite_lower):
        ref = np.maximum(np.abs(lower[finite_lower]), 1.0)
        violations.extend(np.maximum(lower[finite_lower] - value[finite_lower], 0.0) / ref)
        margins.extend((value[finite_lower] - lower[finite_lower]) / ref)
    if np.any(finite_upper):
        ref = np.maximum(np.abs(upper[finite_upper]), 1.0)
        violations.extend(np.maximum(value[finite_upper] - upper[finite_upper], 0.0) / ref)
        margins.extend((upper[finite_upper] - value[finite_upper]) / ref)

    max_violation = float(np.max(violations)) if violations else 0.0
    min_margin = float(np.min(margins)) if margins else np.nan
    return max_violation, min_margin


def history_geometry_metadata(history):
    """Return metadata for the CAD on which this history's DVs were defined."""
    history = history.resolve()
    candidates = []
    if history == DEFAULT_HISTORY.resolve():
        pointer = ROOT / "logs" / "staged_run_dir"
        try:
            run_dir = ROOT / pointer.read_text(encoding="utf-8").strip()
            candidates.extend(
                (cycle / "OptView.hst", cycle / "base" / "cad" / "geometry.json")
                for cycle in sorted(run_dir.glob("[0-9][0-9]_joint"), reverse=True)
            )
        except OSError:
            pass
    if history.parent.name.endswith("_joint"):
        candidates.append(
            (history, history.parent / "base" / "cad" / "geometry.json")
        )
    for candidate_history, metadata_path in candidates:
        try:
            matches = history == candidate_history.resolve() or (
                candidate_history.is_file()
                and filecmp.cmp(history, candidate_history, shallow=False)
            )
            if matches and metadata_path.is_file():
                return json.loads(metadata_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
    return GEOMETRY_METADATA


def process_records(decoded, records, base_metadata=None, dv_scales=None):
    con_info = decoded.get("conInfo", {})
    var_info = decoded.get("varInfo", {})
    base_metadata = base_metadata or GEOMETRY_METADATA
    dv_scales = dv_scales or DV_PHYSICAL_SCALE
    base_aoa = float(base_metadata.get("operating_aoa_deg", BASE_AOA))
    base_flap_angle = float(
        base_metadata.get("flap", {}).get("angle_deg", BASE_FLAP_ANGLE)
    )
    main_bound_mm = (
        float(np.max(np.abs(var_info["mainShape"]["upper"])))
        / float(dv_scales["mainShape"][0])
        * 1000.0
        if "mainShape" in var_info
        else 30.0
    )
    flap_bound_mm = (
        float(np.max(np.abs(var_info["flapShape"]["upper"])))
        / float(dv_scales["flapShape"][0])
        * 1000.0
        if "flapShape" in var_info
        else 15.0
    )
    processed = []
    for evaluation, record in enumerate(records):
        funcs = record["funcs"]
        objective_key = next(
            (key for key in funcs if key.endswith(".CL")),
            next(iter(decoded.get("objInfo", {"objective": {}}))),
        )
        stored_objective = float(np.ravel(funcs[objective_key])[0])
        # This case minimizes -CL, so pyOptSparse stores the negative lift.
        lift = -stored_objective if objective_key.endswith(".CL") else stored_objective

        patch_v = np.ravel(physical_dv(record, "patchV", dv_scales))
        if "patchV" not in record["xuser"]:
            velocity, aoa = 50.0, base_aoa
        elif patch_v.size == 1:
            velocity, aoa = 50.0, float(patch_v[0])
        else:
            velocity, aoa = float(patch_v[0]), float(patch_v[-1])
        rotation = float(physical_dv(record, "flapRotation", dv_scales)[0])
        translation = physical_dv(record, "flapTranslation", dv_scales) * 1000.0
        main_shape = physical_dv(record, "mainShape", dv_scales) * 1000.0
        flap_shape = physical_dv(record, "flapShape", dv_scales) * 1000.0
        main_separation = float(
            np.ravel(funcs.get("high_lift.aero_post.mainSeparation", [np.nan]))[0]
        ) / CONSTRAINT_RESPONSE_SCALE["high_lift.aero_post.mainSeparation"]
        flap_separation = float(
            np.ravel(funcs.get("high_lift.aero_post.flapSeparation", [np.nan]))[0]
        ) / CONSTRAINT_RESPONSE_SCALE["high_lift.aero_post.flapSeparation"]

        margins = {}
        violations = {}
        for name, info in con_info.items():
            if name not in funcs:
                continue
            violation, margin = constraint_metrics(funcs[name], info)
            violations[name] = violation
            margins[name] = margin
        max_violation = max(violations.values(), default=0.0)

        processed.append(
            {
                "evaluation": evaluation,
                "solver_iter": int(record.get("iter", evaluation)),
                "time_s": float(record.get("time", 0.0)),
                "state": "accepted" if record.get("isMajor", False) else "trial",
                "major": bool(record.get("isMajor", False)),
                "failed": bool(record.get("fail", False)),
                "feasible": not record.get("fail", False) and max_violation <= 1.0e-8,
                "lift": lift,
                "aoa": aoa,
                "velocity": velocity,
                "flap_rotation": rotation,
                "total_flap": -base_flap_angle + rotation,
                "translation_x_mm": float(translation[0]),
                "translation_y_mm": float(translation[1]),
                "main_shape_mm": main_shape,
                "flap_shape_mm": flap_shape,
                "main_separation": main_separation,
                "flap_separation": flap_separation,
                "main_shape_bound_mm": main_bound_mm,
                "flap_shape_bound_mm": flap_bound_mm,
                "max_shape_mm": float(max(np.max(np.abs(main_shape)), np.max(np.abs(flap_shape)))),
                "max_violation": max_violation,
                "margins": margins,
                "limiters": evaluation_limiters(
                    record, con_info, var_info, dv_scales
                ),
                "rigid_bounds": rigid_design_bounds(record, var_info, dv_scales),
                "primal_feasibility": record.get("primal_feasibility_residual"),
                "stationarity": record.get("stationarity_residual"),
                "complementarity": record.get("complementarity_residual"),
            }
        )
    return processed


def write_csv(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    fields = [
        "evaluation",
        "solver_iter",
        "time_s",
        "state",
        "feasible",
        "lift",
        "aoa",
        "total_flap",
        "translation_x_mm",
        "translation_y_mm",
        "max_shape_mm",
        "main_separation",
        "flap_separation",
        "max_violation",
    ]
    temporary = path.with_suffix(path.suffix + ".tmp")
    with temporary.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow({field: row[field] for field in fields})
    os.replace(temporary, path)


def update_shape_cache(expected_count, history):
    history_key = os.path.relpath(history.resolve(), ROOT)
    if DEFAULT_SHAPES.is_file():
        try:
            cached = json.loads(DEFAULT_SHAPES.read_text())
            if (
                cached.get("schema_version") == 4
                and cached.get("evaluation_count") == expected_count
                and cached.get("history") == history_key
            ):
                return cached
        except (OSError, json.JSONDecodeError):
            pass

    try:
        group_result = subprocess.run(
            [
                "docker",
                "run",
                "--rm",
                "dafoam/opt-packages:v5.1.0-geograd",
                "getent",
                "group",
                "dafoamuser",
            ],
            check=True,
            capture_output=True,
            text=True,
            timeout=10,
        )
        dafoam_gid = group_result.stdout.strip().split(":")[2]
    except (OSError, subprocess.SubprocessError, IndexError):
        dafoam_gid = str(os.getgid())

    command = [
        "docker",
        "run",
        "--rm",
        "--user",
        f"{os.getuid()}:{os.getgid()}",
        "--group-add",
        dafoam_gid,
        "--env",
        "HOME=/home/dafoamuser",
        "--env",
        "MPLCONFIGDIR=/tmp/matplotlib",
        "--volume",
        f"{ROOT}:/work",
        "--workdir",
        "/work",
        "dafoam/opt-packages:v5.1.0-geograd",
        "bash",
        "-lc",
        "source /home/dafoamuser/dafoam/loadDAFoam.sh >/dev/null 2>&1 && "
        f"python post/export_shapes.py --history {history_key} "
        "--output logs/optimization_shapes.json",
    ]
    try:
        subprocess.run(command, check=True, capture_output=True, text=True, timeout=60)
        return json.loads(DEFAULT_SHAPES.read_text())
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError):
        if DEFAULT_SHAPES.is_file():
            try:
                return json.loads(DEFAULT_SHAPES.read_text())
            except (OSError, json.JSONDecodeError):
                pass
    return {"evaluation_count": 0, "evaluations": []}


def add_objective_plot(fig, rows):
    x = [row["evaluation"] for row in rows]
    y = [row["lift"] for row in rows]
    fig.add_trace(
        go.Scatter(
            x=x,
            y=y,
            mode="lines+markers",
            name="All evaluations",
            line={"color": "#7b8ba3", "dash": "dot"},
            marker={"size": 7},
            hovertemplate="Evaluation %{x}<br>CL %{y:.6f}<extra></extra>",
        ),
        row=1,
        col=1,
    )
    accepted = [row for row in rows if row["major"]]
    feasible = [row for row in rows if row["feasible"]]
    if accepted:
        fig.add_trace(
            go.Scatter(
                x=[row["evaluation"] for row in accepted],
                y=[row["lift"] for row in accepted],
                mode="markers",
                name="Accepted",
                marker={"size": 12, "color": "#00c2a8", "symbol": "diamond"},
            ),
            row=1,
            col=1,
        )
    if feasible:
        fig.add_trace(
            go.Scatter(
                x=[row["evaluation"] for row in feasible],
                y=[row["lift"] for row in feasible],
                mode="markers",
                name="Feasible",
                marker={"size": 9, "color": "#52d273", "symbol": "circle-open"},
            ),
            row=1,
            col=1,
        )


def add_shape_plot(fig, rows, shape_data):
    shapes = {item["evaluation"]: item for item in shape_data.get("evaluations", [])}
    if not shapes:
        return

    feasible = [row for row in rows if row["feasible"] and np.isfinite(row["lift"])]
    best = max(feasible, key=lambda item: item["lift"]) if feasible else None
    accepted = [row for row in rows if row["major"]]
    selections = [
        (rows[0], "Baseline", "#7b8ba3", "dot", 2),
        (best, "Best feasible", "#52d273", "solid", 4),
        (accepted[-1] if accepted else None, "Latest accepted", "#118ab2", "dash", 3),
        (rows[-1], "Latest evaluation", "#ffd166", "solid", 3),
    ]
    plotted = set()
    for row_data, label, color, dash, width in selections:
        if row_data is None or row_data["evaluation"] in plotted or row_data["evaluation"] not in shapes:
            continue
        plotted.add(row_data["evaluation"])
        shape = shapes[row_data["evaluation"]]
        suffix = f" · E{row_data['evaluation']} · CL {row_data['lift']:.4f}"
        for element, show_legend in (("main", True), ("flap", False)):
            points = np.asarray(shape[element], dtype=float)
            fig.add_trace(
                go.Scatter(
                    x=points[:, 0],
                    y=points[:, 1],
                    mode="lines",
                    name=label + suffix,
                    legendgroup=label,
                    showlegend=show_legend,
                    line={"color": color, "dash": dash, "width": width},
                    hovertemplate=f"{html.escape(label)} {element}<br>x %{{x:.5f}} m<br>y %{{y:.5f}} m<extra></extra>",
                ),
                row=4,
                col=1,
            )


def add_magnified_shape_plot(fig, rows, shape_data, magnification=30.0):
    shapes = {item["evaluation"]: item for item in shape_data.get("evaluations", [])}
    if not shapes or 0 not in shapes:
        return

    feasible = [row for row in rows if row["feasible"] and np.isfinite(row["lift"])]
    best = max(feasible, key=lambda item: item["lift"]) if feasible else None
    selected = [
        (best, "Best feasible", "#52d273", "solid", 4),
        (rows[-1], "Latest evaluation", "#ffd166", "dash", 3),
    ]
    baseline = shapes[0]
    for element in ("main", "flap"):
        base_points = np.asarray(baseline[f"{element}_shape_only"], dtype=float)
        fig.add_trace(
            go.Scatter(
                x=base_points[:, 0],
                y=base_points[:, 1],
                mode="lines",
                name="Undeformed reference",
                legendgroup="shape-reference",
                showlegend=element == "main",
                line={"color": "#7b8ba3", "dash": "dot", "width": 2},
                hovertemplate=f"Reference {element}<br>x %{{x:.5f}} m<br>y %{{y:.5f}} m<extra></extra>",
            ),
            row=4,
            col=2,
        )

    plotted = set()
    for row_data, label, color, dash, width in selected:
        if row_data is None or row_data["evaluation"] in plotted or row_data["evaluation"] not in shapes:
            continue
        plotted.add(row_data["evaluation"])
        shape = shapes[row_data["evaluation"]]
        for element in ("main", "flap"):
            base_points = np.asarray(baseline[f"{element}_shape_only"], dtype=float)
            shape_points = np.asarray(shape[f"{element}_shape_only"], dtype=float)
            displacement = shape_points - base_points
            displayed = base_points + magnification * displacement
            displacement_mm = np.linalg.norm(displacement, axis=1) * 1000.0
            fig.add_trace(
                go.Scatter(
                    x=displayed[:, 0],
                    y=displayed[:, 1],
                    customdata=displacement_mm,
                    mode="lines",
                    name=f"{label} · E{row_data['evaluation']} · max {np.max(displacement_mm):.3f} mm",
                    legendgroup=f"magnified-{label}",
                    showlegend=element == "main",
                    line={"color": color, "dash": dash, "width": width},
                    hovertemplate=(
                        f"{html.escape(label)} {element}<br>"
                        f"Displayed {magnification:.0f}×<br>actual displacement %{{customdata:.4f}} mm<extra></extra>"
                    ),
                ),
                row=4,
                col=2,
            )


def build_figure(rows, shape_data):
    fig = make_subplots(
        rows=4,
        cols=2,
        specs=[[{}, {}], [{}, {}], [{}, {}], [{}, {}]],
        row_heights=[0.21, 0.19, 0.24, 0.36],
        subplot_titles=(
            "Lift objective",
            "UNO convergence residuals",
            "Operating variables",
            "Flap translation",
            "Normalized constraint margin",
            "FFD shape-variable usage",
            "Actual geometry (true scale)",
            "FFD shape deformation only (30× magnified)",
        ),
        vertical_spacing=0.10,
        horizontal_spacing=0.10,
    )
    add_objective_plot(fig, rows)

    residual_specs = [
        ("primal_feasibility", "Feasibility", "#f8b400"),
        ("stationarity", "Stationarity", "#ef476f"),
        ("complementarity", "Complementarity", "#9b5de5"),
    ]
    for field, label, color in residual_specs:
        valid = [row for row in rows if row[field] is not None]
        if valid:
            fig.add_trace(
                go.Scatter(
                    x=[row["evaluation"] for row in valid],
                    y=[max(float(row[field]), 1.0e-16) for row in valid],
                    mode="lines+markers",
                    name=label,
                    line={"color": color},
                ),
                row=1,
                col=2,
            )

    x = [row["evaluation"] for row in rows]
    for field, label, color in [
        ("aoa", "AOA [deg]", "#118ab2"),
        ("total_flap", "Total flap [deg]", "#ef476f"),
    ]:
        fig.add_trace(
            go.Scatter(x=x, y=[row[field] for row in rows], mode="lines+markers", name=label, line={"color": color}),
            row=2,
            col=1,
        )

    for field, label, color in [
        ("translation_x_mm", "Flap x [mm]", "#06d6a0"),
        ("translation_y_mm", "Flap y [mm]", "#ffd166"),
    ]:
        fig.add_trace(
            go.Scatter(x=x, y=[row[field] for row in rows], mode="lines+markers", name=label, line={"color": color}),
            row=2,
            col=2,
        )

    constraint_names = sorted({name for row in rows for name in row["margins"]})
    colors = ["#00c2a8", "#118ab2", "#ef476f", "#f8b400", "#9b5de5", "#7b8ba3", "#52d273"]
    for index, name in enumerate(constraint_names):
        # A zero-perimeter constraint is exactly active away from intersection;
        # plotting it would hide the useful distance and mesh margins.
        if name.endswith("slotGeoGrad_perim"):
            continue
        fig.add_trace(
            go.Scatter(
                x=x,
                y=[row["margins"].get(name, np.nan) for row in rows],
                mode="lines+markers",
                name=name.replace("geometry.", "").replace("high_lift.aero_post.", ""),
                line={"color": colors[index % len(colors)]},
            ),
            row=3,
            col=1,
        )
    fig.add_hline(y=0.0, line={"color": "#ef476f", "dash": "dash"}, row=3, col=1)

    shape_matrix = np.vstack(
        [
            np.r_[
                row["main_shape_mm"] / row["main_shape_bound_mm"],
                row["flap_shape_mm"] / row["flap_shape_bound_mm"],
            ]
            * 100.0
            for row in rows
        ]
    )
    labels = [f"M{i + 1}" for i in range(14)] + [f"F{i + 1}" for i in range(10)]
    fig.add_trace(
        go.Heatmap(
            z=shape_matrix,
            x=labels,
            y=x,
            zmin=-100,
            zmax=100,
            colorscale="RdBu_r",
            colorbar={"title": "% bound", "len": 0.28, "y": 0.15},
            hovertemplate="Evaluation %{y}<br>DV %{x}<br>%{z:.1f}% of bound<extra></extra>",
        ),
        row=3,
        col=2,
    )
    add_shape_plot(fig, rows, shape_data)
    add_magnified_shape_plot(fig, rows, shape_data)

    fig.update_yaxes(title_text="CL", row=1, col=1)
    fig.update_yaxes(title_text="Residual", type="log", row=1, col=2)
    fig.update_yaxes(title_text="Degrees", row=2, col=1)
    fig.update_yaxes(title_text="Millimetres", row=2, col=2)
    fig.update_yaxes(title_text="Margin (>0 feasible)", row=3, col=1)
    fig.update_yaxes(title_text="Evaluation", row=3, col=2)
    fig.update_yaxes(title_text="y [m]", scaleanchor="x7", scaleratio=1.0, row=4, col=1)
    fig.update_yaxes(title_text="y [m]", scaleanchor="x8", scaleratio=1.0, row=4, col=2)
    fig.update_xaxes(title_text="Evaluation", row=1, col=1)
    fig.update_xaxes(title_text="Evaluation", row=1, col=2)
    fig.update_xaxes(title_text="Evaluation", row=2, col=1)
    fig.update_xaxes(title_text="Evaluation", row=2, col=2)
    fig.update_xaxes(title_text="Evaluation", row=3, col=1)
    fig.update_xaxes(title_text="x [m]", row=4, col=1)
    fig.update_xaxes(title_text="x [m]", row=4, col=2)

    fig.update_layout(
        template="plotly_dark",
        paper_bgcolor="#0d1424",
        plot_bgcolor="#111a2d",
        height=1580,
        margin={"l": 65, "r": 40, "t": 90, "b": 50},
        legend={"orientation": "h", "yanchor": "bottom", "y": 1.02, "xanchor": "left", "x": 0},
        hovermode="x unified",
    )
    return fig


def load_validated_result():
    path = ROOT / "logs" / "validated_result.json"
    try:
        report = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return report if report.get("validated", False) else None


def load_optional_json(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def active_cycle_number(raw_status, run_dir):
    """Recover the cycle even when validation replaces the cycle status text."""
    match = re.search(r"cycle\s+(\d+)\s*/", raw_status, re.IGNORECASE)
    if match is not None:
        return int(match.group(1))
    if run_dir is None:
        return None
    cycles = []
    for path in run_dir.glob("[0-9][0-9]_joint"):
        match = re.match(r"(\d+)_joint$", path.name)
        if match is not None:
            cycles.append(int(match.group(1)))
    return max(cycles) if cycles else None


def configured_remesh_cycles():
    """Read the active container's configured maximum cycle count."""
    try:
        result = subprocess.run(
            [
                "docker",
                "inspect",
                "--format",
                "{{json .Config.Env}}",
                CONTAINER_NAME,
            ],
            check=False,
            capture_output=True,
            text=True,
            timeout=2,
        )
        if result.returncode == 0:
            for entry in json.loads(result.stdout):
                if entry.startswith("JOINT_MAX_REMESH_CYCLES="):
                    return int(entry.split("=", 1)[1])
    except (OSError, subprocess.SubprocessError, ValueError, TypeError, json.JSONDecodeError):
        pass
    return None


def validation_subphase(run_dir, current_cycle):
    """Describe the active robust-validation substep from durable artifacts."""
    if run_dir is None or current_cycle is None:
        return None
    validation_dir = run_dir / f"{current_cycle:02d}_joint" / "remesh_validation"
    if not validation_dir.is_dir() or (validation_dir / "validation.json").is_file():
        return None

    queued = load_optional_json(validation_dir / "candidates.json")
    queued_count = len(queued) if isinstance(queued, list) else 0
    candidate_root = validation_dir / "candidates"
    iteration_dirs = sorted(
        candidate_root.glob("iteration_*"),
        key=lambda path: path.stat().st_mtime,
    )
    if iteration_dirs:
        candidate_dir = iteration_dirs[-1]
        target = candidate_dir.name.replace("iteration_", "accepted iteration ")
        remaining = max(queued_count - len(iteration_dirs), 0)
    else:
        candidate_dir = candidate_root / "shape_baseline"
        target = "unchanged baseline"
        remaining = queued_count

    report = load_optional_json(candidate_dir / "validation.json") or {}
    if report.get("adjoint_succeeded") is not None:
        substep = "selection/recovery"
    elif (candidate_dir / "adjoint.log").is_file():
        substep = "adjoint restart check"
    elif any(candidate_dir.glob("cold_block_*.log")):
        substep = "cold-start robustness diagnostic"
    elif (candidate_dir / "primary.log").is_file():
        substep = "primary-field capture"
    elif any(candidate_dir.glob("strict_block_*.log")):
        substep = "strict residual convergence"
    elif (candidate_dir / "mesh.log").is_file():
        substep = "fresh-mesh CFD"
    elif candidate_dir.is_dir():
        substep = "fresh mesh generation"
    else:
        substep = "preparing unchanged baseline"

    queue_text = f"; {remaining} accepted candidate{'s' if remaining != 1 else ''} queued"
    return f"Cycle {current_cycle}: validating {target} — {substep}{queue_text}"


def load_workflow_progress():
    """Read the active remesh cycle without depending on the solver process."""
    status_path = ROOT / "logs" / "staged_status.txt"
    pointer_path = ROOT / "logs" / "staged_run_dir"
    try:
        raw_status = status_path.read_text(encoding="utf-8").strip()
    except OSError:
        raw_status = "workflow status unavailable"

    cycle_match = re.search(r"cycle\s+(\d+)\s*/\s*(\d+)", raw_status, re.IGNORECASE)
    total_cycles = int(cycle_match.group(2)) if cycle_match else None

    try:
        run_label = pointer_path.read_text(encoding="utf-8").strip()
        run_dir = ROOT / run_label
    except OSError:
        run_label = ""
        run_dir = None

    current_cycle = active_cycle_number(raw_status, run_dir)
    if total_cycles is None:
        total_cycles = configured_remesh_cycles()

    detailed_status = raw_status
    if "remesh-validating" in raw_status.lower():
        detailed_status = validation_subphase(run_dir, current_cycle) or raw_status

    completed_cycles = 0
    latest_validated_cl = None
    if run_dir is not None:
        convergence_path = run_dir / "convergence.csv"
        try:
            with convergence_path.open(newline="", encoding="utf-8") as stream:
                completed = list(csv.DictReader(stream))
            completed_cycles = len(completed)
            if completed:
                latest_validated_cl = float(completed[-1]["validated_cl"])
        except (OSError, ValueError, KeyError):
            pass

    status_lower = raw_status.lower()
    if "jointly optimizing" in status_lower:
        phase = "JOINT OPTIMIZATION"
    elif "remeshing and comparing" in status_lower or "remesh-validating" in status_lower:
        phase = "REMESH + VALIDATION"
    elif "joint baseline" in status_lower:
        phase = "BASELINE CFD"
    elif "generating the original" in status_lower or "remeshing the current" in status_lower:
        phase = "INITIAL MESH"
    elif "completed" in status_lower:
        phase = "COMPLETED"
    elif "failed" in status_lower:
        phase = "FAILED"
    else:
        phase = raw_status.upper()

    return {
        "raw_status": raw_status,
        "detailed_status": detailed_status,
        "phase": phase,
        "current_cycle": current_cycle,
        "total_cycles": total_cycles,
        "completed_cycles": completed_cycles,
        "latest_validated_cl": latest_validated_cl,
        "run_label": run_label,
        "lift_convergence": load_optional_json(ROOT / "logs" / "lift_convergence.json"),
        "optimizer_settings": load_optional_json(ROOT / "logs" / "optimizer_settings.json"),
    }


def read_cad_profile(path):
    try:
        points = np.loadtxt(path, skiprows=1)
    except (OSError, ValueError):
        return None
    points = np.asarray(points, dtype=float)
    if points.ndim != 2 or points.shape[0] < 3 or points.shape[1] < 2:
        return None
    return points[:, :2]


def load_remesh_geometry_cycles():
    """Load archived base and selected CAD for every cycle in the active run."""
    pointer = ROOT / "logs" / "staged_run_dir"
    try:
        run_label = pointer.read_text(encoding="utf-8").strip()
    except OSError:
        return []
    run_dir = ROOT / run_label
    try:
        raw_status = (ROOT / "logs" / "staged_status.txt").read_text(encoding="utf-8").strip()
    except OSError:
        raw_status = ""
    active_cycle = active_cycle_number(raw_status, run_dir)
    fairness_reference = {}
    reference_cad = run_dir / "00_initial" / "base" / "cad"
    for element in ("main", "flap"):
        reference_points = read_cad_profile(reference_cad / f"{element}.dat")
        if reference_points is not None:
            try:
                fairness_reference[element] = surface_fairness_metrics(reference_points)
            except ValueError:
                pass
    cycles = []
    for cycle_dir in sorted(run_dir.glob("[0-9][0-9]_joint")):
        match = re.match(r"(\d+)_joint$", cycle_dir.name)
        if match is None:
            continue
        base_cad = cycle_dir / "base" / "cad"
        initial = {
            element: read_cad_profile(base_cad / f"{element}.dat")
            for element in ("main", "flap")
        }
        if any(points is None for points in initial.values()):
            continue

        baseline = load_optional_json(cycle_dir / "baseline.json") or {}
        convergence = load_optional_json(cycle_dir / "lift_convergence.json") or {}
        settings = load_optional_json(cycle_dir / "optimizer_settings.json") or {}
        guard = load_optional_json(cycle_dir / "separation_guard.json") or {}
        recovery = load_optional_json(cycle_dir / "remesh_validation" / "recovery.json") or {}
        agreement = load_optional_json(
            cycle_dir / "remesh_validation" / "model_agreement.json"
        ) or {}
        fairness_state = load_optional_json(cycle_dir / "fairness_limit.json") or {}
        validation_path = cycle_dir / "remesh_validation" / "validation.json"
        validation = load_optional_json(validation_path)
        final = None
        selected_iteration = None
        validated_cl = None
        fairness_limit_ratio = None
        if validation is not None and validation.get("validated", False):
            selected_iteration = validation.get("candidate_iteration")
            validated_cl = validation.get("validated_cl")
            selected_text = validation.get("selected_candidate_dir")
            if selected_text:
                selected_dir = Path(str(selected_text))
                if not selected_dir.is_absolute():
                    selected_dir = ROOT / selected_dir
            else:
                selected_dir = (
                    validation_path.parent
                    / "candidates"
                    / (
                        "shape_baseline"
                        if str(selected_iteration) == "base"
                        else f"iteration_{selected_iteration}"
                    )
                )
            selected_regularity = load_optional_json(
                selected_dir / "profile_regularity.json"
            ) or {}
            fairness_limit_ratio = selected_regularity.get(
                "max_curvature_variation_ratio"
            )
            selected_cad = selected_dir / "cad"
            candidate = {
                element: read_cad_profile(selected_cad / f"{element}.dat")
                for element in ("main", "flap")
            }
            if all(points is not None for points in candidate.values()):
                final = candidate

        if validation is not None:
            cycle_status = "VALIDATED"
        elif active_cycle == int(match.group(1)):
            status_lower = raw_status.lower()
            if "jointly optimizing" in status_lower:
                cycle_status = "OPTIMIZING"
            elif "remeshing and comparing" in status_lower or "remesh-validating" in status_lower:
                cycle_status = "VALIDATING"
            elif "baseline" in status_lower:
                cycle_status = "BASELINE CFD"
            else:
                cycle_status = "ACTIVE"
        else:
            cycle_status = "PENDING"

        strict = (validation or {}).get("strict_residual") or {}
        cold = (validation or {}).get("cold_start") or {}
        cold_diagnostic = (validation or {}).get("cold_diagnostic") or {}
        latest_feasible = convergence.get("latest_feasible") or {}
        max_displacement_mm = None
        profile_turn_deg = None
        profile_fairness = None
        if final is not None and all(
            final[element].shape == initial[element].shape for element in ("main", "flap")
        ):
            max_displacement_mm = {
                element: 1000.0
                * float(
                    np.max(
                        np.linalg.norm(final[element] - initial[element], axis=1)
                    )
                )
                for element in ("main", "flap")
            }
            profile_turn_deg = {
                element: regularity_metrics(final[element])["max_turn_deg"]
                for element in ("main", "flap")
            }
            if all(element in fairness_reference for element in ("main", "flap")):
                profile_fairness = {}
                for element in ("main", "flap"):
                    current_fairness = surface_fairness_metrics(final[element])
                    for surface in ("suction", "pressure"):
                        current_variation = current_fairness["surfaces"][surface][
                            "curvature_variation"
                        ]
                        reference_variation = fairness_reference[element]["surfaces"][
                            surface
                        ]["curvature_variation"]
                        profile_fairness[f"{element}_{surface}"] = {
                            "curvature_variation": current_variation,
                            "reference_curvature_variation": reference_variation,
                            "ratio": current_variation / reference_variation,
                        }
        candidate_dirs = sorted(
            {
                path.parent
                for path in (cycle_dir / "remesh_validation" / "candidates").glob(
                    "*/validation.json"
                )
            }
        )
        validated_candidates = 0
        branch_seeded_candidates = 0
        for candidate_dir in candidate_dirs:
            report = load_optional_json(candidate_dir / "validation.json")
            validated_candidates += int(bool(report and report.get("validated", False)))
            branch_seeded_candidates += int(
                bool(report and (report.get("branch_seed") or {}).get("succeeded", False))
            )

        cycles.append(
            {
                "cycle": int(match.group(1)),
                "initial": initial,
                "final": final,
                "initial_cl": baseline.get("CL"),
                "validated_cl": validated_cl,
                "selected_iteration": selected_iteration,
                "status": cycle_status,
                "optimizer_cl": latest_feasible.get("lift"),
                "optimizer_termination": convergence.get("optimizer_termination"),
                "main_separation": strict.get("main_separation"),
                "flap_separation": strict.get("flap_separation"),
                "cold_cl": cold.get("CL"),
                "cold_force_stable": (validation or {}).get("cold_force_stable"),
                "cold_diagnostic": cold_diagnostic,
                "optimizer_main_limit": settings.get("optimizer_main_separation_limit"),
                "optimizer_flap_limit": settings.get("optimizer_flap_separation_limit"),
                "physical_main_limit": settings.get("physical_main_separation_limit"),
                "physical_flap_limit": settings.get("physical_flap_separation_limit"),
                "guard": guard,
                "recovery": recovery,
                "agreement": agreement,
                "fairness_state": fairness_state,
                "max_displacement_mm": max_displacement_mm,
                "profile_turn_deg": profile_turn_deg,
                "profile_fairness": profile_fairness,
                "fairness_limit_ratio": fairness_limit_ratio,
                "candidate_count": len(candidate_dirs),
                "validated_candidate_count": validated_candidates,
                "branch_seeded_candidate_count": branch_seeded_candidates,
                "artifacts": os.path.relpath(cycle_dir, ROOT),
            }
        )
    return cycles


def load_u_field_plots():
    """Load rendered accepted-state velocity fields for the active staged run."""
    pointer = ROOT / "logs" / "staged_run_dir"
    try:
        run_label = pointer.read_text(encoding="utf-8").strip()
    except OSError:
        return {"plots": [], "speed_range_m_per_s": [0.0, 150.0]}
    run_dir = Path(run_label)
    if not run_dir.is_absolute():
        run_dir = ROOT / run_dir
    manifest = load_optional_json(
        ROOT / "logs" / "u_fields" / run_dir.name / "manifest.json"
    )
    if not isinstance(manifest, dict) or not isinstance(manifest.get("plots"), list):
        return {"plots": [], "speed_range_m_per_s": [0.0, 150.0]}
    plots = []
    for item in manifest["plots"]:
        if not isinstance(item, dict) or not item.get("image"):
            continue
        image_path = ROOT / "logs" / str(item["image"])
        if image_path.is_file():
            plots.append(item)
    return {
        "plots": plots,
        "speed_range_m_per_s": manifest.get("speed_range_m_per_s", [0.0, 150.0]),
        "failures": manifest.get("failures", []),
    }


def u_field_gallery_markup(data):
    plots = data.get("plots", [])
    speed_range = data.get("speed_range_m_per_s", [0.0, 150.0])
    if not plots:
        return """
<section class="u-field-gallery"><h2>Accepted-iteration velocity fields</h2>
<p class="empty-gallery">No accepted U field has been rendered yet. The dashboard watcher renders one as soon as an accepted field state is archived.</p>
</section>"""

    default_index = len(plots) - 1
    selected_indices = [index for index, item in enumerate(plots) if item.get("selected")]
    if selected_indices:
        default_index = selected_indices[-1]
    browser_data = []
    options = []
    for index, item in enumerate(plots):
        cl = item.get("cl")
        cl_text = f" · CL {float(cl):.6f}" if cl is not None else ""
        kind = (
            "optimizer major"
            if item.get("kind") == "optimizer_accepted"
            else "fresh-mesh validation"
        )
        selected_text = " · SELECTED" if item.get("selected") else ""
        label = f"{item.get('label', item.get('key', index))}{cl_text}{selected_text}"
        options.append(
            f'<option value="{index}"{" selected" if index == default_index else ""}>'
            f"{html.escape(label)}</option>"
        )
        browser_data.append(
            {
                "key": item.get("key", str(index)),
                "image": item["image"],
                "label": label,
                "kind": kind,
                "state": item.get("state", ""),
            }
        )
    encoded = json.dumps(browser_data, separators=(",", ":")).replace("<", "\\u003c")
    speed_text = f"{float(speed_range[0]):.0f}–{float(speed_range[1]):.0f} m/s"
    initial = browser_data[default_index]
    return f"""
<section class="u-field-gallery"><h2>Accepted-iteration velocity fields</h2>
<p>Mid-span <strong>|U|</strong> on a fixed {html.escape(speed_text)} colour scale, so every iteration is directly comparable. Optimizer-major plots are exact DAFoam derivative states; fresh-mesh plots are candidates that passed strict restartability validation.</p>
<div class="u-field-controls"><button type="button" id="u-field-prev">← Previous</button>
<select id="u-field-select" aria-label="Accepted velocity-field iteration">{''.join(options)}</select>
<button type="button" id="u-field-next">Next →</button></div>
<p id="u-field-caption">{html.escape(initial['label'])} · {html.escape(initial['kind'])}</p>
<img id="u-field-image" src="{html.escape(initial['image'])}" alt="Accepted iteration velocity magnitude field">
<p class="artifact-path" id="u-field-state">Field state: <code>{html.escape(initial['state'])}</code></p>
<script>
(() => {{
  const plots = {encoded};
  const select = document.getElementById("u-field-select");
  const image = document.getElementById("u-field-image");
  const caption = document.getElementById("u-field-caption");
  const state = document.getElementById("u-field-state");
  const storageKey = "dafoam-u-field-selection";
  const saved = sessionStorage.getItem(storageKey);
  const savedIndex = plots.findIndex(item => item.key === saved);
  if (savedIndex >= 0) select.value = String(savedIndex);
  function show(index) {{
    index = (index + plots.length) % plots.length;
    const item = plots[index];
    select.value = String(index);
    image.src = item.image;
    caption.textContent = `${{item.label}} · ${{item.kind}}`;
    state.querySelector("code").textContent = item.state;
    sessionStorage.setItem(storageKey, item.key);
  }}
  select.addEventListener("change", () => show(Number(select.value)));
  document.getElementById("u-field-prev").addEventListener("click", () => show(Number(select.value) - 1));
  document.getElementById("u-field-next").addEventListener("click", () => show(Number(select.value) + 1));
  show(Number(select.value));
}})();
</script></section>"""


def load_structured_mesh_steps():
    """Load every fixed-topology mesh attempt and its latest CFD validation."""
    run_root = ROOT / "structured_mesh" / "runs"
    manifest = load_optional_json(
        ROOT / "logs" / "structured_mesh_snapshots" / "manifest.json"
    ) or {}
    snapshot_by_run = {
        str(item.get("run")): item.get("snapshot")
        for item in manifest.get("steps", [])
        if isinstance(item, dict)
    }

    current_mesh = ""
    try:
        current_mesh = (ROOT / "logs" / "structured-mesh-trial.path").read_text(
            encoding="utf-8"
        ).strip()
    except OSError:
        pass
    mesh_container_state, mesh_exit, _ = named_container_status(
        "dafoam-structured-mesh-trial"
    )

    current_validation = ""
    try:
        current_validation = (ROOT / "logs" / "structured-primal.path").read_text(
            encoding="utf-8"
        ).strip()
    except OSError:
        pass
    primal_container_state, primal_exit, _ = named_container_status(
        "dafoam-structured-primal"
    )

    validations_by_mesh = {}
    validation_root = ROOT / "structured_mesh" / "primal_validations"
    validation_dirs = sorted(validation_root.glob("*")) if validation_root.is_dir() else []
    for validation_dir in validation_dirs:
        launch = load_optional_json(validation_dir / "launch.json") or {}
        mesh_run = str(launch.get("mesh_run", ""))
        if not mesh_run:
            continue
        comparison = load_optional_json(validation_dir / "comparison.json")
        relative = str(validation_dir.relative_to(ROOT))
        if comparison:
            status = "VALIDATED"
        elif relative == current_validation and primal_container_state == "running":
            status = "RUNNING"
        elif relative == current_validation and primal_container_state == "exited":
            status = f"FAILED ({primal_exit})" if primal_exit else "INCOMPLETE"
        elif (validation_dir / "primal.log").is_file():
            status = "FAILED"
        else:
            status = "PREPARING"
        validations_by_mesh.setdefault(mesh_run, []).append(
            {
                "path": relative,
                "status": status,
                "ranks": launch.get("ranks"),
                "comparison": comparison,
            }
        )

    steps = []
    run_dirs = sorted(run_root.glob("*")) if run_root.is_dir() else []
    for index, run_dir in enumerate(run_dirs, 1):
        if not run_dir.is_dir():
            continue
        relative = str(run_dir.relative_to(ROOT))
        summary = load_optional_json(run_dir / "case" / "mesh_summary.json") or {}
        generator = load_optional_json(run_dir / "case" / "generator_metadata.json") or {}
        if summary.get("valid"):
            status = "VALID"
        elif relative == current_mesh and mesh_container_state == "running":
            status = "RUNNING"
        elif relative == current_mesh and mesh_container_state == "exited":
            status = f"FAILED ({mesh_exit})" if mesh_exit else "INCOMPLETE"
        elif (run_dir / "pipeline.log").is_file():
            status = "FAILED"
        else:
            status = "PREPARING"

        diagnostic = ""
        for path in (
            run_dir / "pipeline.log",
            run_dir / "case" / "logs" / "generator.log",
        ):
            try:
                lines = [
                    line.strip()
                    for line in path.read_text(
                        encoding="utf-8", errors="replace"
                    ).splitlines()
                    if line.strip()
                ]
            except OSError:
                continue
            if lines:
                diagnostic = lines[-1][-240:]
                break
        quality = summary.get("openfoam_quality", {})
        topology = summary.get("multiblock_topology") or {}
        body_fitted = summary.get("body_fitted_topology") or {}
        outer_core_cells = body_fitted.get("outer_core_cells") or {}
        full_quad_core = bool(body_fitted) and not bool(
            outer_core_cells.get("triangles", 0)
        ) and bool(outer_core_cells.get("quadrilaterals", 0))
        layer = generator.get("config", {}).get("boundary_layer", {})
        validations = validations_by_mesh.get(relative, [])
        non_hex = summary.get("gmsh_elements", {}).get(
            "non_hexahedral_volume_cells", 0
        )
        first_height = layer.get("first_height_m")
        if body_fitted:
            heights = body_fitted.get("minimum_first_cell_height_m") or {}
            if heights:
                first_height = min(float(value) for value in heights.values())
        steps.append(
            {
                "index": index,
                "stamp": run_dir.name,
                "path": relative,
                "status": status,
                "snapshot": snapshot_by_run.get(relative),
                "cells": summary.get("gmsh_elements", {}).get("volume_cells"),
                "all_hex": (not bool(non_hex)) if summary else None,
                "cell_topology": (
                    "all hex (quad core)"
                    if full_quad_core
                    else "structured hex O-grids + prism core"
                    if body_fitted
                    else ("all hex" if summary and not bool(non_hex) else "—")
                ),
                "aspect": quality.get("max_aspect_ratio"),
                "non_ortho": quality.get("max_non_orthogonality_deg"),
                "skewness": quality.get("max_skewness"),
                "first_height_um": (
                    1.0e6 * float(first_height)
                    if first_height is not None
                    else None
                ),
                "topology_kind": (
                    "two O-grids + conformal all-quad core"
                    if full_quad_core
                    else "two continuous body-fitted O-grids"
                    if body_fitted.get("generator")
                    == "two_continuous_body_fitted_ogrids_v1"
                    else (
                        "explicit transfinite multi-block"
                        if topology.get("generator") == "explicit_transfinite_multiblock_v1"
                        else "recombined all-quad prototype"
                    )
                ),
                "blocks": (
                    body_fitted.get("structured_zones")
                    if body_fitted
                    else topology.get("total_transfinite_blocks")
                ),
                "ogrid_blocks": (
                    body_fitted.get("structured_zones")
                    if body_fitted
                    else topology.get("ogrid_blocks")
                ),
                "wake_blocks": topology.get("wake_blocks"),
                "slot_blocks": topology.get("slot_blocks"),
                "diagnostic": diagnostic,
                "validation": validations[-1] if validations else None,
            }
        )
    return steps


def structured_mesh_gallery_markup(steps):
    if not steps:
        return """
<section class="structured-mesh-gallery"><h2>Fixed-topology structured-mesh workflow</h2>
<p class="empty-gallery">No structured-mesh step has been launched yet.</p></section>"""

    def metric(value, digits=2, suffix=""):
        return "—" if value is None else f"{float(value):.{digits}f}{suffix}"

    cards = []
    for item in steps:
        status = item["status"]
        status_class = (
            "valid" if status == "VALID" else "running" if status == "RUNNING" else "failed"
        )
        if item.get("snapshot"):
            image = (
                f'<img src="{html.escape(item["snapshot"])}" '
                f'alt="Structured mesh step {item["index"]}">'
            )
        else:
            image = '<div class="mesh-snapshot-missing">No mesh snapshot: generation stopped before a complete MSH file.</div>'
        validation = item.get("validation")
        if validation:
            comparison = validation.get("comparison") or {}
            if comparison:
                validation_text = (
                    f"{validation['status']} · CL {float(comparison['structured_cl']):.6f} · "
                    f"ΔCL {float(comparison['delta_cl']):+.5f}"
                )
            else:
                ranks = validation.get("ranks")
                validation_text = validation["status"] + (
                    f" · {ranks} ranks" if ranks is not None else ""
                )
        else:
            validation_text = "not launched"
        diagnostic = (
            f'<p class="mesh-diagnostic">{html.escape(item["diagnostic"])}</p>'
            if item.get("diagnostic") and status != "VALID"
            else ""
        )
        cells_text = "—" if item["cells"] is None else f"{int(item['cells']):,}"
        blocks_text = "—" if item["blocks"] is None else f"{int(item['blocks']):,}"
        ogrid_blocks_text = (
            "—" if item["ogrid_blocks"] is None else str(int(item["ogrid_blocks"]))
        )
        wake_blocks_text = (
            "—" if item["wake_blocks"] is None else str(int(item["wake_blocks"]))
        )
        slot_blocks_text = (
            "—" if item["slot_blocks"] is None else str(int(item["slot_blocks"]))
        )
        cards.append(
            f'<article class="mesh-step {status_class}">'
            f'<div class="mesh-step-head"><h3>Step {item["index"]} · {html.escape(item["stamp"])}</h3>'
            f'<strong>{html.escape(status)}</strong></div>{image}'
            '<dl class="mesh-metrics">'
            f'<div><dt>Cells</dt><dd>{cells_text}</dd></div>'
            f'<div><dt>Cell topology</dt><dd>{html.escape(item["cell_topology"])}</dd></div>'
            f'<div><dt>Generator</dt><dd>{html.escape(item["topology_kind"])}</dd></div>'
            f'<div><dt>First layer</dt><dd>{metric(item["first_height_um"], 0, " µm")}</dd></div>'
            f'<div><dt>Structured zones</dt><dd>{blocks_text}</dd></div>'
            f'<div><dt>O/C-grid zones</dt><dd>{ogrid_blocks_text}</dd></div>'
            f'<div><dt>Wake blocks</dt><dd>{wake_blocks_text}</dd></div>'
            f'<div><dt>Slot blocks</dt><dd>{slot_blocks_text}</dd></div>'
            f'<div><dt>Max aspect</dt><dd>{metric(item["aspect"], 1)}</dd></div>'
            f'<div><dt>Max non-ortho</dt><dd>{metric(item["non_ortho"], 1, "°")}</dd></div>'
            f'<div><dt>Max skewness</dt><dd>{metric(item["skewness"], 2)}</dd></div>'
            f'</dl><p><strong>Primary validation:</strong> {html.escape(validation_text)}</p>'
            f'{diagnostic}<p class="artifact-path"><code>{html.escape(item["path"])}</code></p>'
            '</article>'
        )
    return f"""
<section class="structured-mesh-gallery"><h2>Fixed-topology mesh workflow</h2>
<p>One immutable snapshot is retained for every generation step. The current generator uses exactly one periodic body-fitted O-grid zone per airfoil and a conformal outer core; older prototypes remain labelled separately. Successful meshes report exact topology and OpenFOAM quality metrics, and each primary result is associated with its source mesh.</p>
<div class="mesh-step-grid">{''.join(cards)}</div></section>"""


def build_remesh_geometry_figure(cycles):
    if not cycles:
        return None
    magnification = 20.0
    columns = 2
    rows = len(cycles)
    titles = []
    for item in cycles:
        initial_cl = item.get("initial_cl")
        final_cl = item.get("validated_cl")
        if final_cl is None:
            state = "final geometry pending"
            difference_title = "deformation view pending"
        elif initial_cl is None:
            state = f"validated CL {float(final_cl):.5f}"
            difference_title = f"coordinate displacement ×{magnification:.0f}"
        else:
            state = f"CL {float(initial_cl):.5f} → {float(final_cl):.5f}"
            difference_title = f"coordinate displacement ×{magnification:.0f}"
        iteration = item.get("selected_iteration")
        if iteration is not None:
            state += f" · selected {iteration}"
        max_displacement = {}
        if item.get("final") is not None:
            for element in ("main", "flap"):
                initial_points = item["initial"][element]
                final_points = item["final"][element]
                if initial_points.shape == final_points.shape:
                    max_displacement[element] = 1000.0 * float(
                        np.max(np.linalg.norm(final_points - initial_points, axis=1))
                    )
        displacement_text = ""
        if len(max_displacement) == 2:
            displacement_text = (
                f" · Δmax M {max_displacement['main']:.3f}"
                f" / F {max_displacement['flap']:.3f} mm"
            )
        titles.extend(
            [
                f"Cycle {item['cycle']} actual CAD · {state}{displacement_text}",
                f"Cycle {item['cycle']} · {difference_title} (visual only)",
            ]
        )

    figure = make_subplots(
        rows=rows,
        cols=columns,
        subplot_titles=titles,
        horizontal_spacing=0.08,
        vertical_spacing=min(0.16, 0.30 / max(rows, 1)),
    )
    styles = {
        ("initial", "main"): ("Initial main", "#a8b8d8", "dash"),
        ("initial", "flap"): ("Initial flap", "#8091b2", "dash"),
        ("final", "main"): ("Selected main", "#52d273", "solid"),
        ("final", "flap"): ("Selected flap", "#ffd166", "solid"),
    }

    def set_equal_axes(row, col, point_sets):
        if not point_sets:
            return
        combined = np.vstack(point_sets)
        x_min, y_min = np.min(combined, axis=0)
        x_max, y_max = np.max(combined, axis=0)
        padding = 0.04 * max(x_max - x_min, 1.0e-3)
        axis_number = (row - 1) * columns + col
        scale_anchor = "x" if axis_number == 1 else f"x{axis_number}"
        figure.update_xaxes(range=[x_min - padding, x_max + padding], row=row, col=col)
        figure.update_yaxes(
            range=[y_min - padding, y_max + padding],
            scaleanchor=scale_anchor,
            scaleratio=1.0,
            row=row,
            col=col,
        )
        figure.update_xaxes(title_text="x [m]", row=row, col=col)
        figure.update_yaxes(title_text="y [m]", row=row, col=col)

    for index, item in enumerate(cycles):
        row = index + 1
        actual_points = []
        for state_name in ("initial", "final"):
            geometry = item.get(state_name)
            if geometry is None:
                continue
            for element in ("main", "flap"):
                points = geometry[element]
                actual_points.append(points)
                name, color, dash = styles[(state_name, element)]
                customdata = None
                if state_name == "final" and points.shape == item["initial"][element].shape:
                    customdata = 1000.0 * np.linalg.norm(
                        points - item["initial"][element], axis=1
                    )
                figure.add_trace(
                    go.Scatter(
                        x=points[:, 0],
                        y=points[:, 1],
                        mode="lines",
                        name=name,
                        legendgroup=name,
                        showlegend=index == 0,
                        line={"color": color, "width": 2.5, "dash": dash},
                        customdata=customdata,
                        hovertemplate=(
                            f"Cycle {item['cycle']} · {name}<br>"
                            "x %{x:.5f} m<br>y %{y:.5f} m"
                            + ("<br>coordinate Δ %{customdata:.4f} mm" if customdata is not None else "")
                            + "<extra></extra>"
                        ),
                    ),
                    row=row,
                    col=1,
                )
        set_equal_axes(row, 1, actual_points)

        magnified_points = []
        for element in ("main", "flap"):
            initial_points = item["initial"][element]
            final_geometry = item.get("final")
            if final_geometry is None or final_geometry[element].shape != initial_points.shape:
                points = initial_points
                name, color, dash = styles[("initial", element)]
            else:
                displacement = final_geometry[element] - initial_points
                points = initial_points + magnification * displacement
                name = f"Selected Δ×{magnification:.0f} {element}"
                color = styles[("final", element)][1]
                dash = "solid"
                figure.add_trace(
                    go.Scatter(
                        x=initial_points[:, 0],
                        y=initial_points[:, 1],
                        mode="lines",
                        name=f"Initial {element} (Δ view)",
                        legendgroup=f"delta-initial-{element}",
                        showlegend=False,
                        line={"color": styles[("initial", element)][1], "width": 1.5, "dash": "dot"},
                        hoverinfo="skip",
                    ),
                    row=row,
                    col=2,
                )
                magnified_points.append(initial_points)
            figure.add_trace(
                go.Scatter(
                    x=points[:, 0],
                    y=points[:, 1],
                    mode="lines",
                    name=name,
                    legendgroup=name,
                    showlegend=False,
                    line={"color": color, "width": 2.5, "dash": dash},
                    hovertemplate=(
                        f"Cycle {item['cycle']} · {name}<br>"
                        "x %{x:.5f} m<br>y %{y:.5f} m<extra></extra>"
                    ),
                ),
                row=row,
                col=2,
            )
            magnified_points.append(points)
        set_equal_axes(row, 2, magnified_points)

    figure.update_layout(
        template="plotly_dark",
        paper_bgcolor="#0d1424",
        plot_bgcolor="#111a2d",
        height=390 * rows + 110,
        margin={"l": 65, "r": 40, "t": 105, "b": 55},
        legend={"orientation": "h", "yanchor": "bottom", "y": 1.04, "x": 0},
        hovermode="closest",
    )
    return figure


def remesh_cycle_summary_markup(cycles):
    if not cycles:
        return """
        <section class="table-wrap remesh-summary"><h2>Remesh-cycle summary</h2>
        <p>No remesh-cycle archive exists yet.</p></section>
        """

    def number(value, digits=5):
        return "—" if value is None else f"{float(value):.{digits}f}"

    rows = []
    for item in cycles:
        initial_cl = item.get("initial_cl")
        validated_cl = item.get("validated_cl")
        gain = (
            None
            if initial_cl is None or validated_cl is None
            else float(validated_cl) - float(initial_cl)
        )
        shear = (
            "—"
            if item.get("main_separation") is None or item.get("flap_separation") is None
            else f"{float(item['main_separation']):.5f} / {float(item['flap_separation']):.5f}"
        )
        optimizer_guard = (
            "—"
            if item.get("optimizer_main_limit") is None
            or item.get("optimizer_flap_limit") is None
            else f"{float(item['optimizer_main_limit']):.4f} / {float(item['optimizer_flap_limit']):.4f}"
        )
        guard = item.get("guard") or {}
        if guard.get("guard_tightened", False):
            elements = "/".join(guard.get("tightened_elements", []))
            feedback = (
                f"tighten {elements} → "
                f"{float(guard['next_main_limit']):.4f}/"
                f"{float(guard['next_flap_limit']):.4f}"
            )
        elif guard.get("validation_mismatch", False):
            feedback = "remesh mismatch; guard unchanged"
        elif guard:
            feedback = "no guard change"
        else:
            feedback = "pending"
        fairness_state = item.get("fairness_state") or {}
        if fairness_state.get("fairness_limited", False):
            maximum = fairness_state.get("maximum_selected_ratio")
            rejected = int(fairness_state.get("fairness_rejection_count", 0))
            feedback = (
                f"curvature-bound {float(maximum):.3f}× · "
                f"{rejected} pre-mesh rejects"
            )
        recovery = item.get("recovery") or {}
        if recovery.get("recovery_triggered", False):
            targets = ", ".join(str(value) for value in recovery.get("backtrack_targets", []))
            recovery_text = (
                f"alternates [{targets}] → CL "
                f"{float(recovery['best_after_recovery']):.5f}"
            )
        elif recovery.get("primary_target") is not None:
            recovery_text = f"primary {recovery['primary_target']} sufficient"
        else:
            recovery_text = "pending"
        agreement = item.get("agreement") or {}
        if agreement:
            ratio = agreement.get("agreement_ratio")
            ratio_text = "—" if ratio is None else f"ρ={float(ratio):.3f}"
            trust_text = f"{agreement.get('decision', '—')} · {ratio_text}"
        else:
            trust_text = "pending"
        displacement = item.get("max_displacement_mm")
        displacement_text = (
            "—"
            if displacement is None
            else f"{displacement['main']:.3f} / {displacement['flap']:.3f} mm"
        )
        profile_turn = item.get("profile_turn_deg")
        profile_turn_text = (
            "—"
            if profile_turn is None
            else f"{profile_turn['main']:.2f}° / {profile_turn['flap']:.2f}°"
        )
        fairness = item.get("profile_fairness") or {}
        fairness_values = []
        for key in (
            "main_suction",
            "main_pressure",
            "flap_suction",
            "flap_pressure",
        ):
            metric = fairness.get(key)
            fairness_values.append(
                "—"
                if metric is None
                else (
                    f"{float(metric['curvature_variation']):.2f} · "
                    f"{float(metric['ratio']):.2f}×"
                )
            )
        fairness_html = "".join(
            f"<td>{html.escape(value)}</td>" for value in fairness_values
        )
        candidates = (
            "—"
            if not item.get("candidate_count")
            else (
                f"{item['validated_candidate_count']}/{item['candidate_count']} valid · "
                f"{item['branch_seeded_candidate_count']} mapped"
            )
        )
        cold_diagnostic = item.get("cold_diagnostic") or {}
        if cold_diagnostic:
            if cold_diagnostic.get("force_stable", False):
                cold_state = "stable"
            elif cold_diagnostic.get("bounded", False):
                cold_state = "bounded/unsteady"
            else:
                cold_state = "left bounded branch"
            cold_text = (
                f"{cold_state} · CL {number(item.get('cold_cl'))} · diagnostic only"
            )
        elif item.get("cold_cl") is not None:
            cold_state = "stable" if item.get("cold_force_stable") else "inconsistent"
            cold_text = f"{cold_state} · CL {number(item.get('cold_cl'))} · legacy"
        else:
            cold_text = "—"
        selected = item.get("selected_iteration")
        selected_text = "—" if selected is None else str(selected)
        optimizer_text = number(item.get("optimizer_cl"))
        if item.get("optimizer_termination"):
            optimizer_text += " KKT" if item["optimizer_termination"] == "Feasible KKT point" else ""
        status = str(item.get("status", "PENDING"))
        css = "cycle-complete" if status == "VALIDATED" else "cycle-running"
        rows.append(
            f'<tr class="{css}"><td>{item["cycle"]}</td>'
            f"<td>{html.escape(status)}</td>"
            f"<td>{number(initial_cl)}</td><td>{optimizer_text}</td>"
            f"<td>{number(validated_cl)}</td><td>{number(gain, 5)}</td>"
            f"<td>{html.escape(selected_text)}</td><td>{html.escape(candidates)}</td>"
            f"<td>{html.escape(cold_text)}</td>"
            f"<td>{html.escape(shear)}</td><td>{html.escape(optimizer_guard)}</td>"
            f"<td>{html.escape(feedback)}</td><td>{html.escape(recovery_text)}</td>"
            f"<td>{html.escape(trust_text)}</td>"
            f"<td>{html.escape(profile_turn_text)}</td>"
            f"{fairness_html}"
            f"<td>{html.escape(displacement_text)}</td>"
            f"<td><code>{html.escape(item['artifacts'])}</code></td></tr>"
        )

    run_root = str(Path(cycles[0]["artifacts"]).parent)
    return f"""
    <section class="table-wrap remesh-summary"><h2>Remesh-cycle summary</h2>
      <p>Archive root: <code>{html.escape(run_root)}</code>. Optimizer CL is the final feasible
      deformed-mesh endpoint; validated CL is the strict solution on the newly generated mesh.
      Separated-area values and fixed optimizer caps are shown as main / flap. Max CAD turn
      reports adjacent-segment angle away from the leading/trailing edges; the validation gate
      rejects values above 5°. Each fairness cell reports dimensionless curvature variation and
      its ratio to the same surface on the original analytic CAD. The cumulative gate accepts
      ratios no larger than the archived candidate limit (3.5× by default), and its smooth
      counterpart is also enforced directly by the optimizer. Cold-start behavior is diagnostic
      only for new mapped-branch runs and cannot veto a strict, adjoint-restartable state.</p>
      <table><thead><tr><th>Cycle</th><th>State</th><th>Initial CL</th><th>Optimizer endpoint CL</th>
      <th>Validated CL</th><th>Validated ΔCL</th><th>Selected</th><th>Candidates</th>
      <th>Cold-start robustness</th><th>Strict separated area M/F</th><th>Opt cap M/F</th><th>Remesh policy</th>
      <th>Direction recovery</th><th>Trust update</th><th>Max CAD turn M/F</th>
      <th>Main suction fairness</th><th>Main pressure fairness</th>
      <th>Flap suction fairness</th><th>Flap pressure fairness</th>
      <th>Max CAD Δ M/F</th><th>Artifacts</th></tr></thead>
      <tbody>{''.join(rows)}</tbody></table>
    </section>
    """


def summary_markup(
    rows, metadata, status, started, history, archived_fallback, validation, workflow
):
    latest = rows[-1]
    feasible = [row for row in rows if row["feasible"]]
    best = max(feasible, key=lambda row: row["lift"]) if feasible else None
    status_class = "running" if status == "running" else "stopped"
    accepted_rows = [row for row in rows if row["major"] and row["feasible"]]
    limiter_row = accepted_rows[-1] if accepted_rows else latest
    close_limiters = [item for item in limiter_row["limiters"] if item["margin"] <= 1.0e-2]
    primary = close_limiters[0] if close_limiters else limiter_row["limiters"][0]
    active_count = sum(item["margin"] <= 1.0e-4 for item in limiter_row["limiters"])
    lift_convergence = workflow.get("lift_convergence") or {}
    lift_thresholds = lift_convergence.get("thresholds") or {}
    convergence_status = str(lift_convergence.get("status", "pending")).upper()
    convergence_streak = lift_convergence.get("stable_window_streak")
    required_windows = lift_thresholds.get("required_windows")
    objective_range = lift_convergence.get("objective_range")
    if convergence_streak is not None and required_windows is not None:
        convergence_value = f"{convergence_status} · {convergence_streak}/{required_windows}"
    else:
        convergence_value = convergence_status
    objective_range_value = (
        f"{float(objective_range):.3e}" if objective_range is not None else "—"
    )
    optimizer_settings = workflow.get("optimizer_settings") or {}
    primal_tol = optimizer_settings.get("uno_primal_tolerance")
    dual_tol = optimizer_settings.get("uno_dual_tolerance")
    kkt_value = (
        f"P {float(primal_tol):.0e} · D {float(dual_tol):.0e}"
        if primal_tol is not None and dual_tol is not None
        else "—"
    )
    optimizer_main_separation = optimizer_settings.get("optimizer_main_separation_limit")
    optimizer_flap_separation = optimizer_settings.get("optimizer_flap_separation_limit")
    physical_main_separation = optimizer_settings.get("physical_main_separation_limit")
    physical_flap_separation = optimizer_settings.get("physical_flap_separation_limit")
    shear_guard_value = (
        f"M {float(optimizer_main_separation):.4f}/{float(physical_main_separation):.4f} · "
        f"F {float(optimizer_flap_separation):.4f}/{float(physical_flap_separation):.4f}"
        if None
        not in (
            optimizer_main_separation,
            optimizer_flap_separation,
            physical_main_separation,
            physical_flap_separation,
        )
        else "—"
    )
    cards = [
        ("Container", status.upper(), status_class),
        (
            "Current remesh cycle",
            (
                f"{workflow['current_cycle']} / {workflow['total_cycles']}"
                if workflow["current_cycle"] is not None
                else "—"
            ),
            "running" if status == "running" else "",
        ),
        ("Workflow phase", workflow["phase"], "phase"),
        ("Completed remeshes", str(workflow["completed_cycles"]), ""),
        (
            "Feasible lift convergence",
            convergence_value,
            "running" if convergence_status == "MONITORING" else "near",
        ),
        ("Lift window ΔCL", objective_range_value, ""),
        ("UNO KKT targets", kkt_value, ""),
        ("Separated-area cap opt/physical", shear_guard_value, "near"),
        ("Evaluations", str(len(rows)), ""),
        ("Primary limiter", primary["label"], "near"),
        ("Active bounds", str(active_count), ""),
        ("Latest CL", f"{latest['lift']:.6f}", ""),
        ("Best optimizer CL", f"{best['lift']:.6f}" if best else "—", ""),
        (
            "Remesh-validated CL",
            f"{float(validation['validated_cl']):.6f}" if validation else "PENDING",
            "running" if validation else "",
        ),
        ("Latest AOA", f"{latest['aoa']:.3f}°", ""),
        ("Latest total flap", f"{latest['total_flap']:.3f}°", ""),
        (
            "Separated area (main/flap)",
            (
                f"{latest['main_separation']:.4f} / {latest['flap_separation']:.4f}"
                if np.isfinite(latest["main_separation"])
                and np.isfinite(latest["flap_separation"])
                else "—"
            ),
            "",
        ),
    ]
    card_html = "".join(
        f'<div class="card {css}"><span>{html.escape(label)}</span><strong>{html.escape(value)}</strong></div>'
        for label, value, css in cards
    )

    limiter_rows = []
    for item in limiter_row["limiters"][:10]:
        margin = item["margin"]
        if margin < -1.0e-8:
            state, css = "VIOLATED", "violated"
        elif margin <= 1.0e-4:
            state, css = "ACTIVE", "active"
        elif margin <= 1.0e-2:
            state, css = "NEAR LIMIT", "near"
        else:
            state, css = "MARGIN", "margin"
        active_text = (
            f"{item['active_count']}/{item['components']}"
            if item["components"] > 1
            else str(item["active_count"])
        )
        unit = item["unit"]
        limiter_rows.append(
            f'<tr class="{css}"><td>{html.escape(state)}</td>'
            f"<td>{html.escape(component_label(item))}</td>"
            f"<td>{html.escape(item['kind'])}</td><td>{html.escape(item['side'])}</td>"
            f"<td>{item['value']:.6g} {html.escape(unit)}</td>"
            f"<td>{item['bound']:.6g} {html.escape(unit)}</td>"
            f"<td>{item['distance']:.6g} {html.escape(item['distance_unit'])}</td>"
            f"<td>{100.0 * margin:.4g}%</td><td>{active_text}</td></tr>"
        )

    rigid_rows = []
    rigid_order = {"patchV": 0, "flapRotation": 1, "flapTranslation": 2}
    for item in sorted(
        limiter_row["rigid_bounds"],
        key=lambda entry: (
            rigid_order.get(entry["name"], 99),
            entry["component"],
            entry["side"] != "lower",
        ),
    ):
        margin = item["margin"]
        if margin < -1.0e-8:
            state, css = "VIOLATED", "violated"
        elif margin <= 1.0e-4:
            state, css = "ACTIVE", "active"
        elif margin <= 1.0e-2:
            state, css = "NEAR LIMIT", "near"
        else:
            state, css = "MARGIN", "margin"
        unit = item["unit"]
        rigid_rows.append(
            f'<tr class="{css}"><td>{html.escape(state)}</td>'
            f"<td>{html.escape(component_label(item))}</td>"
            f"<td>{html.escape(item['side'])}</td>"
            f"<td>{item['value']:.6g} {html.escape(unit)}</td>"
            f"<td>{item['bound']:.6g} {html.escape(unit)}</td>"
            f"<td>{item['distance']:.6g} {html.escape(item['distance_unit'])}</td>"
            f"<td>{100.0 * margin:.4g}%</td></tr>"
        )
    limiter_panel = f"""
    <section class="table-wrap limiter-panel"><h2>Active and limiting constraints</h2>
      <p>Latest feasible accepted design: E{limiter_row['evaluation']} · CL {limiter_row['lift']:.6f}.
      ACTIVE means within 0.01% of a bound; NEAR LIMIT means within 1%. For design variables,
      remaining range is the signed distance to that side divided by the complete lower-to-upper interval.
      Constraint proximity is shown because UNO multipliers are not stored in the history.</p>
      <table><thead><tr><th>Status</th><th>Constraint / variable</th><th>Type</th><th>Side</th>
      <th>Value</th><th>Bound</th><th>Distance</th><th>Remaining range / margin</th><th>Active components</th></tr></thead>
      <tbody>{''.join(limiter_rows)}</tbody></table>
    </section>
    <section class="table-wrap limiter-panel"><h2>Rigid design-variable bounds — all sides</h2>
      <p>Every lower and upper side is listed. Translation x/y values are local motion from the current remeshed CAD baseline.</p>
      <table><thead><tr><th>Status</th><th>Variable</th><th>Side</th><th>Value</th>
      <th>Bound</th><th>Distance to bound</th><th>Remaining design range</th></tr></thead>
      <tbody>{''.join(rigid_rows)}</tbody></table>
    </section>
    """

    table_rows = []
    for row in rows[-12:][::-1]:
        state = "accepted" if row["major"] else "trial"
        feasibility = "yes" if row["feasible"] else "no"
        table_rows.append(
            "<tr>"
            f"<td>{row['evaluation']}</td><td>{state}</td><td>{row['lift']:.6f}</td>"
            f"<td>{row['aoa']:.3f}</td><td>{row['total_flap']:.3f}</td>"
            f"<td>{feasibility}</td><td>{row['max_violation']:.3e}</td>"
            f"<td>{row['time_s'] / 60.0:.1f}</td></tr>"
        )
    optimizer = metadata.get("optimizer", "unknown")
    start_text = started or metadata.get("startTime", "unknown")
    try:
        history_label = os.path.relpath(history.resolve(), ROOT)
    except ValueError:
        history_label = str(history)
    history_note = (
        "Archived fallback — the current stage has not produced a live history"
        if archived_fallback
        else "Live stage history"
    )
    validation_note = ""
    if validation:
        validation_note = (
            "<br><strong>Robust selection:</strong> accepted iteration "
            f"{html.escape(str(validation.get('candidate_iteration', 'base')))} passed both "
            "fresh-remesh lift-stability and strict residual convergence."
        )
    workflow_note = (
        f"<br><strong>Live remesh status:</strong> {html.escape(workflow.get('detailed_status', workflow['raw_status']))}"
    )
    if workflow["run_label"]:
        workflow_note += f" · Run: {html.escape(workflow['run_label'])}"
    return f"""
    <header>
      <div><h1>DAFoam two-element maximum-lift optimization</h1>
      <p>Optimizer: {html.escape(str(optimizer))} · Started: {html.escape(str(start_text))} · Auto-refresh enabled</p></div>
    </header>
    <section class="history-note"><strong>{html.escape(history_note)}</strong><br>
      Source: {html.escape(history_label)}{validation_note}{workflow_note}</section>
    <section class="cards">{card_html}</section>
    {limiter_panel}
    <section class="table-wrap"><h2>Latest evaluations</h2>
      <table><thead><tr><th>Eval</th><th>State</th><th>CL</th><th>AOA [°]</th>
      <th>Total flap [°]</th><th>Feasible</th><th>Max violation</th><th>Time [min]</th></tr></thead>
      <tbody>{''.join(table_rows)}</tbody></table>
    </section>
    """


def write_dashboard(
    path,
    figure,
    remesh_figure,
    remesh_cycles,
    u_field_data,
    structured_mesh_steps,
    summary,
    refresh,
):
    plot_html = figure.to_html(
        full_html=False,
        include_plotlyjs=True,
        config={"responsive": True, "displaylogo": False, "scrollZoom": True},
        div_id="optimization-figure",
    )
    if remesh_figure is None:
        remesh_html = '<p class="empty-gallery">No remesh-cycle CAD has been archived yet.</p>'
    else:
        remesh_html = remesh_figure.to_html(
            full_html=False,
            include_plotlyjs=False,
            config={"responsive": True, "displaylogo": False, "scrollZoom": True},
            div_id="remesh-geometry-figure",
        )
    remesh_summary = remesh_cycle_summary_markup(remesh_cycles)
    u_field_gallery = u_field_gallery_markup(u_field_data)
    structured_mesh_gallery = structured_mesh_gallery_markup(structured_mesh_steps)
    document = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta http-equiv="refresh" content="{refresh}">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>DAFoam optimization dashboard</title>
<style>
body{{margin:0;background:#0d1424;color:#e8edf7;font:14px system-ui,sans-serif}}main{{max-width:1500px;margin:auto;padding:24px}}
header{{display:flex;justify-content:space-between;align-items:end}}h1{{margin:0;font-size:28px}}p{{color:#9eabc0}}
.cards{{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px;margin:22px 0}}
.card{{background:#151f34;border:1px solid #263552;border-radius:10px;padding:14px}}.card span{{display:block;color:#9eabc0}}
.card strong{{display:block;font-size:22px;margin-top:5px}}.card.running strong{{color:#52d273}}.card.stopped strong{{color:#ef476f}}.card.near strong{{color:#ffd166;font-size:17px}}.card.phase strong{{color:#ffd166;font-size:16px}}
.history-note{{background:#372b16;border:1px solid #8a6423;border-radius:10px;padding:12px;margin-top:18px;color:#ffd166}}
.table-wrap{{background:#111a2d;border:1px solid #263552;border-radius:10px;padding:16px;overflow:auto}}.limiter-panel{{margin-bottom:18px}}.limiter-panel p{{margin:0 0 12px}}h2{{margin:0 0 12px}}
table{{border-collapse:collapse;width:100%}}th,td{{text-align:right;padding:8px;border-bottom:1px solid #263552}}th:nth-child(2),td:nth-child(2){{text-align:left}}
tr.active td:first-child{{color:#ef476f;font-weight:700}}tr.near td:first-child{{color:#ffd166;font-weight:700}}tr.violated td:first-child{{color:#ff4d6d;font-weight:700}}tr.margin td:first-child{{color:#52d273}}
#optimization-figure{{margin-top:18px;border:1px solid #263552;border-radius:10px;overflow:hidden}}
.geometry-gallery{{margin-top:24px;background:#111a2d;border:1px solid #263552;border-radius:10px;padding:16px;overflow:hidden}}
.geometry-gallery h2{{margin-bottom:4px}}.geometry-gallery p{{margin-top:0}}.empty-gallery{{padding:24px;color:#9eabc0}}
.remesh-summary{{margin-top:24px}}.remesh-summary code{{color:#b8c8e8;white-space:nowrap}}
.remesh-summary tr.cycle-complete td:nth-child(2){{color:#52d273;font-weight:700}}
.remesh-summary tr.cycle-running td:nth-child(2){{color:#ffd166;font-weight:700}}
#remesh-geometry-figure{{margin-top:10px}}
.u-field-gallery{{margin-top:24px;background:#111a2d;border:1px solid #263552;border-radius:10px;padding:16px;overflow:hidden}}
.u-field-gallery h2{{margin-bottom:4px}}.u-field-controls{{display:grid;grid-template-columns:auto minmax(260px,1fr) auto;gap:10px;align-items:center;margin:14px 0}}
.u-field-controls button,.u-field-controls select{{background:#151f34;color:#e8edf7;border:1px solid #405275;border-radius:7px;padding:9px 12px;font:inherit}}
.u-field-controls button{{cursor:pointer}}#u-field-image{{display:block;width:100%;height:auto;max-height:720px;object-fit:contain;background:#0d1424;border:1px solid #263552;border-radius:7px}}
#u-field-caption{{color:#e8edf7;font-weight:600}}.artifact-path{{font-size:12px;overflow-wrap:anywhere}}.artifact-path code{{color:#b8c8e8}}
.structured-mesh-gallery{{margin-top:24px;background:#111a2d;border:1px solid #263552;border-radius:10px;padding:16px}}
.mesh-step-grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(420px,1fr));gap:16px;margin-top:16px}}
.mesh-step{{background:#0d1424;border:1px solid #263552;border-radius:9px;padding:14px;overflow:hidden}}
.mesh-step.valid{{border-color:#276749}}.mesh-step.running{{border-color:#8a6423}}.mesh-step.failed{{border-color:#7f1d35}}
.mesh-step-head{{display:flex;align-items:center;justify-content:space-between;gap:12px;margin-bottom:10px}}.mesh-step-head h3{{margin:0;font-size:16px}}
.mesh-step.valid .mesh-step-head strong{{color:#52d273}}.mesh-step.running .mesh-step-head strong{{color:#ffd166}}.mesh-step.failed .mesh-step-head strong{{color:#ef476f}}
.mesh-step img{{display:block;width:100%;height:auto;max-height:430px;object-fit:contain;background:#0d1424;border:1px solid #263552;border-radius:7px}}
.mesh-snapshot-missing{{display:grid;place-items:center;min-height:150px;padding:18px;text-align:center;color:#9eabc0;background:#151f34;border:1px dashed #405275;border-radius:7px}}
.mesh-metrics{{display:grid;grid-template-columns:repeat(3,1fr);gap:8px;margin:12px 0}}.mesh-metrics div{{background:#151f34;border-radius:6px;padding:8px}}
.mesh-metrics dt{{font-size:11px;color:#9eabc0}}.mesh-metrics dd{{margin:3px 0 0;font-weight:700}}.mesh-diagnostic{{color:#ff9bad;overflow-wrap:anywhere}}
@media(max-width:700px){{.u-field-controls{{grid-template-columns:1fr 1fr}}.u-field-controls select{{grid-column:1/-1;grid-row:1}}}}
</style></head><body><main>{summary}{plot_html}{remesh_summary}
<section class="geometry-gallery"><h2>Initial and selected geometry by remesh cycle</h2>
<p>The left panel preserves the exact physical coordinates. The right panel magnifies initial-to-final coordinate displacement 20× so sub-millimetre changes remain visible; it is a visual aid, not the physical final geometry. Pending cycles show only their initial CAD.</p>
{remesh_html}</section>{structured_mesh_gallery}{u_field_gallery}</main></body></html>"""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(document, encoding="utf-8")
    os.replace(temporary, path)


def main():
    args = parse_args()
    history, archived_fallback = resolve_history(args.history)
    decoded, records = load_history(history)
    if not records:
        raise SystemExit("No function evaluations have been committed yet")
    rows = process_records(
        decoded,
        records,
        history_geometry_metadata(history),
        design_variable_scales(history),
    )
    status, _, started = container_status()
    write_csv(args.csv, rows)
    shape_data = update_shape_cache(len(rows), history)
    figure = build_figure(rows, shape_data)
    remesh_cycles = load_remesh_geometry_cycles()
    remesh_figure = build_remesh_geometry_figure(remesh_cycles)
    u_field_data = load_u_field_plots()
    structured_mesh_steps = load_structured_mesh_steps()
    summary = summary_markup(
        rows,
        decoded.get("metadata", {}),
        status,
        started,
        history,
        archived_fallback,
        load_validated_result(),
        load_workflow_progress(),
    )
    write_dashboard(
        args.output,
        figure,
        remesh_figure,
        remesh_cycles,
        u_field_data,
        structured_mesh_steps,
        summary,
        max(args.refresh, 5),
    )
    print(
        json.dumps(
            {
                "dashboard": str(args.output),
                "evaluations": len(rows),
                "status": status,
                "history": str(history),
                "archived_fallback": archived_fallback,
                "remesh_geometry_cycles": len(remesh_cycles),
                "u_field_plots": len(u_field_data.get("plots", [])),
                "structured_mesh_steps": len(structured_mesh_steps),
            }
        )
    )


if __name__ == "__main__":
    main()
