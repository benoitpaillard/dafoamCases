#!/usr/bin/env python3
"""Turn DAFoam cold/strict validation logs into a machine-readable verdict."""

from __future__ import annotations

import argparse
import json
import math
import re
from pathlib import Path


FORCE_LINE = re.compile(
    r"CL:\s*([-+0-9.eE]+)\s+final:\s*([-+0-9.eE]+)"
    r"(?:\s+std:\s*([-+0-9.eE]+)\s+slope:\s*([-+0-9.eE]+))?"
)
RESIDUAL_LINE = re.compile(r"Minimal residual\s+([-+0-9.eE]+)\s+satisfied")
CONTINUITY_LINE = re.compile(
    r"Time step continuity errors\s*:\s*sum local\s*=\s*([-+0-9.eE]+)"
)
FIELD_RESIDUAL_LINE = re.compile(
    r"^(U0|U1|he|p|nuTilda)\s+initRes:\s*([-+0-9.eE]+)", re.MULTILINE
)


def control_end_iteration(path=Path("system/controlDict")):
    """Iteration cap (endTime) of the case being analyzed; 4000 when unreadable.

    A refinement-study control may raise it with PRIMAL_ITERATION_CAP, so the
    legacy "reached endTime" markers must not assume 4000.
    """
    try:
        from primal_stopping import control_end_time
        return int(control_end_time(path))
    except (ImportError, OSError, ValueError):
        return 4000


def reached_end_time(text, end_time=None):
    end = control_end_iteration() if end_time is None else int(end_time)
    return bool(re.search(rf"\nTime = {end}\s*\n", text))


def relative_force_stability(values, window):
    """Return scale-free range and least-squares slope for a force tail."""
    tail = list(values[-window:])
    if len(tail) < window:
        return None
    scale = max(1.0, abs(sum(tail) / len(tail)))
    center = 0.5 * (len(tail) - 1)
    denominator = sum((index - center) ** 2 for index in range(len(tail)))
    slope = sum(
        (index - center) * value for index, value in enumerate(tail)
    ) / denominator
    return {
        "samples": len(tail),
        "last_cl": tail[-1],
        "relative_range": (max(tail) - min(tail)) / scale,
        "relative_slope_per_sample": abs(slope) / scale,
    }


def strict_force_stability(
    log_text,
    window,
    relative_range_limit,
    relative_slope_limit,
    continuity_limit,
    field_residual_limit,
    end_time=None,
):
    """Assess both shared-solver scenarios when the hard residual gate plateaus."""
    scenarios = []
    # One guarded solve can span several native invocations: group them as the CL-only report does.
    from primal_log import LOOP_START, solve_groups
    segments = [group["text"] for group in solve_groups(log_text)] if LOOP_START.search(log_text) else []
    for segment in segments:
        forces = [float(match.group(1)) for match in FORCE_LINE.finditer(segment)]
        metrics = relative_force_stability(forces, window)
        if metrics is None:
            continue
        continuity = [abs(float(value)) for value in CONTINUITY_LINE.findall(segment)]
        residuals = {}
        for name, value in FIELD_RESIDUAL_LINE.findall(segment):
            residuals[name] = abs(float(value))
        metrics.update(
            {
                "reached_end_time": reached_end_time(segment, end_time),
                "continuity_error": continuity[-1] if continuity else None,
                "field_initial_residuals": residuals,
            }
        )
        metrics["satisfied"] = bool(
            metrics["reached_end_time"]
            and metrics["relative_range"] <= relative_range_limit
            and metrics["relative_slope_per_sample"] <= relative_slope_limit
            and continuity
            and continuity[-1] <= continuity_limit
            and all(name in residuals for name in ("U0", "U1", "he", "p", "nuTilda"))
            and max(residuals.values()) <= field_residual_limit
        )
        scenarios.append(metrics)
    # The validation model has the high-lift and one-degree-lower stall-probe
    # scenarios. Requiring both prevents a quiet primary force from hiding an
    # unstable probe branch.
    selected = scenarios[-2:]
    return {
        "satisfied": bool(
            len(selected) == 2
            and all(item["satisfied"] for item in selected)
            and "Primal solution failed!" not in log_text
        ),
        "required_scenarios": 2,
        "window": window,
        "relative_range_limit": relative_range_limit,
        "relative_slope_limit": relative_slope_limit,
        "continuity_limit": continuity_limit,
        "field_residual_limit": field_residual_limit,
        "scenarios": selected,
    }


def load_json(path: Path | None):
    if path is None or not path.is_file():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def force_state(log_text: str):
    matches = list(FORCE_LINE.finditer(log_text))
    last = matches[-1] if matches else None
    values = [float(match.group(1)) for match in matches]
    return {
        "samples_printed": len(values),
        "last_cl": values[-1] if values else None,
        "last_window_std": float(last.group(3)) if last and last.group(3) else None,
        "last_window_slope": float(last.group(4)) if last and last.group(4) else None,
        "criteria_satisfied": "Functions max std" in log_text,
        "reached_end_time": reached_end_time(log_text),
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--cold-log", type=Path, required=True)
    parser.add_argument("--cold-result", type=Path, required=True)
    parser.add_argument("--strict-log", type=Path)
    parser.add_argument("--strict-result", type=Path)
    parser.add_argument("--iteration", default="base")
    parser.add_argument("--optimizer-cl", type=float)
    parser.add_argument("--allow-force-stable-strict", action="store_true")
    parser.add_argument("--strict-stability-window", type=int, default=8)
    parser.add_argument("--strict-relative-range-limit", type=float, default=5.0e-4)
    parser.add_argument("--strict-relative-slope-limit", type=float, default=1.0e-4)
    parser.add_argument("--strict-continuity-limit", type=float, default=1.0e-6)
    parser.add_argument("--strict-field-residual-limit", type=float, default=1.0e-5)
    parser.add_argument("--cl-diagnostic-method", choices=("iteration_window_v2", "legacy_printed_tail"),
                        default="iteration_window_v2",
                        help="CL-only report method (post/analyze_cl_convergence.py); legacy reproduces "
                             "the printed-tail definition of historical reports")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.strict_stability_window < 3:
        parser.error("strict stability window must contain at least three samples")

    cold_text = args.cold_log.read_text(encoding="utf-8", errors="replace")
    cold = force_state(cold_text)
    cold.update(load_json(args.cold_result))
    from analyze_cl_convergence import analyze_cl_convergence
    from primal_stopping import scenario_convergence_basis

    def cl_report(text, result, default_probe):
        return analyze_cl_convergence(
            text, method=args.cl_diagnostic_method, window=args.strict_stability_window,
            range_limit=args.strict_relative_range_limit,
            slope_limit=args.strict_relative_slope_limit,
            required_scenarios=2 if result.get("stall_probe_enabled", default_probe) else 1,
            continuity_limit=args.strict_continuity_limit,
            stopping_policy=result.get("primal_stopping"),
        )

    strict = None
    force_stability = None
    cl_convergence = cl_report(cold_text, cold, False)
    if args.strict_log is not None:
        strict_text = args.strict_log.read_text(encoding="utf-8", errors="replace")
        residuals = [float(value) for value in RESIDUAL_LINE.findall(strict_text)]
        force_stability = strict_force_stability(
            strict_text,
            args.strict_stability_window,
            args.strict_relative_range_limit,
            args.strict_relative_slope_limit,
            args.strict_continuity_limit,
            args.strict_field_residual_limit,
        )
        residual_satisfied = bool(residuals) and "Primal solution failed!" not in strict_text
        fallback_satisfied = bool(
            args.allow_force_stable_strict and force_stability["satisfied"]
        )
        strict = load_json(args.strict_result)
        cl_convergence = cl_report(strict_text, strict, True)
        native_policy = cl_convergence["native_stopping_policy"]
        native_satisfied = False
        native_basis = None
        if native_policy and native_policy.get("cl_enabled"):
            scenarios = cl_convergence["scenarios"]
            complete = len(scenarios) == cl_convergence["required_scenarios"]
            ok = [s["runtime_stop_accepted"] is True and not s["criterion_violations"]
                  for s in scenarios]
            residual_satisfied = complete and all(
                s["residual_status"] == "passed" and good
                for s, good in zip(scenarios, ok))
            native_satisfied = complete and all(
                good and (s["native_CL_stopping"] is not None or s["residual_status"] == "passed")
                for s, good in zip(scenarios, ok))
            # The basis follows the criterion that actually ended each solve
            # (parsed from the solver's final statistics by the runtime guard).
            bases = [{"residual": "residual", "cl": "cl_only"}.get(s["terminating_criterion"])
                     if good else None for s, good in zip(scenarios, ok)]
            strict["scenario_convergence_bases"] = bases
            strict["scenario_terminating_criteria"] = [s["terminating_criterion"] for s in scenarios]
            strict["scenario_co_requirements"] = [s["co_requirements"] for s in scenarios]
            strict["scenario_angle_change"] = [s["angle_change"] for s in scenarios]
            strict["scenario_criterion_violations"] = [s["criterion_violations"] for s in scenarios]
            native_basis = scenario_convergence_basis(bases)
            # A force-enabled native success at endTime is rejected by the
            # runtime guard. The old post-hoc fallback cannot override it.
            fallback_satisfied = False
        strict.update(
            {
                "criteria_satisfied": residual_satisfied or native_satisfied or fallback_satisfied,
                "minimal_residual": residuals[-1] if residuals else None,
                "convergence_basis": (
                    "residual"
                    if residual_satisfied
                    else (native_basis if native_satisfied else
                          "force_stability" if fallback_satisfied else None)
                ),
                "force_stability": force_stability,
            }
        )

    cold_force_stable = bool(cold["criteria_satisfied"])
    strict_converged = bool(strict is not None and strict["criteria_satisfied"])
    cold_cl = cold.get("CL")
    strict_cl = strict.get("CL") if strict is not None else None
    cl_delta = (
        abs(float(strict_cl) - float(cold_cl))
        if cold_cl is not None and strict_cl is not None
        else None
    )
    # Retain branch consistency as a diagnostic. The converged mapped state
    # is authoritative; full restart qualification is checked by the workflow.
    # A bounded cold
    # continuation is deliberately allowed to fluctuate near maximum lift.
    cl_consistent = bool(cl_delta is not None and cl_delta <= 2.0e-2)
    separation_checks = {}
    for element in ("main", "flap"):
        key = f"{element}_separation"
        limit_key = f"{element}_separation_limit"
        cold_value = cold.get(key)
        strict_value = strict.get(key) if strict is not None else None
        limit = (
            strict.get(limit_key)
            if strict is not None and strict.get(limit_key) is not None
            else cold.get(limit_key)
        )
        available = strict_value is not None and limit is not None
        satisfied = bool(
            available
            and math.isfinite(float(strict_value))
            and float(strict_value) <= float(limit) * (1.0 + 1.0e-6)
        )
        separation_checks[element] = {
            "cold": cold_value,
            "strict": strict_value,
            "limit": limit,
            "available": available,
            "satisfied": satisfied,
        }
    # Older unconstrained histories remain analyzable. For constrained runs,
    # the strict fresh-mesh state is the physical decision point.
    separation_available = any(item["available"] for item in separation_checks.values())
    separation_satisfied = (not separation_available) or all(
        item["satisfied"] for item in separation_checks.values()
    )
    strict_stall_margin = strict.get("lift_slope_margin") if strict is not None else None
    strict_stall_limit = strict.get("lift_slope_margin_limit") if strict is not None else None
    stall_slope_available = strict_stall_margin is not None and strict_stall_limit is not None
    stall_slope_satisfied = bool(
        (not stall_slope_available)
        or (
            math.isfinite(float(strict_stall_margin))
            and float(strict_stall_margin) >= float(strict_stall_limit) - 1.0e-8
        )
    )
    # Mesh-quality KS values of the strict state against their limits. Skewness is monitored rather than
    # optimized (not differentiable at the deformed mesh), so this is its only gate; older results without
    # the fields remain analyzable.
    mesh_quality_checks = {}
    for name in ("mesh_skewness", "mesh_nonortho"):
        value = strict.get(name) if strict is not None else None
        limit = strict.get(f"{name}_limit") if strict is not None else None
        available = value is not None and limit is not None
        mesh_quality_checks[name] = {
            "value": value,
            "limit": limit,
            "available": available,
            "satisfied": bool((not available) or (math.isfinite(float(value)) and float(value) <= float(limit))),
        }
    mesh_quality_satisfied = all(item["satisfied"] for item in mesh_quality_checks.values())
    validated = strict_converged and separation_satisfied and stall_slope_satisfied and mesh_quality_satisfied
    validated_cl = strict_cl if validated else None
    if validated_cl is not None and not math.isfinite(float(validated_cl)):
        validated = False
        validated_cl = None

    report = {
        "candidate_iteration": args.iteration,
        "optimizer_cl": args.optimizer_cl,
        "cold_start": cold,
        "strict_residual": strict,
        "cold_force_stable": cold_force_stable,
        "strict_converged": strict_converged,
        "cold_strict_cl_delta": cl_delta,
        "cold_strict_cl_consistent": cl_consistent,
        "separation_checks": separation_checks,
        "separation_satisfied": separation_satisfied,
        "stall_slope_check": {
            "value": strict_stall_margin,
            "limit": strict_stall_limit,
            "available": stall_slope_available,
            "satisfied": stall_slope_satisfied,
        },
        "stall_slope_satisfied": stall_slope_satisfied,
        "mesh_quality_checks": mesh_quality_checks,
        "mesh_quality_satisfied": mesh_quality_satisfied,
        "validated": validated,
        "validated_cl": validated_cl,
    }
    report["cl_only_convergence"] = cl_convergence
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
