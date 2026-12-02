#!/usr/bin/env python3
"""Frozen primal-history fixtures and cadence replays for the CL-only diagnostic.

``freeze`` condenses saved per-iteration histories (``history/*.csv`` from
post/extract_primal_history.py plus the runtime stop records) into compact
canonical fixtures with source SHA-256. ``synthesize_log`` turns a fixture back
into solver-format log text at any print interval, using the same structure the
solver prints (iteration 1, every n-th iteration and the stop iteration; one
loop per native invocation; continuation and guard records). Tests and the
frozen summary therefore run without the untracked analysis directories.
No CFD is run.
"""

from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from primal_log import solve_groups  # noqa: E402
from primal_stopping import (CONTINUE_PREFIX, GUARD_PREFIX, POLICY_PREFIX, guard_from_log,  # noqa: E402
                             policy_from_log)

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "cl_reporting"
CANDIDATE = ("stages/current_joint_run_20260901T091641Z/02_joint/remesh_validation/"
             "candidates/shape_baseline")
ANALYSIS = ROOT / "logs" / "analysis"
PAIR = ANALYSIS / "topology_perturbation_pair_20261008" / "evidence"
CONTROL = ANALYSIS / "residual_history_control_20261007" / "evidence" / CANDIDATE
T01 = ANALYSIS / "adaptive_topology" / "control" / "evidence" / CANDIDATE
PILOT = ANALYSIS / "snappy_clstop_pilot_20261007" / "evidence" / CANDIDATE
COLD = (ANALYSIS / "project_review_20261009" / "cold_branch_evidence" / CANDIDATE / "cold_validation.json")

# name -> (description, history directory, solve files, stop-record source)
DENSE = {
    "oct7_residual_control": (
        "October 7 residual-only control (task 1.2), print interval 1, unchanged geometry; "
        "stop = 1e-7 residual in every solve; no native statistics printed",
        CONTROL, ("strict_block_1", "primary", "adjoint"), "log"),
    "t01_confirmation": (
        "Adaptive-topology T01 control (= task 1.6 rule (a)+(c)), print interval 1; angle-change solves "
        "continued over many native invocations, the adjoint high-lift solve stopped natively on CL",
        T01, ("strict_block_1", "primary", "adjoint"), "stops"),
    "p3mm_mapped": (
        "+3 mm main-shape perturbation (task 3.1a), print interval 1, mapped primary seed, residual stops",
        PAIR / "topology_perturb_main_p3mm" / "candidate", ("strict_block_1", "primary", "adjoint"), "stops"),
    "m3mm_capped": (
        "-3 mm main-shape perturbation (task 3.1b): the strict high-lift solve ended on the 4000-iteration cap",
        PAIR / "topology_perturb_main_m3mm" / "candidate", ("strict_block_1",), "stops"),
}
SPARSE = {
    "oct7_pilot": (
        "October 7 CL-stopping pilot, default print interval 100: native stops at 101/289 (probe false "
        "convergence), 2312 (recapture under-converged by 7e-4) and 104/288 (adjoint)",
        PILOT, ("strict_block_1", "primary", "adjoint")),
}
SCENARIO_NAMES = {1: "high_lift", 2: "stall_probe"}


def sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _source(path):
    path = Path(path)
    return {"path": str(path.relative_to(ROOT)), "sha256": sha256(path), "bytes": path.stat().st_size}


def _new_invocation():
    return {"CL": [], "iterations": [], "std": "", "slope": "", "diag": {}, "stop": None}


def _read_history(path):
    """One entry per solve (contiguous scenario block): its invocations as parallel lists.

    Every native invocation restarts ``iteration`` at 1; the stop block repeats
    the final iteration, which is kept once (the later, stop-block row wins).
    """
    solves, previous = [], None
    for row in csv.DictReader(open(path)):
        scenario, iteration = row["scenario"], int(row["iteration"])
        if previous is None or scenario != previous[0]:
            solves.append({"scenario": scenario, "invocations": [_new_invocation()]})
        elif iteration < previous[1]:
            solves[-1]["invocations"].append(_new_invocation())
        invocation = solves[-1]["invocations"][-1]
        repeated_stop_row = previous is not None and scenario == previous[0] and iteration == previous[1]
        if repeated_stop_row:
            invocation["CL"][-1] = row["CL"]
        else:
            invocation["CL"].append(row["CL"])
            invocation["iterations"].append(iteration)
        invocation["std"], invocation["slope"] = row["native_std"], row["native_slope"]
        invocation["diag"] = {k: row[k] for k in ("continuity", "p_initRes", "nuTilda_initRes")
                              if row.get(k, "") != ""}
        previous = (scenario, iteration)
    return solves


def _policy_file(directory):
    for candidate in (directory / "primal_stopping_policy.json", directory.parent / "logs" / "primal_stopping_policy.json"):
        if candidate.is_file():
            return candidate
    return None


def freeze_dense(name):
    description, directory, files, kind = DENSE[name]
    case = {"name": name, "description": description, "kind": "dense", "sources": [], "policy": None, "solves": []}
    for file_name in files:
        history = directory / "history" / f"{file_name}.csv"
        case["sources"].append(_source(history))
        solves = _read_history(history)
        log_path = directory / f"{file_name}.log"
        texts = [None] * len(solves)
        if kind == "log" or (log_path.is_file() and log_path.stat().st_size > 10 ** 6):
            case["sources"].append(_source(log_path))
            text = log_path.read_text(errors="replace")
            case["policy"] = case["policy"] or policy_from_log(text)
            texts = [g["text"] for g in solve_groups(text)]
        if kind == "stops":
            stops_path = directory / f"{file_name}.stops.jsonl"
            case["sources"].append(_source(stops_path))
            guards = [json.loads(line) for line in stops_path.read_text().splitlines() if line.strip()]
        else:
            guards = [guard_from_log(t) for t in texts]
        if len(guards) != len(solves) or len(texts) != len(solves):
            raise ValueError(f"{name}/{file_name}: {len(solves)} solves, {len(guards)} stop records, "
                             f"{len(texts)} log groups")
        for solve, guard, text in zip(solves, guards, texts):
            invocations = solve["invocations"]
            solve["guard"] = guard
            # Stop kind of each invocation: the runtime record, else the log's own marker (pre-guard logs).
            kinds = [e.get("criterion") for e in (guard or {}).get("invocation_log", [])]
            if len(kinds) != len(invocations):
                kinds = [None] * (len(invocations) - 1) + ["residual" if text and "Minimal residual" in text else None]
            for invocation, stop in zip(invocations, kinds):
                invocation["stop"] = stop
                if invocation["iterations"] == list(range(1, len(invocation["iterations"]) + 1)):
                    invocation["iterations"] = None  # contiguous 1..n
            solve["file"] = file_name
        case["solves"].extend(solves)
    if case["policy"] is None:
        policy_path = _policy_file(directory)
        if policy_path is None:
            raise ValueError(f"{name}: no stopping policy record found")
        case["sources"].append(_source(policy_path))
        case["policy"] = json.loads(policy_path.read_text())
    return case


def freeze_sparse(name):
    description, directory, files = SPARSE[name]
    case = {"name": name, "description": description, "kind": "sparse", "sources": [], "policy": None, "solves": []}
    for file_name in files:
        log_path = directory / f"{file_name}.log"
        case["sources"].append(_source(log_path))
        text = log_path.read_text(errors="replace")
        case["policy"] = case["policy"] or policy_from_log(text)
        for group in solve_groups(text):
            guard = guard_from_log(group["text"])
            invocations = []
            for inv_no, inv in enumerate(group["invocations"], 1):
                rows = [s for s in group["samples"] if s[4] == inv_no]
                last = rows[-1]
                invocations.append({
                    "iterations": [int(r[0]) for r in rows],  # single invocation: position == local iteration
                    "CL": [repr(r[1]) for r in rows],
                    "std": repr(last[2]) if last[2] == last[2] else "",
                    "slope": repr(last[3]) if last[3] == last[3] else "",
                    "diag": {}, "stop": (guard or {}).get("criterion") or ("cl" if "Functions max std" in group["text"] else None)})
            case["solves"].append({"scenario": SCENARIO_NAMES.get(group["solve_index"], "solve"), "file": file_name,
                                   "invocations": invocations, "guard": guard})
    return case


def freeze_cold():
    report = json.loads(COLD.read_text())
    cold, converged = report["cold_start"], report["cl_only_convergence"]
    stop = converged["scenarios"][0]["runtime_stop"]
    return {
        "name": "cold_capped_summary", "kind": "summary_only",
        "description": ("Capped generic cold start (task 3.3, jony4, residual cap 4000). Only the saved report is "
                        "available locally: the per-iteration history was not collected, so this case replays "
                        "the last printed row with the solver's own rolling statistics and the runtime record."),
        "sources": [_source(COLD)], "policy": converged["native_stopping_policy"],
        "legacy_report": {"converged": converged["converged"], "window": converged["window"],
                          "slope_units": converged["slope_units"], "summary": converged["summary"]},
        "solves": [{"scenario": "high_lift", "file": "cold", "guard": stop, "invocations": [{
            "iterations": [int(cold["samples_printed"])], "CL": [repr(cold["last_cl"])],
            "std": repr(cold["last_window_std"]), "slope": repr(cold["last_window_slope"]),
            "diag": {"continuity": repr(stop["final_statistics"]["continuity_error"])}, "stop": "iteration_cap"}]}],
    }


def freeze_all(output=FIXTURES):
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    cases = [freeze_dense(n) for n in DENSE] + [freeze_sparse(n) for n in SPARSE] + [freeze_cold()]
    manifest = {"schema_version": 1, "generator": "post/cl_reporting_replay.py freeze", "cases": {}}
    for case in cases:
        data = json.dumps(case, sort_keys=True, separators=(",", ":")).encode()
        target = output / f"{case['name']}.json.gz"
        with gzip.GzipFile(target, "wb", mtime=0) as handle:
            handle.write(data)
        manifest["cases"][case["name"]] = {"file": target.name, "sha256": sha256(target), "bytes": target.stat().st_size,
                                           "kind": case["kind"], "sources": case["sources"]}
    (output / "manifest.json").write_text(json.dumps(manifest, indent=1, sort_keys=True) + "\n")
    return manifest


def load_case(name, directory=FIXTURES):
    with gzip.open(Path(directory) / f"{name}.json.gz", "rt") as handle:
        return json.load(handle)


def case_names(directory=FIXTURES):
    return sorted(json.loads((Path(directory) / "manifest.json").read_text())["cases"])


# -- synthesis ------------------------------------------------------------------------------------

def _iterations(inv):
    return inv["iterations"] or list(range(1, len(inv["CL"]) + 1))


def _printed(iteration, interval, last):
    return iteration == 1 or iteration == last or (interval > 0 and iteration % interval == 0)


def _stop_lines(invocation, stats, policy):
    """The marker lines the native loop prints when a criterion ends an invocation."""
    stop = invocation.get("stop")
    if stop == "residual":
        value = stats.get("minimal_residual") or 5e-8
        return [f"Minimal residual {value} satisfied the prescribed tolerance 1e-07"]
    if stop == "cl":
        std = stats.get("relative_std") or (invocation["std"] if invocation["std"] != "" else 2e-5)
        slope = stats.get("relative_slope_per_iteration") or (
            abs(float(invocation["slope"])) if invocation["slope"] != "" else 5e-8)
        return [f"Functions max std {std} satisfied the prescribed tolerance {(policy or {}).get('std_tolerance', 1e-4)}",
                f"and their max abs(slope) {slope} satisfied the prescribed tolerance "
                f"{(policy or {}).get('slope_tolerance_per_iteration', 1e-7)}"]
    return []


def synthesize_log(case, *, interval=1, solves=None, truncate=None, with_policy=True, with_records=True):
    """Solver-format log of ``solves`` (indices into the case) at one print interval.

    The solver prints iteration 1, every ``interval``-th iteration of each
    invocation and its final iteration. ``truncate`` ends the first selected
    solve after that many cumulative iterations as if it had been stopped
    there: no stop marker, native statistics or runtime record (a replay, not
    a recorded stop).
    """
    lines = []
    if with_policy and case.get("policy"):
        lines.append(POLICY_PREFIX + json.dumps(case["policy"]))
    selected = range(len(case["solves"])) if solves is None else solves
    for number, index in enumerate(selected, 1):
        solve = case["solves"][index]
        invocations = solve["invocations"]
        cut = truncate if number == 1 else None
        guard = solve.get("guard") if with_records and cut is None else None
        lines += ["", f"Running Primal Solver {number:03d}"]
        cumulative = 0
        for k, invocation in enumerate(invocations):
            iterations, values = _iterations(invocation), invocation["CL"]
            partial = False
            if cut is not None:
                keep = [i for i, t in enumerate(iterations) if cumulative + t <= cut]
                if not keep:
                    break
                partial = len(keep) < len(iterations)
                iterations, values = [iterations[i] for i in keep], [values[i] for i in keep]
            last = iterations[-1]
            truncated_here = cut is not None and (partial or cumulative + last >= cut)
            final = truncated_here or k == len(invocations) - 1
            lines += ["", "Starting time loop", ""]
            for t, value in zip(iterations, values):
                if _printed(t, interval, last):
                    lines += [f"Time = {t}", f"CL: {value} final: {value}"]
            diag = {} if truncated_here else invocation.get("diag") or {}
            if "continuity" in diag:
                lines.append(f"Time step continuity errors : sum local = {diag['continuity']}")
            if "nuTilda_initRes" in diag:
                lines.append(f"nuTilda initRes: {diag['nuTilda_initRes']} finalRes: 0 nIters: 1")
            stats = ((guard or {}).get("final_statistics") or {}) if final else {}
            # Final block: the loop prints the stop marker, then the last CL row with its native statistics.
            lines.append(f"Time = {last}")
            if not truncated_here:
                lines += _stop_lines(invocation, stats, case.get("policy"))
            tail = f"CL: {values[-1]} final: {values[-1]}"
            if invocation["std"] != "" and not truncated_here:
                tail += f" std: {invocation['std']} slope: {invocation['slope']}"
            lines += [tail, "End", ""]
            cumulative += last
            if truncated_here:
                break
            if not final:
                if with_records:
                    lines.append(CONTINUE_PREFIX + json.dumps({
                        "invocation": k + 1, "iteration": float(last), "cumulative_iterations": float(cumulative),
                        "reason": "cl_stop_on_angle_change_solve"}))
            elif guard:
                lines.append(GUARD_PREFIX + json.dumps(guard))
    return "\n".join(lines) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    freeze = sub.add_parser("freeze", help="rebuild post/fixtures/cl_reporting from the saved histories")
    freeze.add_argument("--output", type=Path, default=FIXTURES)
    args = parser.parse_args(argv)
    manifest = freeze_all(args.output)
    for name, entry in manifest["cases"].items():
        print(f"{name}: {entry['bytes']} bytes, {len(entry['sources'])} sources")
    return 0


if __name__ == "__main__":
    sys.exit(main())
