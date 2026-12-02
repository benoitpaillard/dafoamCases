#!/usr/bin/env python3
"""Offline calibration of native CL stopping rules on residual-converged histories.

Replays the installed DAFoam std/slope criterion (DASolver::loop, calcFuncStd,
calcFuncSlope at commit 9a201f3c; copies in logs/cl_stopping_source/) and
candidate variants on per-iteration CL trajectories that were run to the 1e-7
residual criterion with PRIMAL_STOP_POLICY=residual.  Stopping only truncates a
trajectory, so the stop iteration and CL of a rule are exact for any solve
whose initial state is unchanged.  A solve whose predecessor would itself have
stopped earlier starts from a different state; those rows are marked
``replay_exact=false``.

This is a calibration on one geometry, one snappy mesh and one seed.  It does
not establish universal tolerances and does not change the production policy.
No CFD is run.
"""

from __future__ import annotations

import argparse
import csv
import itertools
import json
import math
import re
import sys
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from extract_primal_history import parse_history  # noqa: E402
from primal_stopping import stopping_settings  # noqa: E402

CANDIDATE = ("stages/current_joint_run_20260901T091641Z/02_joint/remesh_validation/"
             "candidates/shape_baseline")
ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CONTROL = ROOT / "logs/analysis/residual_history_control_20261007/evidence" / CANDIDATE
DEFAULT_PILOT = ROOT / "logs/analysis/snappy_clstop_pilot_20261007/evidence" / CANDIDATE
DEFAULT_OCT5 = ROOT / "logs/analysis/snappy_control_20261005/evidence" / CANDIDATE
DEFAULT_OUTPUT = ROOT / "logs/analysis/primal_stopping_calibration_20261007"

PROBE_LIMIT = 1e-3       # task requirement: stall-probe |CL error|
RECAPTURE_LIMIT = 1e-4   # task requirement: primary-recapture |CL error|
HIGH_LIFT_LIMIT = 1e-4   # added here: validated/adjoint-linearization lift
SAFETY_FACTOR = 2.0      # one geometry: prefer rules passing at half the limit
FLOORS = {"continuity": 1e-6, "p_initRes": 1e-5, "U_initRes": 1e-5}
END_TIME = 4000.0


@dataclass(frozen=True)
class SolveSpec:
    """One native solvePrimal call and what its initial state is."""
    key: str
    log: str
    scenario: str
    angle_change: bool
    role: str
    predecessor: str | None
    description: str


# Sequencing follows robust_validation_workflow.sh: the strict block solves
# high_lift then stall_probe on one shared solver; run_primary starts from the
# probe's final fields; the adjoint restores case_state (recapture result).
SOLVES = (
    SolveSpec("strict_high_lift", "strict_block_1", "high_lift", False, "high_lift", None,
              "strict block 1 high-lift, seeded from the converged Oct 5 state (14.82 deg, same angle)"),
    SolveSpec("strict_stall_probe", "strict_block_1", "stall_probe", True, "probe", "strict_high_lift",
              "strict block 1 stall probe, from the high-lift state (14.82 -> 13.82 deg)"),
    SolveSpec("primary_recapture", "primary", "high_lift", True, "recapture", "strict_stall_probe",
              "primary-only recapture, from the probe state (13.82 -> 14.82 deg)"),
    SolveSpec("adjoint_high_lift", "adjoint", "high_lift", False, "high_lift", "primary_recapture",
              "adjoint primal high-lift, from restored case_state (14.82 deg, same angle)"),
    SolveSpec("adjoint_stall_probe", "adjoint", "stall_probe", True, "probe", "adjoint_high_lift",
              "adjoint primal stall probe, from the high-lift state (14.82 -> 13.82 deg)"),
)
PAIRS = (("strict", "strict_high_lift", "strict_stall_probe"),
         ("adjoint", "adjoint_high_lift", "adjoint_stall_probe"))
LIMITS = {"probe": PROBE_LIMIT, "recapture": RECAPTURE_LIMIT, "high_lift": HIGH_LIFT_LIMIT}


@dataclass(frozen=True)
class Rule:
    name: str
    description: str
    cl_enabled: bool = True
    std_tol: float = 1e-4
    slope_tol: float = 1e-6
    window_fraction: float = 0.25
    min_iterations: int = 100            # same-angle (warm) solves
    transition_min_iterations: int = 100  # solves whose inlet angle changed
    residual_on_angle_change: bool = False
    floors: dict | None = None
    floor_mode: str = "integrated"        # integrated: keep iterating; guard: reject
    end_time: float = END_TIME
    implementable_by_env: bool = False
    tags: tuple = field(default_factory=tuple)


@dataclass
class Solve:
    spec: SolveSpec
    iterations: np.ndarray
    cl: np.ndarray
    rows: list
    residual_stop: int
    stop_marker: str

    @property
    def reference(self):
        return float(self.cl[-1])


def round_half_away(value):
    """OpenFOAM round(scalar) is std::round: halves go away from zero."""
    return int(math.floor(value + 0.5)) if value >= 0 else -int(math.floor(-value + 0.5))


def native_statistics(cl, t, fraction):
    """DAFoam calcFuncStd/calcFuncSlope evaluated in loop() at timeIndex t.

    ``cl[i]`` is the CL of iteration i+1, so at timeIndex t the history holds
    cl[0:t].  Returns (relative std, signed relative slope per iteration).
    """
    if t < 1:
        return 0.0, 0.0
    window = max(2, round_half_away(fraction * t))
    y = np.asarray(cl[max(0, t - window):t], dtype=float)
    n = len(y)
    mean = y.sum() / (n + 1e-16)
    std = math.sqrt(float(((y - mean) ** 2).sum()) / (n + 1e-16)) / abs(mean + 1e-16)
    x = np.arange(n, dtype=float)
    xm = x.sum() / (n + 1e-16)
    sxy = float(((x - xm) * (y - mean)).sum())
    sxx = float(((x - xm) ** 2).sum())
    return std, (sxy / (sxx + 1e-16)) / abs(mean + 1e-16)


def statistics_series(cl, fraction):
    """Vectorized native statistics for every timeIndex 1..len(cl) (index t-1)."""
    cl = np.asarray(cl, dtype=float)
    total = len(cl)
    t = np.arange(1, total + 1)
    window = np.maximum(2, np.floor(fraction * t + 0.5).astype(int))
    n = np.minimum(window, t).astype(float)
    start = t - n.astype(int)
    # Center before the cumulative sums to avoid cancellation in the variance.
    shift = float(cl.mean()) if total else 0.0
    y = cl - shift
    c1 = np.concatenate([[0.0], np.cumsum(y)])
    c2 = np.concatenate([[0.0], np.cumsum(y * y)])
    k = np.arange(total, dtype=float)
    ck = np.concatenate([[0.0], np.cumsum(k * y)])
    sy = c1[t] - c1[start]
    syy = c2[t] - c2[start]
    # sum over window of (i - start) * y_i
    sxy_raw = (ck[t] - ck[start]) - start * sy
    centered = sy / n
    var = np.maximum(syy / n - centered * centered, 0.0)
    mean = centered + shift
    std = np.sqrt(var) / np.abs(mean)
    xm = (n - 1) / 2
    sxx = n * (n * n - 1) / 12
    slope = (sxy_raw - xm * sy) / np.where(sxx > 0, sxx, np.inf) / np.abs(mean)
    return std, slope


def floor_series(solve, floors):
    ok = np.ones(len(solve.cl), dtype=bool)
    if not floors:
        return ok
    for index, row in enumerate(solve.rows):
        for name, limit in floors.items():
            value = row.get(name)
            if value in (None, "") or not float(value) <= limit:
                ok[index] = False
                break
    return ok


def replay(rule, solve, cache=None):
    """Return the stop record of ``rule`` on ``solve``."""
    spec = solve.spec
    total = len(solve.cl)
    residual_stop = solve.residual_stop
    cl_allowed = rule.cl_enabled and not (rule.residual_on_angle_change and spec.angle_change)
    minimum = rule.transition_min_iterations if spec.angle_change else rule.min_iterations
    stop, reason, stats = residual_stop, "residual", None
    rejected = False
    if cl_allowed:
        key = (id(solve), rule.window_fraction)
        if cache is not None and key in cache:
            std, slope = cache[key]
        else:
            std, slope = statistics_series(solve.cl, rule.window_fraction)
            if cache is not None:
                cache[key] = (std, slope)
        t = np.arange(1, total + 1)
        native = (std < rule.std_tol) & (np.abs(slope) < rule.slope_tol) & (t > minimum) & (t < rule.end_time)
        floors_ok = floor_series(solve, rule.floors)
        fire = native & floors_ok if rule.floor_mode == "integrated" else native
        hits = np.flatnonzero(fire[:residual_stop - 1])
        if hits.size:
            index = int(hits[0])
            stop = index + 1
            stats = {"relative_std": float(std[index]), "relative_slope_per_iteration": float(slope[index])}
            reason = "cl"
            if rule.floors:
                reason = "cl_with_floors" if rule.floor_mode == "integrated" else "cl"
                if rule.floor_mode == "guard" and not floors_ok[index]:
                    rejected, reason = True, "cl_rejected_by_floor_guard"
    cl_stop = float(solve.cl[stop - 1])
    error = cl_stop - solve.reference
    return {"solve": spec.key, "rule": rule.name, "stop_iteration": stop, "stop_reason": reason,
            "rejected": rejected, "CL_at_stop": cl_stop, "CL_reference": solve.reference,
            "CL_error": error, "abs_CL_error": abs(error),
            "residual_stop_iteration": residual_stop,
            "iterations_saved": residual_stop - stop, "native_statistics_at_stop": stats,
            "cl_stopping_allowed": cl_allowed, "min_iterations": minimum}


STRESS_STEP = 10
STRESS_MAX_OFFSET = 1500
STRESS_TAIL = 150


def phase_stress(rule, solve, step=STRESS_STEP, max_offset=STRESS_MAX_OFFSET, tail=STRESS_TAIL):
    """Worst stop error when the same solve starts ``k`` iterations into its transient.

    The fields at iteration k are a valid initial state whose future is the
    recorded trajectory, so dropping the first k iterations emulates a solve
    seeded at a different phase of the same transient (e.g. after a falsely
    converged predecessor).  Offsets stop ``tail`` iterations before the
    residual stop.  This probes robustness to turning-point timing; it is not
    a statistical bound.
    """
    worst = {"abs_CL_error": 0.0, "offset": 0, "stop_iteration": None, "CL_error": 0.0}
    for k in range(0, min(max_offset, solve.residual_stop - tail) + 1, step):
        shifted = Solve(solve.spec, solve.iterations[:len(solve.cl) - k], solve.cl[k:], solve.rows[k:],
                        solve.residual_stop - k, solve.stop_marker)
        record = replay(rule, shifted)
        if record["rejected"]:
            return {"abs_CL_error": math.inf, "offset": k, "stop_iteration": record["stop_iteration"],
                    "CL_error": record["CL_error"], "rejected": True}
        if record["abs_CL_error"] > worst["abs_CL_error"]:
            worst = {"abs_CL_error": record["abs_CL_error"], "offset": k,
                     "stop_iteration": record["stop_iteration"], "CL_error": record["CL_error"]}
    return worst


def evaluate(rule, solves, cache=None, stress=True):
    rows = {key: replay(rule, solve, cache) for key, solve in solves.items()}
    if stress:
        for key, solve in solves.items():
            rows[key]["phase_stress"] = phase_stress(rule, solve)
    for key, solve in solves.items():
        prev = solve.spec.predecessor
        exact = prev is None or (rows[prev]["stop_iteration"] == rows[prev]["residual_stop_iteration"]
                                 and rows[prev]["replay_exact"])
        rows[key]["replay_exact"] = exact
        rows[key]["predecessor"] = prev
        rows[key]["limit"] = LIMITS[solve.spec.role]
    margins = {}
    for label, high, probe in PAIRS:
        error = rows[high]["CL_error"] - rows[probe]["CL_error"]
        margins[label] = {"reference_margin": solves[high].reference - solves[probe].reference,
                          "margin_at_stop": rows[high]["CL_at_stop"] - rows[probe]["CL_at_stop"],
                          "margin_error": error}
        rows[probe]["margin_error"] = error
        rows[high]["margin_error"] = error
    rows["primary_recapture"]["margin_error"] = None
    ratios = {key: row["abs_CL_error"] / row["limit"] for key, row in rows.items()}
    required = ("strict_stall_probe", "adjoint_stall_probe", "primary_recapture")
    passes_required = all(ratios[k] < 1 for k in required) and not any(r["rejected"] for r in rows.values())
    passes_all = passes_required and all(ratio < 1 for ratio in ratios.values())
    stress_ratios = ({key: row["phase_stress"]["abs_CL_error"] / row["limit"] for key, row in rows.items()}
                     if stress else None)
    saved = sum(r["iterations_saved"] for r in rows.values())
    transition = [k for k, solve in solves.items() if solve.spec.angle_change]
    transition_saved = sum(rows[k]["iterations_saved"] for k in transition)
    transition_total = sum(rows[k]["residual_stop_iteration"] for k in transition)
    reference_iterations = sum(r["residual_stop_iteration"] for r in rows.values())
    return {"rule": asdict(rule), "solves": rows, "margins": margins,
            "worst_error_to_limit_ratio": max(ratios.values()),
            "passes_task_requirements": passes_required,
            "passes_all_limits": passes_all,
            "passes_with_safety_factor": passes_all and max(ratios.values()) <= 1 / SAFETY_FACTOR,
            "phase_stress_worst_ratio": max(stress_ratios.values()) if stress else None,
            "passes_task_requirements_under_stress": (stress and all(stress_ratios[k] < 1 for k in required)),
            "passes_all_limits_under_stress": (stress and passes_all
                                               and all(r < 1 for r in stress_ratios.values())),
            "all_replays_exact": all(r["replay_exact"] for r in rows.values()),
            "iterations_saved": saved, "reference_iterations": reference_iterations,
            # optimizer primal solves start from the other scenario's state (shared
            # solver, no state reset in mphys solve_nonlinear): angle-change solves
            "angle_change_iterations_saved": transition_saved,
            "angle_change_fraction_saved": transition_saved / transition_total,
            "fraction_saved": saved / reference_iterations}


def _log_solves(text):
    parts = re.split(r"(?m)^Running Primal Solver\s+\d+\s*$", text)[1:]
    return parts


def load_solves(control_dir):
    solves = {}
    by_log = {}
    for spec in SOLVES:
        if spec.log not in by_log:
            with (control_dir / "history" / f"{spec.log}.csv").open() as handle:
                rows = list(csv.DictReader(handle))
            text = (control_dir / f"{spec.log}.log").read_text(errors="replace")
            by_log[spec.log] = (rows, _log_solves(text))
        rows, log_parts = by_log[spec.log]
        index = 0 if spec.scenario == "high_lift" else 1
        mine = [r for r in rows if r["scenario"] == spec.scenario]
        # the native stop block repeats the final iteration without residuals
        unique = {}
        for row in mine:
            it = int(row["iteration"])
            if it in unique:
                if float(unique[it]["CL"]) != float(row["CL"]):
                    raise ValueError(f"{spec.key}: repeated iteration {it} with different CL")
                continue
            unique[it] = row
        iterations = np.array(sorted(unique))
        if not np.array_equal(iterations, np.arange(1, len(iterations) + 1)):
            raise ValueError(f"{spec.key}: history is not printed at every iteration")
        ordered = [unique[i] for i in iterations]
        part = log_parts[index]
        marker = re.search(r"Minimal residual\s+(\S+)\s+satisfied the prescribed tolerance\s+(\S+)", part)
        if not marker:
            raise ValueError(f"{spec.key}: reference solve did not stop on the residual criterion")
        solves[spec.key] = Solve(spec, iterations, np.array([float(r["CL"]) for r in ordered]),
                                 ordered, int(iterations[-1]), marker.group(0))
    return solves


def named_rules():
    # The historical pilot default (slope 1e-6); production now defaults to 1e-7.
    env = {"PRIMAL_STOP_POLICY": "residual_or_cl", "PRIMAL_CL_SLOPE_TOL": "1e-6"}
    _, policy = stopping_settings("run_primary", env, END_TIME)
    native = dict(std_tol=policy["std_tolerance"], slope_tol=policy["slope_tolerance_per_iteration"],
                  window_fraction=policy["window_fraction"], min_iterations=policy["min_iterations"],
                  transition_min_iterations=policy["min_iterations"], end_time=policy["end_time"])
    base = Rule("native_default", "current production residual_or_cl defaults (std 1e-4, slope 1e-6, "
                "25% window, >100 iterations)", implementable_by_env=True, **native)
    rules = [
        Rule("residual_only", "reference: PRIMAL_STOP_POLICY=residual", cl_enabled=False,
             implementable_by_env=True),
        base,
        replace(base, name="a_residual_on_angle_change", residual_on_angle_change=True,
                implementable_by_env=False,
                description="(a) residual required when the inlet angle differs from the initial state; "
                            "native CL stop only for same-angle warm solves"),
        replace(base, name="b_floors", floors=dict(FLOORS), implementable_by_env=False,
                description="(b) native CL stop only when continuity<=1e-6 and p/U initRes<=1e-5 "
                            "at the stop iteration (keeps iterating otherwise)"),
        replace(base, name="b_floors_guard", floors=dict(FLOORS), floor_mode="guard",
                implementable_by_env=False,
                description="(b, guard-only variant) native CL stop, then reject the solve if the floors fail"),
        replace(base, name="c_slope1e-7_probe_min500", slope_tol=1e-7, transition_min_iterations=500,
                implementable_by_env=False,
                description="(c) slope 1e-7; >500 iterations for angle-change solves, >100 otherwise"),
        replace(base, name="c_slope1e-7_only", slope_tol=1e-7, implementable_by_env=True,
                description="(c, env-only) slope 1e-7, >100 iterations everywhere (PRIMAL_CL_SLOPE_TOL=1e-7)"),
        replace(base, name="c_slope1e-7_min500_uniform", slope_tol=1e-7, min_iterations=500,
                transition_min_iterations=500, implementable_by_env=True,
                description="(c, uniform) slope 1e-7 and >500 iterations for every solve "
                            "(PRIMAL_CL_SLOPE_TOL=1e-7 PRIMAL_CL_MIN_ITERS=500)"),
        replace(base, name="d_a+b", residual_on_angle_change=True, floors=dict(FLOORS),
                description="(d) a + b: residual on angle change; same-angle CL stop with floors"),
        replace(base, name="d_b+c", slope_tol=1e-7, transition_min_iterations=500, floors=dict(FLOORS),
                description="(d) b + c: slope 1e-7, >500 on angle change, floors on every CL stop"),
        replace(base, name="d_a+c", residual_on_angle_change=True, slope_tol=1e-7,
                description="(d) a + c: residual on angle change; same-angle CL stop with slope 1e-7"),
        replace(base, name="d_b+c_uniform", slope_tol=1e-7, min_iterations=500,
                transition_min_iterations=500, floors=dict(FLOORS),
                description="(d) b + uniform c: slope 1e-7, >500 everywhere, floors on every CL stop"),
    ]
    return rules


def sensitivity_rules():
    rules = []
    grid = itertools.product((1e-4, 3e-5, 1e-5), (1e-6, 3e-7, 1e-7, 3e-8), (0.25, 0.5),
                             (100, 300, 500, 1000, 1500), (False, True), (False, True))
    for std, slope, fraction, tmin, floors, uniform in grid:
        name = (f"std{std:g}_slope{slope:g}_frac{fraction:g}_tmin{tmin}"
                f"{'_floors' if floors else ''}{'_uniform' if uniform else ''}")
        rules.append(Rule(name, "sensitivity grid", std_tol=std, slope_tol=slope,
                          window_fraction=fraction, min_iterations=tmin if uniform else 100,
                          transition_min_iterations=tmin, floors=dict(FLOORS) if floors else None,
                          implementable_by_env=uniform and not floors,
                          tags=("grid",)))
    return rules


def cross_check_pilot(solves, pilot_dir):
    """The pilot started block 1 from the same seed: its high-lift stop is an exact replay target."""
    text = (pilot_dir / "strict_block_1.log").read_text(errors="replace")
    pilot = parse_history(text)
    high = [r for r in pilot if r["scenario"] == "high_lift"]
    probe = [r for r in pilot if r["scenario"] == "stall_probe"]
    control = solves["strict_high_lift"]
    stop_row = high[-1]
    stats_stop = native_statistics(control.cl, stop_row["iteration"], 0.25)
    rule = [r for r in named_rules() if r.name == "native_default"][0]
    replayed = replay(rule, control)
    printed = []
    for row in high + probe:
        if row is stop_row or row is probe[-1] or row["iteration"] <= 1:
            continue
        solve = solves["strict_high_lift" if row["scenario"] == "high_lift" else "strict_stall_probe"]
        # the std printed with iteration t was computed in loop() at timeIndex t-1
        std, slope = native_statistics(solve.cl, row["iteration"] - 1, 0.25)
        printed.append({"scenario": row["scenario"], "iteration": row["iteration"],
                        "pilot_CL": row["CL"], "control_CL": float(solve.cl[row["iteration"] - 1]),
                        "pilot_std": row["native_std"], "replay_std": std,
                        "pilot_slope": row["native_slope"], "replay_slope": slope})
    probe_replay = replay(rule, solves["strict_stall_probe"])
    return {
        "high_lift_stop": {
            "pilot_iteration": stop_row["iteration"], "replay_iteration": replayed["stop_iteration"],
            "pilot_CL": stop_row["CL"], "replay_CL": replayed["CL_at_stop"],
            "pilot_std": stop_row["native_std"], "replay_std": stats_stop[0],
            "pilot_slope": stop_row["native_slope"], "replay_slope": stats_stop[1],
            "exact_match": (replayed["stop_iteration"] == stop_row["iteration"]
                            and math.isclose(replayed["CL_at_stop"], stop_row["CL"], rel_tol=1e-11)
                            and math.isclose(stats_stop[0], stop_row["native_std"], rel_tol=1e-4)
                            and math.isclose(stats_stop[1], stop_row["native_slope"], rel_tol=1e-3)),
        },
        "printed_statistics": printed,
        "stall_probe": {
            "note": "pilot probe started from the 101-iteration high-lift state, the control probe "
                    "from the 1245-iteration residual-converged state; not an exact replay",
            "pilot_stop_iteration": probe[-1]["iteration"], "pilot_CL": probe[-1]["CL"],
            "replay_stop_iteration": probe_replay["stop_iteration"],
            "replay_CL": probe_replay["CL_at_stop"],
            "max_abs_CL_difference_at_printed_iterations": max(
                abs(p["pilot_CL"] - p["control_CL"]) for p in printed if p["scenario"] == "stall_probe"),
        },
    }


def cross_check_oct5(solves, oct5_dir):
    """October 5 printed every 100 iterations: confirm the same trajectories and stops."""
    out = {}
    texts = {}
    for spec in SOLVES:
        if spec.log not in texts:
            texts[spec.log] = parse_history((oct5_dir / f"{spec.log}.log").read_text(errors="replace"))
        rows = [r for r in texts[spec.log] if r["scenario"] == spec.scenario]
        solve = solves[spec.key]
        diffs = [abs(r["CL"] - solve.cl[r["iteration"] - 1]) for r in rows if r["iteration"] <= len(solve.cl)]
        out[spec.key] = {"oct5_final_iteration": rows[-1]["iteration"], "oct5_final_CL": rows[-1]["CL"],
                         "control_final_iteration": solve.residual_stop, "control_final_CL": solve.reference,
                         "printed_points": len(diffs), "max_abs_CL_difference": max(diffs)}
    return out


def execution_rate(oct5_dir):
    """Seconds per iteration from October 5 logs (printed every 100 iterations, no history overhead)."""
    total_dt = total_di = 0.0
    for name in ("strict_block_1", "primary"):
        last = None
        for part in _log_solves((oct5_dir / f"{name}.log").read_text(errors="replace")):
            last = None
            for match in re.finditer(r"(?m)^Time =\s*(\d+)\s*$(.*?)^ExecutionTime =\s*([0-9.eE+-]+) s",
                                     part, flags=re.S):
                it, et = int(match[1]), float(match[3])
                if last and it > last[0]:
                    total_di += it - last[0]
                    total_dt += et - last[1]
                last = (it, et)
    return total_dt / total_di if total_di else float("nan")


def _fmt_stress(entry, key):
    worst = entry["solves"][key].get("phase_stress")
    if not worst:
        return "n/a"
    if worst.get("rejected"):
        return "REJ"
    return f"{worst['abs_CL_error']:.1e} (k={worst['offset']})"


def markdown(result):
    lines = []
    rules = result["named_rules"]
    keys = [s.key for s in SOLVES]
    lines.append("| Rule | " + " | ".join(keys) + " | Margin err strict / adjoint | Saved (it, %) | Task req. | All limits | 2x safety | Stress: probe / recapture worst | Task req. under stress |")
    lines.append("| --- |" + " ---: |" * len(keys) + " ---: | ---: | :---: | :---: | :---: | ---: | :---: |")
    for entry in rules:
        cells = []
        for key in keys:
            row = entry["solves"][key]
            flag = "" if row["replay_exact"] else "*"
            reject = " REJ" if row["rejected"] else ""
            cells.append(f"{row['stop_iteration']}{flag} / {row['CL_error']:+.2e}{reject}")
        m = entry["margins"]
        lines.append(
            f"| `{entry['rule']['name']}` | " + " | ".join(cells)
            + f" | {m['strict']['margin_error']:+.1e} / {m['adjoint']['margin_error']:+.1e}"
            + f" | {entry['iterations_saved']} ({100 * entry['fraction_saved']:.1f}%)"
            + f" | {'yes' if entry['passes_task_requirements'] else 'no'}"
            + f" | {'yes' if entry['passes_all_limits'] else 'no'}"
            + f" | {'yes' if entry['passes_with_safety_factor'] else 'no'}"
            + f" | {_fmt_stress(entry, 'strict_stall_probe')} / {_fmt_stress(entry, 'primary_recapture')}"
            + f" | {'yes' if entry['passes_task_requirements_under_stress'] else 'no'} |")
    return "\n".join(lines)


def plot(solves, result, path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    shown = [("native_default", "#2a78d6", "o"), ("b_floors", "#eb6834", "s"),
             ("c_slope1e-7_probe_min500", "#1baf7a", "^"), (result["recommendation"]["rule"], "#4a3aa7", "D")]
    by_name = {e["rule"]["name"]: e for e in result["named_rules"]}
    fig, axes = plt.subplots(len(SOLVES), 1, figsize=(9, 2.6 * len(SOLVES)), constrained_layout=True)
    for ax, spec in zip(axes, SOLVES):
        solve = solves[spec.key]
        ref = solve.reference
        limit = LIMITS[spec.role]
        ax.plot(solve.iterations, solve.cl, color="#52514e", lw=1.2, label="CL (residual-only control)")
        ax.axhline(ref, color="#898781", lw=0.8, ls="--", label="residual-converged CL")
        ax.axhspan(ref - limit, ref + limit, color="#898781", alpha=0.12, lw=0,
                   label="acceptance band (±limit in panel title)")
        seen = set()
        for offset, (name, color, marker) in enumerate(shown):
            if name in seen or name not in by_name:
                continue
            seen.add(name)
            row = by_name[name]["solves"][spec.key]
            ax.plot(row["stop_iteration"], row["CL_at_stop"], marker=marker, ms=9, color=color, ls="none",
                    mec="#fcfcfb", mew=1.5, zorder=5 + offset,
                    label=f"{name}" + (" (recommended)" if name == result["recommendation"]["rule"] else ""))
        lo, hi = np.percentile(solve.cl, [1, 100])
        pad = max(4 * limit, 0.15 * (hi - lo))
        ax.set_ylim(min(lo, ref - limit) - pad, max(hi, ref + limit) + pad)
        ax.set_xlim(0, len(solve.cl) * 1.02)
        ax.set_title(f"{spec.description}; limit ±{limit:g}", fontsize=9, loc="left", color="#0b0b0b")
        ax.set_ylabel("CL", color="#52514e")
        ax.tick_params(colors="#52514e", labelsize=8)
        ax.grid(color="#e4e3df", lw=0.6)
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
    axes[-1].set_xlabel("solver iteration", color="#52514e")
    handles, labels = axes[0].get_legend_handles_labels()
    fig.legend(handles, labels, loc="outside upper center", ncol=3, fontsize=8, frameon=False)
    fig.savefig(path, dpi=150, facecolor="#fcfcfb")
    plt.close(fig)


def recommend(named):
    """Most iterations saved among CL rules that pass every limit with the safety factor on the
    replay AND keep probe/recapture inside their limits under the phase-shift stress test."""
    eligible = [e for e in named if e["rule"]["cl_enabled"] and e["passes_with_safety_factor"]
                and e["passes_task_requirements_under_stress"]]
    if not eligible:
        return {"rule": "residual_only", "reason": "no CL rule passes the limits with the safety factor"}
    best = max(eligible, key=lambda e: (e["iterations_saved"], -e["worst_error_to_limit_ratio"]))
    return {"rule": best["rule"]["name"], "iterations_saved": best["iterations_saved"],
            "fraction_saved": best["fraction_saved"],
            "worst_error_to_limit_ratio": best["worst_error_to_limit_ratio"],
            "phase_stress_worst_ratio": best["phase_stress_worst_ratio"],
            "criterion": "replay: probe <1e-3, recapture <1e-4, high-lift <1e-4 at half the limit "
                         f"(safety factor {SAFETY_FACTOR:g}); phase stress: probe <1e-3 and recapture <1e-4; "
                         "then maximize iterations saved",
            "eligible": [e["rule"]["name"] for e in eligible]}


def calibrate(control_dir, pilot_dir=None, oct5_dir=None, grid=True):
    solves = load_solves(control_dir)
    cache = {}
    named = [evaluate(rule, solves, cache) for rule in named_rules()]
    sensitivity = []
    for rule in (sensitivity_rules() if grid else ()):
        entry = evaluate(rule, solves, cache, stress=False)
        # the stress test is only informative for rules that pass the plain replay
        sensitivity.append(evaluate(rule, solves, cache) if entry["passes_task_requirements"] else entry)
    result = {
        "schema_version": 1,
        "scope": ("Calibration on ONE geometry (October 5 snappy baseline), ONE 17,096-cell snappy mesh and "
                  "ONE seed; it is not a universal tolerance and does not change the production policy."),
        "native_criterion": {
            "source": "DASolver::loop/calcFuncStd/calcFuncSlope (logs/cl_stopping_source/DASolver.C) and "
                      "post/primal_stopping.py stopping_settings",
            "statistics": "trailing max(2, round(window_fraction*t)) iterations at timeIndex t; population "
                          "std/|mean|; least-squares slope per iteration/|mean|",
            "stop": "t > min_iterations and t < endTime and (residual < 1e-7 or (std < std_tol and "
                    "|slope| < slope_tol))",
        },
        "phase_stress": {"description": phase_stress.__doc__.strip(), "step": STRESS_STEP,
                         "max_offset": STRESS_MAX_OFFSET, "tail_guard": STRESS_TAIL},
        "limits": {"probe": PROBE_LIMIT, "recapture": RECAPTURE_LIMIT,
                   "high_lift_additional": HIGH_LIFT_LIMIT, "safety_factor": SAFETY_FACTOR},
        "solves": {k: {"description": s.spec.description, "angle_change": s.spec.angle_change,
                       "predecessor": s.spec.predecessor, "residual_stop_iteration": s.residual_stop,
                       "residual_converged_CL": s.reference, "stop_marker": s.stop_marker}
                   for k, s in solves.items()},
        "named_rules": named,
        "sensitivity": [{"rule": e["rule"]["name"], "passes_task_requirements": e["passes_task_requirements"],
                         "passes_all_limits": e["passes_all_limits"],
                         "passes_with_safety_factor": e["passes_with_safety_factor"],
                         "all_replays_exact": e["all_replays_exact"],
                         "implementable_by_env": e["rule"]["implementable_by_env"],
                         "worst_error_to_limit_ratio": e["worst_error_to_limit_ratio"],
                         "phase_stress_worst_ratio": e["phase_stress_worst_ratio"],
                         "passes_task_requirements_under_stress": e["passes_task_requirements_under_stress"],
                         "iterations_saved": e["iterations_saved"],
                         "stops": {k: [r["stop_iteration"], r["CL_error"]] for k, r in e["solves"].items()}}
                        for e in sensitivity],
    }
    result["recommendation"] = recommend(named)
    result["best_grid_with_safety_factor"] = sorted(
        (s for s in result["sensitivity"] if s["passes_with_safety_factor"]),
        key=lambda s: -s["iterations_saved"])[:10]
    result["best_grid_under_stress"] = sorted(
        (s for s in result["sensitivity"] if s["passes_task_requirements_under_stress"]),
        key=lambda s: -s["iterations_saved"])[:10]
    if pilot_dir and pilot_dir.is_dir():
        result["pilot_cross_check"] = cross_check_pilot(solves, pilot_dir)
    if oct5_dir and oct5_dir.is_dir():
        result["oct5_cross_check"] = cross_check_oct5(solves, oct5_dir)
        rate = execution_rate(oct5_dir)
        result["seconds_per_iteration_oct5"] = rate
        for entry in named:
            entry["estimated_seconds_saved"] = entry["iterations_saved"] * rate
    return solves, result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--control", type=Path, default=DEFAULT_CONTROL,
                        help="residual-only candidate dir with history/*.csv and logs")
    parser.add_argument("--pilot", type=Path, default=DEFAULT_PILOT)
    parser.add_argument("--oct5", type=Path, default=DEFAULT_OCT5)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--no-plot", action="store_true")
    parser.add_argument("--skip-grid", action="store_true", help="named rules only (the grid takes minutes)")
    args = parser.parse_args(argv)
    solves, result = calibrate(args.control, args.pilot, args.oct5, grid=not args.skip_grid)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    (args.output_dir / "calibration.json").write_text(json.dumps(result, indent=2) + "\n")
    table = markdown(result)
    (args.output_dir / "calibration_table.md").write_text(
        "# Native CL stopping calibration (offline replay)\n\n"
        + result["scope"] + "\n\n"
        "Cells: stop iteration / CL error versus the same solve's residual-converged CL. "
        "`*` = predecessor solve stopped early, so the initial state differs from the control "
        "(replay not exact). `REJ` = solve rejected by the guard. Limits: probe 1e-3, recapture 1e-4 "
        "(task); high-lift 1e-4 (added).\n\n" + table + "\n\n"
        f"Recommendation: `{result['recommendation']['rule']}`.\n")
    if not args.no_plot:
        plot(solves, result, args.output_dir / "calibration_trajectories.png")
    print(table)
    print(json.dumps(result["recommendation"], indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
