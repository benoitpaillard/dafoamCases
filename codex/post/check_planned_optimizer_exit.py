#!/usr/bin/env python3
"""Classify a nonzero optimizer exit as a recoverable workflow checkpoint."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path


def parse_args():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--lift-stop", type=Path, default=Path("logs/lift_convergence_stop.json")
    )
    parser.add_argument(
        "--watchdog-stop",
        type=Path,
        default=Path("logs/optimizer_watchdog_stop.json"),
    )
    parser.add_argument(
        "--output", type=Path, default=Path("logs/planned_optimizer_exit.json")
    )
    return parser.parse_args()


def atomic_json(path: Path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def load_report(path: Path):
    try:
        report = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        return None, str(error)
    if not isinstance(report, dict):
        return None, "report is not a JSON object"
    return report, None


def classify(lift_report, watchdog_report):
    # A lift checkpoint is safe to recover only when the most recently
    # accepted major iterate is feasible. This prevents a stale stop file or
    # an infeasible trial from legitimizing a real solver crash.
    if lift_report is not None and (
        lift_report.get("status")
        in {"stop_requested", "checkpoint_termination_requested", "checkpoint_terminated"}
        and lift_report.get("should_stop") is True
        and lift_report.get("latest_major_is_feasible") is True
        and isinstance(lift_report.get("latest_feasible"), dict)
        and bool(lift_report.get("stop_reason"))
    ):
        return {
            "planned": True,
            "source": "lift_convergence",
            "reason": lift_report["stop_reason"],
            "latest_feasible": lift_report["latest_feasible"],
            "checkpoint_status": lift_report["status"],
        }

    if watchdog_report is not None and (
        watchdog_report.get("status") == "optimizer_terminated"
        and bool(watchdog_report.get("reason"))
    ):
        return {
            "planned": True,
            "source": "optimizer_watchdog",
            "reason": watchdog_report["reason"],
            "evaluation": watchdog_report.get("evaluation"),
            "checkpoint_status": watchdog_report["status"],
        }

    return {
        "planned": False,
        "source": None,
        "reason": "no verified workflow checkpoint report",
    }


def main():
    args = parse_args()
    lift_report, lift_error = load_report(args.lift_stop)
    watchdog_report, watchdog_error = load_report(args.watchdog_stop)
    result = classify(lift_report, watchdog_report)
    result["inputs"] = {
        "lift_stop": str(args.lift_stop),
        "lift_stop_error": lift_error,
        "watchdog_stop": str(args.watchdog_stop),
        "watchdog_stop_error": watchdog_error,
    }
    atomic_json(args.output, result)
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result["planned"] else 1)


if __name__ == "__main__":
    main()
