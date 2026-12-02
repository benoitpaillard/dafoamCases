#!/usr/bin/env python3
"""Report CL-only computation convergence with non-vetoing quality diagnostics.

Two methods exist and every report names the one that produced it:

``iteration_window_v2`` (default, schema 2)
    Cadence-independent. The decision uses actual iteration positions
    (cumulative over all native invocations of one solve) and a declared
    minimum covered window in solver iterations. Evidence is either the
    solver's own rolling statistics (evaluated every iteration, printed on the
    last row) or an estimate sampled from the printed CL history. A window the
    printed samples cannot resolve is ``inconclusive``; a solve shorter than
    the window is ``inconclusive`` too. The decision uses the relative
    standard deviation and slope per iteration; the relative range is
    reported but cannot decide (it depends on which peaks the sampling hit).
    Never a veto: residual, continuity, adjoint and CD stay reported, not
    required.

``legacy_printed_tail`` (schema 1)
    The October 5 definition: the last ``window`` printed samples regardless of
    how many iterations separate them. Kept so historical reports remain
    reproducible and comparable; it is cadence-dependent by construction.
"""

from __future__ import annotations

import argparse
import json
import math
import re
from pathlib import Path

from analyze_validation import relative_force_stability
from primal_log import number, solve_groups
from primal_stopping import guard_from_log, native_cl_stop, policy_from_log

CL_LINE = re.compile(r"\bCL:\s*(\S+)\s+final:\s*(\S+)")
RESIDUAL_LINE = re.compile(r"Minimal residual\s+(\S+)\s+satisfied")
CONTINUITY_LINE = re.compile(r"Time step continuity errors\s*:\s*sum local\s*=\s*(\S+)")
FIELD_RESIDUAL_LINE = re.compile(r"^(U0|U1|he|p|nuTilda)\s+initRes:\s*(\S+)", re.MULTILINE)

METHOD_V2 = "iteration_window_v2"
METHOD_LEGACY = "legacy_printed_tail"
METHODS = (METHOD_V2, METHOD_LEGACY)
DIAGNOSTIC_VERSION = "2.0.0"
# Frozen v2 definition. Provisional engineering choices, not physical constants
# (docs/FINDINGS_AND_DECISIONS.md section 18: transitional CL oscillates with
# periods of hundreds of iterations, so a window shorter than ~500 can sit at
# a turning point). std/slope limits are the production native-stop limits
# (post/primal_stopping.py defaults); the 5e-4 range reference is the legacy
# limit, used only to report an extreme-statistic margin.
# Change only with a new DIAGNOSTIC_VERSION and a stated reason.
V2_DEFAULTS = {
    "min_window_iterations": 500,
    "min_samples": 8,
    "relative_std_limit": 1e-4,
    "relative_slope_limit_per_iteration": 1e-7,
    "relative_range_limit": 5e-4,
    "sensitivity_factors": (0.5, 2.0),
    "marginal_fraction": 0.5,
}
LABELS = ("converged", "not_converged", "inconclusive")


def diagnostic_number(value):
    return number(value)


def summarize(report):
    label = report.get("label") or ("converged" if report["converged"] else "not_converged")
    text = {"converged": "CL-only converged", "not_converged": "CL not converged",
            "inconclusive": "CL-only inconclusive (window not resolved by the available history)"}[label]
    diagnostics = "; ".join(
        f"{name}: {report['checks'][name]['status']} (not required for CL convergence)"
        for name in ("residual", "continuity", "adjoint")
    )
    report["summary"] = text + "; " + diagnostics
    return report


def record_adjoint_check(report, status):
    if status not in ("passed", "failed", "not_run", "not_checked", "not_verified"):
        raise ValueError("Unknown adjoint diagnostic status")
    report["checks"]["adjoint"]["status"] = status
    return summarize(report)


def attach_adjoint_status(validation_report, *, required, exit_status):
    status = "passed" if required and exit_status == 0 else ("failed" if required else "not_run")
    validation_report["adjoint_required"] = required
    validation_report["adjoint_succeeded"] = exit_status == 0 if required else None
    validation_report["adjoint_status"] = status
    validation_report["adjoint_restart_verified"] = bool(
        validation_report.get("restartable") and required and exit_status == 0)
    if "cl_only_convergence" in validation_report:
        record_adjoint_check(validation_report["cl_only_convergence"], status)
    return validation_report


# -- iteration-window method ----------------------------------------------------------------------

def window_statistics(positions, values):
    """Position-aware statistics of one window; None if they are not finite.

    Trapezoid weights make unevenly spaced samples count by the iterations they
    represent: mean, standard deviation and the weighted least-squares slope
    per iteration, all relative to abs(mean). Equal to the plain estimates for
    uniform spacing apart from half weights at the ends.
    """
    n = len(positions)
    if n < 2:
        return None
    weights = [((positions[i + 1] if i < n - 1 else positions[i]) - (positions[i - 1] if i else positions[i])) / 2.0
               for i in range(n)]
    total = math.fsum(weights)
    if not total > 0:
        return None
    try:
        mean = math.fsum(w * v for w, v in zip(weights, values)) / total
        scale = abs(mean)
        centre = math.fsum(w * x for w, x in zip(weights, positions)) / total
        variance = math.fsum(w * (v - mean) ** 2 for w, v in zip(weights, values)) / total
        sxx = math.fsum(w * (x - centre) ** 2 for w, x in zip(weights, positions))
        slope = math.fsum(w * (x - centre) * (v - mean) for w, x, v in zip(weights, positions, values)) / sxx
        spread = (max(values) - min(values)) / scale
        stats = {"mean_CL": mean, "relative_std": math.sqrt(variance) / scale,
                 "relative_slope_per_iteration": abs(slope) / scale, "relative_range": spread}
    except (ZeroDivisionError, OverflowError, ValueError):
        return None
    return stats if scale > 0 and all(math.isfinite(v) for v in stats.values()) else None


def sampled_window(samples, window, *, min_samples, std_limit, slope_limit, range_limit):
    """Evaluate the trailing ``window`` iterations from printed (position, CL) samples.

    ``resolved`` means the printed samples cover the window start, number at
    least ``min_samples`` and no gap exceeds window/(min_samples-1). The
    decision uses the relative standard deviation and slope per iteration
    (integral statistics that agree across print intervals that resolve the
    window). The relative range is an extreme statistic: it shrinks when
    sampling skips peaks, so it is reported against ``range_limit`` but never
    decides.
    """
    points = sorted(p for p in samples if math.isfinite(p[0]))
    evidence = {"window_iterations": window, "available": bool(points)}
    if not points:
        evidence.update(resolved=False, label="inconclusive", reasons=["no_positioned_samples"])
        return evidence
    last = points[-1][0]
    start = last - window
    inside = [p for p in points if p[0] >= start]
    max_gap = window / (min_samples - 1)
    positions, values = [p[0] for p in inside], [p[1] for p in inside]
    gaps = [b - a for a, b in zip(positions, positions[1:])]
    evidence.update(
        samples_in_window=len(inside), max_sample_gap=max(gaps) if gaps else None,
        max_gap_allowed=max_gap, first_history_iteration=points[0][0], last_iteration=last,
        covered_iterations=last - positions[0])
    if not all(math.isfinite(v) for v in values):
        evidence.update(resolved=True, label="not_converged", reasons=["nonfinite_CL_in_window"], stable=False)
        return evidence
    reasons = []
    if positions[0] - start > max_gap * (1 + 1e-9):
        reasons.append("history_shorter_than_window" if points[0][0] > start + max_gap
                       else "window_start_not_sampled")
    if len(inside) < min_samples:
        reasons.append("too_few_samples")
    if gaps and max(gaps) > max_gap * (1 + 1e-9):
        reasons.append("sample_spacing_exceeds_resolution")
    stats = window_statistics(positions, values)
    if stats is None and not reasons:
        reasons.append("statistics_not_finite")
    try:
        mean = math.fsum(values) / len(values)
        spread = (max(values) - min(values)) / abs(mean)
        observed = spread if math.isfinite(spread) else None
    except (OverflowError, ZeroDivisionError):
        observed = None
    evidence["observed_relative_range"] = observed
    evidence["observed_range_exceeds_limit"] = None if observed is None else observed > range_limit
    if reasons:
        evidence.update(resolved=False, reasons=reasons, stable=None, label="inconclusive")
        return evidence
    margins = {"relative_std": stats["relative_std"] / std_limit,
               "relative_slope_per_iteration": stats["relative_slope_per_iteration"] / slope_limit}
    stable = all(v <= 1.0 for v in margins.values())
    evidence.update(stats, resolved=True, stable=stable, margins=margins, reasons=[],
                    range_margin_not_decisive=stats["relative_range"] / range_limit,
                    label="converged" if stable else "not_converged")
    return evidence


def native_window(last_sample, last_invocation_iteration, policy, *, window_min, std_limit, slope_limit):
    """Evaluate the solver's own rolling statistics printed on the last row.

    The native window is max(2, round(fraction*t)) trailing iterations of the
    *last invocation* (each invocation restarts its clock), evaluated by the
    solver every iteration, so it does not depend on the print cadence.
    """
    std, slope = (last_sample[2], last_sample[3]) if last_sample else (float("nan"),) * 2
    fraction = (policy or {}).get("window_fraction")
    evidence = {"available": math.isfinite(std) and math.isfinite(slope)}
    if not evidence["available"]:
        evidence.update(resolved=False, label="inconclusive", reasons=["native_statistics_not_printed"])
        return evidence
    if not isinstance(fraction, (int, float)) or not 0 < fraction <= 1:
        evidence.update(resolved=False, label="inconclusive", reasons=["native_window_fraction_not_recorded"])
        return evidence
    window = max(2, int(math.floor(fraction * last_invocation_iteration + 0.5)))
    margins = {"relative_std": std / std_limit, "relative_slope_per_iteration": abs(slope) / slope_limit}
    evidence.update(window_iterations=window, window_fraction=fraction, relative_std=std,
                    relative_slope_per_iteration=abs(slope), margins=margins,
                    last_invocation_iteration=last_invocation_iteration)
    if window < window_min:
        evidence.update(resolved=False, label="inconclusive", stable=None,
                        reasons=["native_window_shorter_than_declared_minimum"])
        return evidence
    stable = all(v <= 1.0 for v in margins.values())
    evidence.update(resolved=True, stable=stable, reasons=[], label="converged" if stable else "not_converged")
    return evidence


def drag_diagnostic(samples, window):
    """Last CD and its statistics over the declared window; reported, never a criterion."""
    points = sorted((s[0], s[5]) for s in samples if math.isfinite(s[0]) and math.isfinite(s[5]))
    if not points:
        return {"status": "not_checked", "required": False}
    last = points[-1][0]
    inside = [p for p in points if p[0] >= last - window]
    stats = window_statistics([p[0] for p in inside], [p[1] for p in inside])
    return {"status": "reported", "required": False, "last": points[-1][1], "samples_in_window": len(inside),
            "window_iterations": window, "relative_std": stats and stats["relative_std"],
            "relative_slope_per_iteration": stats and stats["relative_slope_per_iteration"],
            "limit": None, "note": "CD is not a convergence criterion and cannot veto or rescue the CL label"}


def combine_labels(labels):
    """Resolved evidence decides; instability anywhere wins; nothing resolved is inconclusive."""
    labels = [label for label in labels if label != "inconclusive"]
    if not labels:
        return "inconclusive"
    return "not_converged" if "not_converged" in labels else "converged"


def window_diagnostic(group, policy, *, min_window_iterations, min_samples, relative_std_limit,
                      relative_slope_limit_per_iteration, relative_range_limit, sensitivity_factors,
                      marginal_fraction):
    samples = group["samples"]
    pairs = [(s[0], s[1]) for s in samples]
    kwargs = dict(min_samples=min_samples, std_limit=relative_std_limit,
                  slope_limit=relative_slope_limit_per_iteration, range_limit=relative_range_limit)
    sampled = sampled_window(pairs, min_window_iterations, **kwargs)
    last_local = group["invocations"][-1]["last_iteration"] if group["invocations"] else 0
    native = native_window(samples[-1] if samples else None, last_local, policy,
                           window_min=min_window_iterations, std_limit=relative_std_limit,
                           slope_limit=relative_slope_limit_per_iteration)
    label = combine_labels([sampled["label"], native["label"]])
    if label == "converged" and not group["complete"]:
        label, incomplete = "inconclusive", True
    else:
        incomplete = False
    sensitivity = {}
    for factor in sensitivity_factors:
        other = sampled_window(pairs, min_window_iterations * factor, **kwargs)
        sensitivity[f"{factor:g}x"] = {"window_iterations": other["window_iterations"],
                                       "resolved": other["resolved"], "label": other["label"]}
    margin_values = [v for part in (sampled, native) if part.get("resolved")
                     for v in part.get("margins", {}).values()]
    decisive = [s["label"] for s in sensitivity.values() if s["label"] != "inconclusive"]
    marginal = bool(margin_values and max(margin_values) > marginal_fraction) or \
        bool(label != "inconclusive" and any(d != label for d in decisive))
    reasons = ["incomplete_invocation_chain"] if incomplete else []
    if label == "inconclusive":
        reasons += [f"sampled:{r}" for r in sampled.get("reasons", [])]
        reasons += [f"native:{r}" for r in native.get("reasons", [])]
    return {
        "label": label, "reasons": reasons, "marginal": marginal,
        "window_iterations": min_window_iterations,
        "invocations": len(group["invocations"]), "offset_source": group["offset_source"],
        "solve_index": group["solve_index"], "chain_complete": group["complete"],
        "printed_samples": len(samples),
        "iteration_range": [pairs[0][0], pairs[-1][0]] if pairs else None,
        "sampled": sampled, "native": native, "window_sensitivity": sensitivity,
        "CD": drag_diagnostic(samples, min_window_iterations),
    }


# -- report ---------------------------------------------------------------------------------------

def analyze_cl_convergence(log_text, *, method=METHOD_V2, window=8, range_limit=5e-4,
                           slope_limit=1e-4, required_scenarios=1,
                           residual_limit=1e-7, continuity_limit=1e-6,
                           stopping_policy=None, min_window_iterations=None, min_samples=None,
                           relative_std_limit=None, relative_slope_limit_per_iteration=None):
    """CL-only convergence report for the last ``required_scenarios`` solves of a log.

    ``window``/``slope_limit`` belong to the legacy printed-tail method;
    ``range_limit`` is shared. The v2 knobs default to ``V2_DEFAULTS``.
    """
    if method not in METHODS:
        raise ValueError(f"Unknown CL diagnostic method {method!r}")
    if window < 3 or required_scenarios < 1:
        raise ValueError("Need >=3 samples and >=1 scenario")
    if any(not math.isfinite(x) or x <= 0 for x in
           (range_limit, slope_limit, residual_limit, continuity_limit)):
        raise ValueError("Convergence tolerances must be finite and positive")
    def given(value, name):
        return V2_DEFAULTS[name] if value is None else value

    v2 = {"min_window_iterations": given(min_window_iterations, "min_window_iterations"),
          "min_samples": given(min_samples, "min_samples"),
          "relative_std_limit": given(relative_std_limit, "relative_std_limit"),
          "relative_slope_limit_per_iteration":
              given(relative_slope_limit_per_iteration, "relative_slope_limit_per_iteration"),
          "relative_range_limit": range_limit,
          "sensitivity_factors": V2_DEFAULTS["sensitivity_factors"],
          "marginal_fraction": V2_DEFAULTS["marginal_fraction"]}
    if v2["min_samples"] < 3 or any(not math.isfinite(v2[k]) or v2[k] <= 0 for k in (
            "min_window_iterations", "relative_std_limit", "relative_slope_limit_per_iteration")):
        raise ValueError("v2 window, sample count and limits must be positive (>=3 samples)")
    groups = solve_groups(log_text)
    stopping_policy = stopping_policy or policy_from_log(log_text)
    selected = groups[-required_scenarios:]
    scenarios = []
    for group in selected:
        segment = group["text"]
        values, iterations = [], []
        iteration = None
        for line in segment.splitlines():
            if line.startswith("Time = "):
                try:
                    iteration = float(line.split("=", 1)[1])
                    if not math.isfinite(iteration):
                        iteration = None
                except ValueError:
                    iteration = None
            for match in CL_LINE.finditer(line):
                try:
                    value = float(match.group(1))
                except ValueError:
                    value = float("nan")
                values.append(value)
                iterations.append(iteration)
        tail = values[-window:]
        finite = bool(tail) and all(math.isfinite(value) for value in tail)
        metrics = relative_force_stability(values, window) if finite and math.isfinite(sum(tail)) else None
        if metrics and not all(math.isfinite(value) for value in metrics.values()):
            metrics = None
        stable = bool(metrics and metrics["relative_range"] <= range_limit
                      and metrics["relative_slope_per_sample"] <= slope_limit)
        native = native_cl_stop(segment, stopping_policy) if values and math.isfinite(values[-1]) else None
        guard = guard_from_log(segment)
        runtime_criterion = guard.get("criterion") if guard else None
        residuals = [diagnostic_number(v) for v in RESIDUAL_LINE.findall(segment)]
        fields = {name: abs(diagnostic_number(value)) for name, value in FIELD_RESIDUAL_LINE.findall(segment)}
        residual_pass = bool(residuals and all(math.isfinite(v) and 0 <= v <= residual_limit for v in residuals)
                             and "Primal solution failed!" not in segment)
        residual_status = "passed" if residual_pass else (
            "not_converged" if residuals or fields or "Primal solution failed!" in segment else "not_checked")
        continuity = [abs(diagnostic_number(v)) for v in CONTINUITY_LINE.findall(segment)]
        continuity_value = continuity[-1] if continuity else None
        continuity_status = ("not_checked" if continuity_value is None else
                             "passed" if math.isfinite(continuity_value) and continuity_value <= continuity_limit else "failed")
        # Terminating criterion: the runtime guard's parse of the solver's final
        # statistics when present; otherwise (historical logs) the log markers.
        text_criterion = "residual" if residual_pass else ("cl" if native is not None else None)
        angle = (guard or {}).get("angle_change") or {}
        co = (guard or {}).get("co_requirements")
        violations = []
        if runtime_criterion in ("residual", "cl") and text_criterion != runtime_criterion:
            violations.append("runtime_criterion_disagrees_with_log")
        if runtime_criterion == "cl" and angle.get("rule_applied") == "residual_required":
            violations.append("cl_stop_on_angle_change_solve")
        if runtime_criterion == "cl" and co and not co.get("satisfied", True):
            violations.append("co_requirement_failed")
        if violations:
            native = None
        terminating = (runtime_criterion if runtime_criterion in ("residual", "cl", "iteration_cap")
                       else text_criterion)
        entry = {
            "terminating_criterion": terminating,
            "runtime_stop": guard, "co_requirements": co, "angle_change": angle or None,
            "criterion_violations": violations,
            "samples_available": len(values), "finite_tail": finite,
            "tail_iterations": iterations[-window:],
            "printed_CL_tail_stable": stable, "native_CL_stopping": native,
            "runtime_stop_accepted": guard.get("accepted") if guard else None,
            "metrics": metrics, "residual_status": residual_status,
            "minimal_residual": residuals[-1] if residuals and math.isfinite(residuals[-1]) else None,
            "continuity_status": continuity_status,
            "continuity_error": continuity_value if continuity_value is not None and math.isfinite(continuity_value) else None,
            "primal_failure_marker": "Primal solution failed!" in segment,
        }
        legacy_stable = stable or native is not None
        if method == METHOD_LEGACY:
            entry["CL_stable"] = legacy_stable
            entry["label"] = "converged" if legacy_stable else "not_converged"
        else:
            entry["legacy_CL_stable"] = legacy_stable
            entry["cl_window"] = window_diagnostic(group, stopping_policy, **v2)
            entry["label"] = entry["cl_window"]["label"]
            entry["CL_stable"] = entry["label"] == "converged"
        scenarios.append(entry)

    def aggregate(key, failure):
        statuses = [s[key] for s in scenarios]
        if failure in statuses:
            return failure
        return "passed" if len(scenarios) == required_scenarios and all(s == "passed" for s in statuses) else "not_checked"

    complete = len(scenarios) == required_scenarios
    labels = [s["label"] for s in scenarios]
    if "not_converged" in labels:
        label = "not_converged"
    elif complete and all(v == "converged" for v in labels):
        label = "converged"
    else:
        label = "inconclusive" if method == METHOD_V2 else "not_converged"
    converged = label == "converged"
    legacy_converged = complete and all(
        (s["legacy_CL_stable"] if method == METHOD_V2 else s["CL_stable"]) for s in scenarios)
    report = {
        "schema_version": 2 if method == METHOD_V2 else 1,
        "diagnostic_method": method,
        "converged": converged, "label": label,
        "convergence_basis": "cl_only" if converged else None,
        "terminating_criteria": [s["terminating_criterion"] for s in scenarios],
        "criterion": "cl_only", "required_scenarios": required_scenarios,
        "native_stopping_policy": stopping_policy,
        "checks": {
            "CL": {"required": True, "status": "passed" if converged else label},
            "residual": {"required": False, "status": aggregate("residual_status", "not_converged"), "limit": residual_limit},
            "continuity": {"required": False, "status": aggregate("continuity_status", "failed"), "limit": continuity_limit},
            "adjoint": {"required": False, "status": "not_checked"},
        },
        "scenarios": scenarios,
        "scope": "CL convergence only; flow/adjoint validation is reported separately",
    }
    if method == METHOD_V2:
        drag = [s["cl_window"]["CD"] for s in scenarios]
        report["checks"]["CD"] = {
            "required": False, "limit": None,
            "status": "reported" if drag and all(d["status"] == "reported" for d in drag) else "not_checked"}
        report.update({
            "diagnostic_version": DIAGNOSTIC_VERSION,
            "declared_window": {
                "min_covered_iterations": v2["min_window_iterations"],
                "min_samples": v2["min_samples"],
                "max_sample_spacing_iterations": v2["min_window_iterations"] / (v2["min_samples"] - 1),
                "units": "solver iterations (pseudo-time steps), cumulative over all native invocations of one solve",
            },
            "frozen_thresholds": {
                "relative_std_max": v2["relative_std_limit"],
                "relative_slope_per_iteration_max": v2["relative_slope_limit_per_iteration"],
                "relative_range_reference_not_decisive": v2["relative_range_limit"],
                "normalization": "abs(mean(CL))", "units": "dimensionless",
                "status": "provisional engineering choice; production native-stop limits (std, slope); "
                          "the legacy range limit is a reported reference only",
            },
            "evidence_kinds": {"native_rolling": "solver std/slope over the trailing fraction of the last "
                                                 "invocation, evaluated every iteration",
                               "sampled_estimate": "trapezoid-weighted statistics of the printed CL samples inside "
                                                   "the declared window"},
            "legacy_comparison": {"method": METHOD_LEGACY, "converged": legacy_converged, "window": window,
                                  "slope_units": "per printed sample"},
        })
    else:
        report.update({
            "legacy": True, "window": window, "relative_range_limit": range_limit,
            "relative_slope_limit": slope_limit, "slope_units": "per printed sample",
            "normalization": "max(1, abs(mean(CL)))",
        })
    return summarize(report)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--log", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--required-scenarios", type=int, default=1)
    parser.add_argument("--method", choices=METHODS, default=METHOD_V2)
    parser.add_argument("--window", type=int, default=8, help="legacy printed-tail sample count")
    parser.add_argument("--range-limit", type=float, default=5e-4)
    parser.add_argument("--slope-limit", type=float, default=1e-4, help="legacy, per printed sample")
    parser.add_argument("--min-window-iterations", type=float, default=V2_DEFAULTS["min_window_iterations"])
    parser.add_argument("--min-samples", type=int, default=V2_DEFAULTS["min_samples"])
    parser.add_argument("--relative-std-limit", type=float, default=V2_DEFAULTS["relative_std_limit"])
    parser.add_argument("--relative-slope-limit-per-iteration", type=float,
                        default=V2_DEFAULTS["relative_slope_limit_per_iteration"])
    adjoint = parser.add_mutually_exclusive_group()
    adjoint.add_argument("--adjoint-log", type=Path)
    adjoint.add_argument("--adjoint-not-run", action="store_true")
    args = parser.parse_args()
    try:
        report = analyze_cl_convergence(
            args.log.read_text(errors="replace"), method=args.method, window=args.window,
            range_limit=args.range_limit, slope_limit=args.slope_limit,
            required_scenarios=args.required_scenarios, min_window_iterations=args.min_window_iterations,
            min_samples=args.min_samples, relative_std_limit=args.relative_std_limit,
            relative_slope_limit_per_iteration=args.relative_slope_limit_per_iteration)
    except ValueError as error:
        parser.error(str(error))
    if args.adjoint_log:
        text = args.adjoint_log.read_text(errors="replace")
        reasons = [int(v) for v in re.findall(r"PetscConvergedReason:\s*(-?\d+)", text)]
        completion = text.rfind("Residual tolerance satisfied, solution finished!")
        # A completed solve can follow a recovered preparation error (e.g.
        # decomposePar sees an already decomposed case). Later failures veto
        # the diagnostic success; none of these statuses veto CL convergence.
        failure = any(v <= 0 for v in reasons) or any(text.rfind(marker) > completion for marker in
            ("Primal solution failed!", "FOAM FATAL", "Traceback (most recent call last)"))
        status = "failed" if failure else (
            "passed" if reasons and completion >= 0 else "not_verified")
        record_adjoint_check(report, status)
    elif args.adjoint_not_run:
        record_adjoint_check(report, "not_run")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
    print(report["summary"])


if __name__ == "__main__":
    main()
