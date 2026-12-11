#!/usr/bin/env python3
"""Stop a pyOptSparse/UNO run after feasible accepted lift stagnates."""

from __future__ import annotations

import argparse
import json
import math
import os
import pickle
import re
import signal
import sqlite3
import time
from pathlib import Path

import numpy as np


def parse_args():
    parser = argparse.ArgumentParser()
    parser.add_argument("--history", type=Path, default=Path("OptView.hst"))
    parser.add_argument("--pid-dir", type=Path, default=Path("logs/optimizer_pids"))
    parser.add_argument("--state-file", type=Path, default=Path("logs/lift_convergence.json"))
    parser.add_argument("--stop-file", type=Path, default=Path("logs/lift_convergence_stop.json"))
    parser.add_argument("--optimizer-log", type=Path, default=Path("opt_Uno.txt"))
    parser.add_argument("--window", type=int, default=5)
    parser.add_argument("--range-tol", type=float, default=1.0e-4)
    parser.add_argument("--improvement-tol", type=float, default=1.0e-4)
    parser.add_argument("--feasibility-tol", type=float, default=1.0e-4)
    parser.add_argument("--required-windows", type=int, default=2)
    parser.add_argument("--min-major", type=int, default=20)
    parser.add_argument("--remesh-max-major", type=int, default=0)
    parser.add_argument("--remesh-lift-gain", type=float, default=0.0)
    parser.add_argument(
        "--mesh-constraint",
        default="high_lift.aero_post.nonOrtho",
        help="Constraint whose accepted-iterate violations trigger an early rebase.",
    )
    parser.add_argument(
        "--mesh-violation-patience",
        type=int,
        default=0,
        help="Consecutive mesh-infeasible major iterates allowed; zero disables the guard.",
    )
    parser.add_argument(
        "--mesh-violation-relative-limit",
        type=float,
        default=0.02,
        help="Ignore mesh violations below this normalized amount.",
    )
    parser.add_argument(
        "--stagnation-evaluations",
        type=int,
        default=0,
        help=(
            "Stop when the best feasible lift has not improved by more than "
            "--improvement-tol over this many distinct design evaluations "
            "(accepted or rejected); zero disables the rule."
        ),
    )
    parser.add_argument("--reference-lift", type=float)
    parser.add_argument("--expected-pids", type=int, default=1)
    parser.add_argument("--poll-seconds", type=float, default=10.0)
    parser.add_argument(
        "--termination-mode",
        choices=("signal", "terminate"),
        default="signal",
        help=(
            "Use the legacy SIGUSR1 evaluation-error path or terminate the MPI "
            "optimizer cleanly at the completed-history checkpoint."
        ),
    )
    parser.add_argument("--kill-after", type=float, default=30.0)
    parser.add_argument("--analyze-only", action="store_true")
    args = parser.parse_args()
    if (
        args.window < 2
        or args.required_windows < 1
        or args.min_major < 0
        or args.remesh_max_major < 0
        or args.remesh_lift_gain < 0.0
        or args.mesh_violation_patience < 0
        or args.stagnation_evaluations < 0
        or args.mesh_violation_relative_limit < 0.0
        or args.kill_after <= 0.0
    ):
        parser.error("window >= 2, required-windows >= 1, and min-major >= 0 are required")
    if min(args.range_tol, args.improvement_tol, args.feasibility_tol) <= 0.0:
        parser.error("all tolerances must be positive")
    return args


def atomic_json(path: Path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def load_history(path: Path):
    connection = sqlite3.connect(f"file:{path.resolve()}?mode=ro", uri=True, timeout=2.0)
    try:
        connection.execute("PRAGMA query_only=ON")
        rows = connection.execute("SELECT key, value FROM unnamed ORDER BY rowid").fetchall()
    finally:
        connection.close()

    decoded = {}
    records = []
    for key, blob in rows:
        try:
            value = pickle.loads(blob)
        except (ModuleNotFoundError, pickle.UnpicklingError, AttributeError, EOFError):
            continue
        if key in {"conInfo", "objInfo", "metadata"}:
            decoded[key] = value
        elif isinstance(value, dict) and "funcs" in value:
            records.append((str(key), value))
    records.sort(key=lambda item: float(item[1].get("time", 0.0)))
    return decoded, records


def constraint_violation(values, info):
    value = np.ravel(np.asarray(values, dtype=float))
    if not np.all(np.isfinite(value)):
        return math.inf
    lower = np.broadcast_to(np.ravel(np.asarray(info["lower"], dtype=float)), value.shape)
    upper = np.broadcast_to(np.ravel(np.asarray(info["upper"], dtype=float)), value.shape)
    violation = 0.0
    finite_lower = lower > -1.0e20
    finite_upper = upper < 1.0e20
    if np.any(finite_lower):
        reference = np.maximum(np.abs(lower[finite_lower]), 1.0)
        violation = max(
            violation,
            float(np.max(np.maximum(lower[finite_lower] - value[finite_lower], 0.0) / reference)),
        )
    if np.any(finite_upper):
        reference = np.maximum(np.abs(upper[finite_upper]), 1.0)
        violation = max(
            violation,
            float(np.max(np.maximum(value[finite_upper] - upper[finite_upper], 0.0) / reference)),
        )
    return violation


def evaluation_stagnation(records, con_info, objective_name, args):
    """Distinct design evaluations since the best feasible lift last improved.

    Counts every evaluated design, accepted or rejected, because each one costs
    a flow solution: an optimizer that keeps rejecting trial steps is not
    making progress either. A failed or infeasible evaluation never improves
    the best value but does count as an evaluation.
    """
    seen = set()
    best = None
    best_at = None
    since = 0
    evaluations = 0
    for _key, record in records:
        design = record.get("xuser")
        if isinstance(design, dict):
            identity = tuple(
                (name, np.ravel(np.asarray(design[name], dtype=float)).round(14).tobytes())
                for name in sorted(design)
            )
        else:
            identity = ("call", _key)
        if identity in seen:
            continue  # function and derivative records of the same design
        seen.add(identity)
        evaluations += 1
        funcs = record.get("funcs", {})
        lift = None
        if not record.get("fail", False) and objective_name in funcs:
            stored = float(np.ravel(np.asarray(funcs[objective_name], dtype=float))[0])
            lift = -stored if objective_name.endswith(".CL") else stored
            violation = max(
                (constraint_violation(funcs[name], info) for name, info in con_info.items() if name in funcs),
                default=0.0,
            )
            if not math.isfinite(lift) or violation > args.feasibility_tol:
                lift = None
        if lift is not None and (best is None or lift > best + args.improvement_tol):
            best, best_at, since = lift, evaluations, 0
        else:
            since += 1
    limit = getattr(args, "stagnation_evaluations", 0)
    return {
        "evaluations": evaluations,
        "best_feasible_lift": best,
        "best_feasible_evaluation": best_at,
        "evaluations_since_improvement": since,
        "limit": limit,
        "stagnated": bool(limit > 0 and best is not None and since >= limit),
    }


def analyze(decoded, records, args):
    con_info = decoded.get("conInfo", {})
    objective_name = next(
        (name for name in decoded.get("objInfo", {}) if name.endswith(".CL")),
        "high_lift.aero_post.CL",
    )
    stagnation = evaluation_stagnation(records, con_info, objective_name, args)
    # pyOptSparse normally commits both a function and a derivative record for
    # the same accepted UNO iterate. Keep the newest record for each nMajor so
    # those duplicate rows cannot fill a convergence window by themselves.
    major_by_iteration = {}
    for key, record in records:
        if not record.get("isMajor", False) or record.get("fail", False):
            continue
        funcs = record["funcs"]
        if objective_name not in funcs:
            continue
        stored = float(np.ravel(np.asarray(funcs[objective_name], dtype=float))[0])
        lift = -stored if objective_name.endswith(".CL") else stored
        max_violation = 0.0
        mesh_violation = None
        for name, info in con_info.items():
            if name in funcs:
                violation = constraint_violation(funcs[name], info)
                max_violation = max(max_violation, violation)
                if name == args.mesh_constraint:
                    mesh_violation = violation
        major_iteration = int(record.get("nMajor", len(major_by_iteration)))
        item = {
            "key": key,
            "evaluation": int(record.get("iter", len(major_by_iteration))),
            "major_iteration": major_iteration,
            "lift": lift,
            "max_violation": max_violation,
            "mesh_violation": mesh_violation,
            "time_s": float(record.get("time", 0.0)),
        }
        major_by_iteration[major_iteration] = item

    major = [major_by_iteration[index] for index in sorted(major_by_iteration)]
    qualified = [
        item
        for item in major
        if math.isfinite(item["lift"])
        and item["max_violation"] <= args.feasibility_tol
    ]

    objective_range = None
    best_improvement = None
    stable_streak = 0
    for end in range(args.window, len(qualified)):
        window = qualified[end - args.window + 1 : end + 1]
        previous = qualified[: end - args.window + 1]
        objective_range = max(item["lift"] for item in window) - min(
            item["lift"] for item in window
        )
        best_improvement = max(item["lift"] for item in window) - max(
            item["lift"] for item in previous
        )
        stable = (
            window[-1]["major_iteration"] >= args.min_major
            and objective_range <= args.range_tol
            and best_improvement <= args.improvement_tol
        )
        stable_streak = stable_streak + 1 if stable else 0

    latest_major_is_feasible = bool(
        major and qualified and major[-1]["key"] == qualified[-1]["key"]
    )
    converged = bool(
        latest_major_is_feasible and stable_streak >= args.required_windows
    )
    latest = qualified[-1] if qualified else None
    mesh_violation_streak = 0
    for item in major:
        violation = item.get("mesh_violation")
        if violation is not None and violation > args.mesh_violation_relative_limit:
            mesh_violation_streak += 1
        else:
            mesh_violation_streak = 0
    mesh_checkpoint_due = bool(
        args.mesh_violation_patience > 0
        and mesh_violation_streak >= args.mesh_violation_patience
    )
    remesh_reasons = []
    if latest_major_is_feasible and latest is not None:
        if (
            args.remesh_max_major > 0
            and len(qualified) >= args.remesh_max_major
        ):
            remesh_reasons.append("major_iteration_limit")
        if (
            args.remesh_lift_gain > 0.0
            and args.reference_lift is not None
            and latest["lift"] - args.reference_lift >= args.remesh_lift_gain
        ):
            remesh_reasons.append("lift_gain_limit")
    if mesh_checkpoint_due:
        remesh_reasons.append("mesh_quality_violation")
    remesh_due = bool(remesh_reasons)
    stagnated = stagnation["stagnated"]
    should_stop = converged or remesh_due or stagnated
    return {
        "status": "converged"
        if converged
        else ("remesh_due" if remesh_due else ("stagnated" if stagnated else "monitoring")),
        "evaluation_stagnation": stagnation,
        "history": str(args.history),
        "major_iterations": len(major),
        "feasible_accepted_points": len(qualified),
        "latest_major_is_feasible": latest_major_is_feasible,
        "latest_major": major[-1] if major else None,
        "latest_feasible": latest,
        "mesh_violation_streak": mesh_violation_streak,
        "objective_range": objective_range,
        "best_improvement": best_improvement,
        "stable_window_streak": stable_streak,
        "thresholds": {
            "window": args.window,
            "range_tol": args.range_tol,
            "improvement_tol": args.improvement_tol,
            "feasibility_tol": args.feasibility_tol,
            "required_windows": args.required_windows,
            "min_major": args.min_major,
            "remesh_max_major": args.remesh_max_major,
            "remesh_lift_gain": args.remesh_lift_gain,
            "reference_lift": args.reference_lift,
            "mesh_constraint": args.mesh_constraint,
            "mesh_violation_patience": args.mesh_violation_patience,
            "mesh_violation_relative_limit": args.mesh_violation_relative_limit,
        },
        "stop_reason": "lift_converged"
        if converged
        else (
            ",".join(remesh_reasons)
            or ("no_feasible_lift_improvement" if stagnated else None)
        ),
        "remesh_due": remesh_due,
        "should_stop": should_stop,
        "checked_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
    }


def optimizer_pids(pid_dir: Path, expected: int):
    pids = []
    for path in sorted(pid_dir.glob("rank_*.pid")):
        try:
            pid = int(path.read_text(encoding="utf-8").strip())
            command = Path(f"/proc/{pid}/cmdline").read_bytes().replace(b"\0", b" ")
        except (OSError, ValueError):
            continue
        if b"runScript.py" in command and b"run_driver" in command:
            pids.append(pid)
    return pids if len(pids) == expected else []


def add_optimizer_termination(state, path: Path):
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return
    matches = re.findall(r"Solution status:\s*([^\n]+)", text)
    if not matches:
        return
    solution_status = matches[-1].strip()
    state["optimizer_termination"] = solution_status
    if state.get("remesh_due", False) and state.get("stop_reason"):
        # SIGUSR1 deliberately turns the in-progress UNO evaluation into an
        # evaluation error so control returns to the remeshing workflow. UNO
        # may label the resulting small-radius exit "Suboptimal point" even
        # though this was a planned checkpoint rather than an optimizer crash.
        state["optimizer_termination_raw"] = solution_status
        state["optimizer_termination"] = "Remesh checkpoint"
        state["planned_checkpoint"] = True
    if state.get("status") == "monitoring" and solution_status == "Feasible KKT point":
        state["status"] = "kkt_converged"


def main():
    args = parse_args()
    last_state = None
    while True:
        try:
            decoded, records = load_history(args.history)
            state = analyze(decoded, records, args)
            add_optimizer_termination(state, args.optimizer_log)
        except (OSError, sqlite3.Error, ValueError, KeyError) as error:
            state = {
                "status": "waiting",
                "history": str(args.history),
                "reason": str(error),
                "should_stop": False,
                "checked_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            }
        atomic_json(args.state_file, state)
        last_state = state

        if args.analyze_only:
            print(json.dumps(state, indent=2))
            return
        if state.get("should_stop", False):
            pids = optimizer_pids(args.pid_dir, args.expected_pids)
            if pids:
                stop_report = dict(state)
                stop_report["status"] = (
                    "checkpoint_termination_requested"
                    if args.termination_mode == "terminate"
                    else "stop_requested"
                )
                stop_report["termination_mode"] = args.termination_mode
                stop_report["signaled_pids"] = pids
                atomic_json(args.stop_file, stop_report)
                atomic_json(args.state_file, stop_report)
                if args.termination_mode == "terminate":
                    # The checkpoint is based entirely on committed HST rows.
                    # Ending MPI here avoids forcing dozens of deliberately
                    # failed evaluations through UNO and PETSc cleanup.
                    from watch_optimizer_progress import terminate_optimizer

                    parents, force_killed = terminate_optimizer(pids, args.kill_after)
                    stop_report.update(
                        {
                            "status": "checkpoint_terminated",
                            "mpirun_pids": parents,
                            "force_killed_pids": force_killed,
                            "terminated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                        }
                    )
                    atomic_json(args.stop_file, stop_report)
                    atomic_json(args.state_file, stop_report)
                    print(
                        f"Optimization checkpoint reached ({state.get('stop_reason')}); "
                        f"terminated the MPI optimizer after preserving completed history.",
                        flush=True,
                    )
                else:
                    for pid in pids:
                        os.kill(pid, signal.SIGUSR1)
                    print(
                        f"Optimization checkpoint reached ({state.get('stop_reason')}); "
                        f"sent SIGUSR1 to {len(pids)} optimizer ranks.",
                        flush=True,
                    )
                return
        time.sleep(max(args.poll_seconds, 1.0))


if __name__ == "__main__":
    main()
