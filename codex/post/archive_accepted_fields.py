#!/usr/bin/env python3
"""Archive the exact OpenFOAM field state for each accepted optimizer iterate.

DAFoam renames the primal solution used for every total-derivative evaluation
to 0.0001, 0.0002, ... in the processor directories.  The first solution is
the baseline derivative evaluation; pyOptSparse major iteration ``nMajor=0``
therefore corresponds to DAFoam solution 2.  This script runs before remesh
validation removes the processor directories.
"""

from __future__ import annotations

import argparse
import json
import os
import pickle
import re
import shutil
import sqlite3
import subprocess
import tempfile
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]


def fingerprint(values):
    array = np.round(np.concatenate([np.ravel(value) for value in values]), 12)
    return tuple(
        np.nan_to_num(
            array,
            nan=9.87654321e99,
            posinf=8.7654321e99,
            neginf=-8.7654321e99,
        )
    )


def load_records(path):
    """Load history rows without importing Plotly inside the solver image."""
    connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=3.0)
    try:
        connection.execute("PRAGMA query_only=ON")
        rows = connection.execute(
            "SELECT key, value FROM unnamed ORDER BY rowid"
        ).fetchall()
    finally:
        connection.close()

    unique = {}
    for key, blob in rows:
        if not str(key).isdigit():
            continue
        try:
            record = pickle.loads(blob)
        except (ModuleNotFoundError, pickle.UnpicklingError, AttributeError, EOFError):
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
        if signature not in unique or record.get("time", 0.0) < unique[signature].get(
            "time", 0.0
        ):
            unique[signature] = record
    return sorted(unique.values(), key=lambda item: item.get("time", 0.0))


def lift_coefficient(record):
    name = next((key for key in record["funcs"] if key.endswith(".CL")), None)
    if name is None:
        return None
    # This case minimizes -CL, so the history contains the scaled objective.
    return -float(np.ravel(record["funcs"][name])[0])


def accepted_solutions(records):
    """Return accepted records and their DAFoam fractional solution indices."""
    accepted = []
    for evaluation, record in enumerate(records):
        if not bool(record.get("isMajor", False)) or bool(record.get("fail", False)):
            continue
        n_major = record.get("nMajor")
        if n_major is None:
            continue
        # solution 1 is the derivative evaluation at the cycle baseline.
        solution_index = int(n_major) + 2
        accepted.append((evaluation, solution_index, record))
    return accepted


def processor_directories(case_dir):
    return sorted(
        (
            path
            for path in case_dir.iterdir()
            if path.is_dir() and re.fullmatch(r"processor\d+", path.name)
        ),
        key=lambda path: int(path.name.removeprefix("processor")),
    )


def reconstruct_solution(case_dir, solution_time, temporary_case):
    (temporary_case / "constant").symlink_to(case_dir / "constant", target_is_directory=True)
    (temporary_case / "system").symlink_to(case_dir / "system", target_is_directory=True)
    for processor_dir in processor_directories(case_dir):
        (temporary_case / processor_dir.name).symlink_to(
            processor_dir, target_is_directory=True
        )
    result = subprocess.run(
        ["reconstructPar", "-case", str(temporary_case), "-time", solution_time],
        check=False,
        capture_output=True,
        text=True,
    )
    reconstructed = temporary_case / solution_time
    if result.returncode != 0 or not reconstructed.is_dir():
        detail = (result.stderr or result.stdout).strip()[-2000:]
        raise RuntimeError(
            f"reconstructPar failed for accepted solution {solution_time}: {detail}"
        )
    return reconstructed


def archive_solution(
    case_dir, output_dir, evaluation, solution_index, record, field_scenario
):
    solution_time = f"{solution_index / 1.0e4:g}"
    source = case_dir / "processor0" / solution_time
    if not source.is_dir():
        raise FileNotFoundError(
            f"DAFoam accepted solution is missing: {source}; archive must run before processor cleanup"
        )

    optimizer_iteration = int(record.get("iter", evaluation))
    destination = output_dir / (
        f"major_{optimizer_iteration:04d}_evaluation_{evaluation:05d}"
    )
    metadata_path = destination / "metadata.json"
    if metadata_path.is_file() and (destination / "case_state" / "0").is_dir():
        return destination, False

    output_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="reconstruct_accepted_", dir=output_dir) as temp:
        temporary_case = Path(temp)
        reconstructed = reconstruct_solution(case_dir, solution_time, temporary_case)
        staging = Path(
            tempfile.mkdtemp(prefix=f".{destination.name}.", dir=output_dir)
        )
        try:
            state = staging / "case_state"
            state.mkdir(parents=True)
            shutil.copytree(case_dir / "constant" / "polyMesh", state / "polyMesh")
            shutil.copytree(reconstructed, state / "0")
            metadata = {
                "schema_version": 1,
                "kind": "optimizer_accepted",
                "evaluation": evaluation,
                "optimizer_iteration": optimizer_iteration,
                "n_major": int(record["nMajor"]),
                "dafoam_solution_index": solution_index,
                "dafoam_solution_time": solution_time,
                "cl": lift_coefficient(record),
                "field_scenario": field_scenario,
                "case_state": "case_state",
            }
            (staging / "metadata.json").write_text(
                json.dumps(metadata, indent=2) + "\n", encoding="utf-8"
            )
            os.replace(staging, destination)
        except Exception:
            shutil.rmtree(staging, ignore_errors=True)
            raise
    return destination, True


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--case-dir", type=Path, default=ROOT)
    parser.add_argument("--history", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument(
        "--field-scenario",
        choices=("high_lift", "stall_probe", "unknown"),
        default="unknown",
        help="scenario represented by the shared solver's archived tail state",
    )
    args = parser.parse_args()

    case_dir = args.case_dir.resolve()
    history = args.history.resolve()
    output_dir = args.output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    records = load_records(history)
    accepted = accepted_solutions(records)
    archived = 0
    unavailable = []
    for evaluation, solution_index, record in accepted:
        try:
            destination, created = archive_solution(
                case_dir,
                output_dir,
                evaluation,
                solution_index,
                record,
                args.field_scenario,
            )
            archived += int(created)
            print(f"Accepted U field E{evaluation} -> {destination}", flush=True)
        except (FileNotFoundError, RuntimeError) as error:
            unavailable.append(str(error))
            print(f"WARNING: {error}", flush=True)

    summary = {
        "accepted": len(accepted),
        "archived": archived,
        "unavailable": unavailable,
    }
    (output_dir / "archive_summary.json").write_text(
        json.dumps(summary, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(summary), flush=True)
    if unavailable:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
