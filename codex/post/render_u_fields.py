#!/usr/bin/env python3
"""Render accepted OpenFOAM velocity fields for the HTML dashboard."""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import re
import tempfile
from pathlib import Path

import numpy as np
import pyvista as pv


ROOT = Path(__file__).resolve().parents[1]
LOG_ROOT = ROOT / "logs"


def load_json(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def active_run_dir(requested=None):
    if requested is not None:
        return requested.resolve()
    pointer = LOG_ROOT / "staged_run_dir"
    try:
        run = Path(pointer.read_text(encoding="utf-8").strip())
    except OSError:
        raise SystemExit("No active staged run is recorded")
    return run if run.is_absolute() else ROOT / run


def cycle_number(path):
    match = re.match(r"(\d+)_joint$", path.name)
    return int(match.group(1)) if match else None


def selected_candidate(cycle_dir):
    report = load_json(cycle_dir / "remesh_validation" / "validation.json") or {}
    selected = report.get("selected_candidate_dir")
    if not selected:
        return None
    path = Path(str(selected))
    return path.resolve() if path.is_absolute() else (ROOT / path).resolve()


def discover_states(run_dir):
    states = []
    for cycle_dir in sorted(run_dir.glob("[0-9][0-9]_joint")):
        cycle = cycle_number(cycle_dir)
        if cycle is None:
            continue
        for archive in sorted((cycle_dir / "accepted_field_states").glob("*/metadata.json")):
            metadata = load_json(archive)
            state = archive.parent / "case_state"
            if not metadata or not (state / "0").is_dir() or not (state / "polyMesh").is_dir():
                continue
            iteration = metadata.get("optimizer_iteration")
            evaluation = metadata.get("evaluation")
            scenario = metadata.get("field_scenario", "unknown")
            states.append(
                {
                    "key": f"cycle-{cycle:02d}-optimizer-e{evaluation}",
                    "kind": "optimizer_accepted",
                    "cycle": cycle,
                    "iteration": iteration,
                    "evaluation": evaluation,
                    "cl": metadata.get("cl"),
                    "selected": False,
                    "scenario": scenario,
                    "state": state,
                    "label": (
                        f"Cycle {cycle} · optimizer accepted iteration {iteration}"
                        f" · E{evaluation} · {scenario.replace('_', ' ')} field"
                    ),
                }
            )

        selected = selected_candidate(cycle_dir)
        candidates = cycle_dir / "remesh_validation" / "candidates"
        for report_path in sorted(candidates.glob("*/validation.json")):
            report = load_json(report_path)
            state = report_path.parent / "case_state"
            if (
                not report
                or not bool(report.get("restartable", False))
                or not (state / "0").is_dir()
                or not (state / "polyMesh").is_dir()
            ):
                continue
            candidate = str(report.get("candidate_iteration", report_path.parent.name))
            is_selected = selected is not None and report_path.parent.resolve() == selected
            scenario = (
                (report.get("field_state") or {}).get("authoritative_scenario")
                or "high_lift"
            )
            states.append(
                {
                    "key": f"cycle-{cycle:02d}-validated-{report_path.parent.name}",
                    "kind": "fresh_mesh_validated",
                    "cycle": cycle,
                    "iteration": candidate,
                    "evaluation": None,
                    "cl": report.get("validated_cl"),
                    "selected": is_selected,
                    "scenario": scenario,
                    "state": state,
                    "label": (
                        f"Cycle {cycle} · fresh-mesh accepted {candidate}"
                        f" · {scenario.replace('_', ' ')} field"
                        + (" · selected for next remesh" if is_selected else "")
                    ),
                }
            )
    return states


def source_mtime(state):
    paths = [
        state / "0" / "U",
        state / "0" / "U.gz",
        state / "polyMesh" / "points",
        state / "polyMesh" / "points.gz",
        state / "0" / "polyMesh" / "points",
        state / "0" / "polyMesh" / "points.gz",
    ]
    return max((path.stat().st_mtime_ns for path in paths if path.is_file()), default=0)


def field_dataset(state):
    with tempfile.TemporaryDirectory(prefix="dafoam_u_field_") as temp:
        case = Path(temp)
        (case / "constant").mkdir()
        (case / "constant" / "polyMesh").symlink_to(
            state / "polyMesh", target_is_directory=True
        )
        (case / "system").symlink_to(ROOT / "system", target_is_directory=True)
        (case / "0").symlink_to(state / "0", target_is_directory=True)
        marker = case / "case.foam"
        marker.touch()
        reader = pv.OpenFOAMReader(marker)
        reader.enable_all_cell_arrays()
        reader.enable_all_point_arrays()
        mesh = reader.read()
        # Copy while the temporary OpenFOAM case still exists.
        return mesh.copy(deep=True)


def render_state(state, output, speed_max):
    mesh = field_dataset(state)
    internal = mesh["internalMesh"]
    plane = internal.slice(normal=(0.0, 0.0, 1.0), origin=(0.0, 0.0, 0.05))
    plane = plane.clip_box(
        bounds=(-0.25, 1.35, -0.45, 0.45, -1.0, 1.0), invert=False
    )
    values = plane.point_data if "U" in plane.point_data else plane.cell_data
    if "U" not in values:
        raise RuntimeError(f"U is absent from {state}")
    values["U_magnitude"] = np.linalg.norm(np.asarray(values["U"]), axis=1)

    pv.OFF_SCREEN = True
    plotter = pv.Plotter(off_screen=True, window_size=(1100, 620))
    plotter.set_background("#0d1424")
    plotter.add_mesh(
        plane,
        scalars="U_magnitude",
        cmap="turbo",
        clim=(0.0, speed_max),
        show_edges=False,
        scalar_bar_args={
            "title": "|U| [m/s]",
            "color": "white",
            "vertical": False,
            "position_x": 0.27,
            "position_y": 0.04,
            "width": 0.46,
            "height": 0.08,
            "title_font_size": 17,
            "label_font_size": 13,
        },
    )
    boundary = mesh.get("boundary")
    if boundary is not None:
        for patch in ("main", "flap"):
            if patch in boundary.keys():
                section = boundary[patch].slice(
                    normal=(0.0, 0.0, 1.0), origin=(0.0, 0.0, 0.05)
                )
                plotter.add_mesh(section, color="#101827", line_width=3)
    plotter.view_xy()
    plotter.camera.parallel_projection = True
    plotter.camera_position = [(0.55, 0.0, 3.0), (0.55, 0.0, 0.0), (0.0, 1.0, 0.0)]
    plotter.camera.parallel_scale = 0.49
    plotter.show_axes()
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(f".{output.name}.tmp.png")
    plotter.screenshot(temporary)
    plotter.close()
    os.replace(temporary, output)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-dir", type=Path)
    parser.add_argument("--speed-max", type=float, default=150.0)
    parser.add_argument("--limit", type=int, help="render at most this many new plots")
    args = parser.parse_args()

    run_dir = active_run_dir(args.run_dir)
    output_dir = LOG_ROOT / "u_fields" / run_dir.name
    output_dir.mkdir(parents=True, exist_ok=True)
    lock_path = LOG_ROOT / "u_fields" / ".render.lock"
    with lock_path.open("w", encoding="utf-8") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("Another U-field renderer is already active")
            return

        entries = []
        rendered = 0
        failures = []
        for item in discover_states(run_dir):
            slug = re.sub(r"[^a-zA-Z0-9_.-]+", "_", item["key"])
            image_path = output_dir / f"{slug}.png"
            current = image_path.is_file() and image_path.stat().st_mtime_ns >= source_mtime(
                item["state"]
            )
            if not current and (args.limit is None or rendered < args.limit):
                try:
                    render_state(item["state"], image_path, args.speed_max)
                    rendered += 1
                    print(f"Rendered {item['label']}", flush=True)
                except Exception as error:
                    failures.append(f"{item['label']}: {error}")
                    print(f"WARNING: {failures[-1]}", flush=True)
            if image_path.is_file():
                entry = {key: value for key, value in item.items() if key != "state"}
                entry["image"] = os.path.relpath(image_path, LOG_ROOT)
                entry["state"] = os.path.relpath(item["state"], ROOT)
                entries.append(entry)

        manifest = {
            "schema_version": 1,
            "run": os.path.relpath(run_dir, ROOT),
            "speed_range_m_per_s": [0.0, args.speed_max],
            "plots": entries,
            "failures": failures,
        }
        manifest_path = output_dir / "manifest.json"
        temporary = manifest_path.with_suffix(".json.tmp")
        temporary.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        os.replace(temporary, manifest_path)
        print(json.dumps({"plots": len(entries), "rendered": rendered, "failures": len(failures)}))


if __name__ == "__main__":
    main()
