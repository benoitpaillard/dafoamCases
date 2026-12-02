#!/usr/bin/env python3
"""Incrementally export the deformed FFD for every recorded design evaluation."""

from __future__ import annotations

import argparse
import json
import os
import signal
import sqlite3
import time
from pathlib import Path

import numpy as np

from design_scaling import design_variable_scales, optimizer_to_physical
from export_shapes import (
    ROOT,
    build_geometry,
    history_geometry_base,
    load_function_records,
)


STOP_REQUESTED = False


def request_stop(_signum, _frame):
    global STOP_REQUESTED
    STOP_REQUESTED = True


def physical_design(record, dv_scales):
    design = {}
    for name in ("flapRotation", "flapTranslation", "mainShape", "flapShape"):
        design[name] = optimizer_to_physical(record, name, dv_scales)
    return design


def lift_coefficient(record):
    name = next((item for item in record["funcs"] if item.endswith(".CL")), None)
    if name is None:
        return None
    # This case records the scaled minimization objective, -CL.
    return -float(np.ravel(record["funcs"][name])[0])


def atomic_geometry_write(geometry, path, writer):
    temporary = path.with_name(f".{path.name}.tmp")
    writer(str(temporary))
    os.replace(temporary, path)


def load_manifest(path, history, base):
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        manifest = {}
    if manifest.get("history") != str(history.resolve()):
        manifest = {
            "schema_version": 1,
            "history": str(history.resolve()),
            "geometry_base": str(base.resolve()),
            "snapshots": [],
        }
    return manifest


def write_manifest(path, manifest):
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def export_available(history, output_dir, geometry, manifest, dv_scales):
    records = load_function_records(history)
    existing = {int(item["evaluation"]): item for item in manifest["snapshots"]}
    exported = 0
    metadata_changed = False
    for evaluation, record in enumerate(records):
        metadata = {
            "optimizer_iteration": int(record.get("iter", evaluation)),
            "major": bool(record.get("isMajor", False)),
            "failed": bool(record.get("fail", False)),
            "cl": lift_coefficient(record),
        }
        if evaluation in existing:
            snapshot = existing[evaluation]
            for key, value in metadata.items():
                if snapshot.get(key) != value:
                    snapshot[key] = value
                    metadata_changed = True
            continue
        design = physical_design(record, dv_scales)
        geometry.setDesignVars(design)
        # Force pyGeo to apply global and local variables before writing the
        # control lattice. One point-set update is sufficient for both blocks.
        geometry.update("mainProfile")

        stem = f"evaluation_{evaluation:05d}"
        plot3d_path = output_dir / f"{stem}.xyz"
        tecplot_path = output_dir / f"{stem}.dat"
        atomic_geometry_write(geometry, plot3d_path, geometry.writePlot3d)
        atomic_geometry_write(geometry, tecplot_path, geometry.writeTecplot)

        manifest["snapshots"].append(
            {
                "evaluation": evaluation,
                **metadata,
                "plot3d": plot3d_path.name,
                "tecplot": tecplot_path.name,
            }
        )
        write_manifest(output_dir / "manifest.json", manifest)
        exported += 1
        print(f"Exported FFD evaluation {evaluation}: {plot3d_path}", flush=True)
    if metadata_changed:
        manifest["snapshots"].sort(key=lambda item: int(item["evaluation"]))
        write_manifest(output_dir / "manifest.json", manifest)
    return exported, len(records)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--history", type=Path, default=ROOT / "OptView.hst")
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--watch", action="store_true")
    parser.add_argument("--poll-seconds", type=float, default=10.0)
    parser.add_argument(
        "--exit-on-history-replaced",
        action="store_true",
        help="stop when a remeshing cycle replaces the live history database",
    )
    args = parser.parse_args()

    signal.signal(signal.SIGTERM, request_stop)
    signal.signal(signal.SIGINT, request_stop)
    history = args.history.resolve()
    output_dir = args.output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    initial_identity = None
    geometry = None
    manifest = None
    dv_scales = None
    while not STOP_REQUESTED:
        if not history.is_file():
            if not args.watch:
                raise SystemExit(f"History not found: {history}")
            time.sleep(args.poll_seconds)
            continue
        identity = (history.stat().st_dev, history.stat().st_ino)
        if initial_identity is None:
            initial_identity = identity
            base = history_geometry_base(history)
            geometry = build_geometry(base)
            dv_scales = design_variable_scales(history)
            manifest = load_manifest(output_dir / "manifest.json", history, base)
        elif args.exit_on_history_replaced and identity != initial_identity:
            print("Live history was replaced by a new remeshing cycle; watcher exiting.", flush=True)
            break

        try:
            exported, count = export_available(
                history, output_dir, geometry, manifest, dv_scales
            )
        except (OSError, sqlite3.Error, EOFError):
            # pyOptSparse may briefly hold or extend the SQLite file while a
            # record is being committed. The next polling pass retries it.
            if not args.watch:
                raise
            exported, count = 0, -1
        if not args.watch:
            print(json.dumps({"exported": exported, "evaluations": count}))
            break
        time.sleep(args.poll_seconds)


if __name__ == "__main__":
    main()
