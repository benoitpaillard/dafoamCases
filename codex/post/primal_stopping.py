"""Configure native DAFoam CL stopping and guard its unconditional success path.

Production rule (findings sections 18 and 21, adaptive-topology T03): a
*transition* solve must stop on the 1e-7 residual criterion; the native CL
std/slope criterion may end only a true unchanged warm solve. A solve is a
transition unless the state the solver holds is known, was produced by an
accepted solve (or restored from a content-certified one), and has the same
inlet angle/operating inputs, the same volume-mesh coordinates as actually
passed to DAFoam, and the same owning scenario. Unknown state is a transition.
DASolver caches its CL tolerances at construction, so the rule is enforced at
the Python boundary: the criterion that actually fired is parsed from the
solver's final statistics, and a CL stop on a transition solve makes the
boundary continue the solve (re-invoke solvePrimal from the in-memory state)
until the residual criterion fires or the cumulative iteration budget can no
longer be met.

Budget (schema 3): ``end_time`` is a cumulative cap over every invocation of
one solve. The installed image resets ``runTime`` to 0 inside every
``solvePrimal`` and exposes no endTime setter, so a continuation cannot be
interrupted exactly; it runs only while an in-budget stop is still possible
and any overshoot is recorded and rejected (``basis="over_budget"``) while the
criterion that fired is still reported in ``solver_convergence``.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path


POLICY_PREFIX = "Primal stopping policy: "
GUARD_PREFIX = "Primal stopping guard: "
CONTINUE_PREFIX = "Primal stopping continuation: "
# 2: runtime criterion/angle-change records (task 1.5). 3: explicit transition
# state, cumulative budget and solver-convergence/budget split (T03).
POLICY_SCHEMA_VERSION = 3
STATE_SCHEMA_VERSION = 1
PROVENANCE_KIND = "primal_state_provenance"
CERTIFICATE_KIND = "primal_seed_certificate"
DEFAULT_SEED_CERTIFICATE = "logs/primal_seed_certificate.json"
DEFAULT_STATE_PROVENANCE = "logs/primal_state_provenance.json"
# Native calls the boundary makes. Verified against
# logs/cl_stopping_source/compiled_api_check.json (post/test_primal_stopping.py).
# setSolverInput is only observed and forwarded unchanged (pyDAFoam calls it).
NATIVE_CALLS = ("solvePrimal", "getPrevPrimalSolTime", "getTimeOpFuncVal")
OBSERVED_CALLS = ("setSolverInput",)
# Calls that are forwarded unchanged but observed because they replace the
# solver's fields or mesh (pyDAFoam setStates/setVolCoords, mphys linearize).
STATE_OBSERVED_CALLS = ("getOFFields", "updateOFFields", "updateOFMesh")
# Any other call that rewrites fields/mesh makes the in-memory state unknown.
STATE_MUTATING_CALLS = ("setPrimalInitialConditions", "setPrimalBoundaryConditions",
                        "readMeshPoints", "readStateVars", "updateInputFieldUnsteady",
                        "meanStatesToStates")
CRITERIA = ("residual", "cl", "iteration_cap")
TRANSITION_REASONS = (
    "state_unknown", "predecessor_not_accepted", "seed_uncertified",
    "angle_unknown", "angle_changed", "operating_condition_unknown", "operating_condition_changed",
    "mesh_coordinates_unknown", "mesh_coordinates_changed",
    "owner_unknown", "scenario_owner_changed", "fields_replaced",
)
# Machine-readable summary of the solve-acceptance contract (documented in
# docs/MIGRATION.md "Native CL stopping"; frozen in
# logs/analysis/adaptive_topology/stopping_contract.json).
STOPPING_CONTRACT = {
    "policy_schema_version": POLICY_SCHEMA_VERSION,
    "transition": {
        "residual_required_if_any_of": list(TRANSITION_REASONS),
        "warm_requires_all_of": [
            "state produced by an accepted solve in this process, or restored from a "
            "content-certified accepted state (fields+mesh SHA-256)",
            "requested inlet angle within angle_tolerance_deg and identical other operating inputs",
            "identical rank-ordered digest of the volume coordinates passed to DAFoam",
            "identical owning scenario",
            "no unidentified field replacement since that state",
        ],
        "rule_none": "PRIMAL_ANGLE_CHANGE_RULE=none lets any criterion end any solve (diagnostic)",
    },
    "budget": {
        "cumulative_cap": "policy end_time, summed over all invocations of one solve",
        "eligible": "cumulative_iterations < cumulative_cap (an exact-cap stop is ineligible, "
                    "mirroring the native rule that a stop at iteration == endTime is a cap stop)",
        "continuation_guard": "continue a CL stop only if invocations < max_invocations and "
                              "cumulative + min_iterations + 1 < cumulative_cap",
        "exact_interruption_available": False,
        "over_budget": "criterion still reported in solver_convergence; accepted=false, "
                       "basis=over_budget, rejection_reason=iteration_budget_exceeded",
        "max_overshoot": "end_time - min_iterations - 2",
    },
    "separation": {
        "solver_convergence": "criterion that actually fired (independent of transition and budget)",
        "accepted": "production solve acceptance: valid criterion, transition rule, co-requirements, budget",
        "cl_only_label": "computed by analyze_cl_convergence; unchanged and not vetoed by these fields",
    },
}
NATIVE_STOP = re.compile(
    r"Functions max std\s+(\S+)\s+satisfied the prescribed tolerance\s+(\S+)"
    r"\s+and their max abs\(slope\)\s+(\S+)\s+satisfied the prescribed tolerance\s+(\S+)"
)


STOP_MARKER = re.compile(
    r"(?m)^Time =\s*(?P<t>\S+)\s*\n"
    r"(?:Minimal residual\s+(?P<res>\S+)\s+satisfied the prescribed tolerance\s+(?P<res_tol>\S+)"
    r"|Functions max std\s+(?P<std>\S+)\s+satisfied the prescribed tolerance\s+(?P<std_tol>\S+)"
    r"\s+and their max abs\(slope\)\s+(?P<slope>\S+)\s+satisfied the prescribed tolerance\s+(?P<slope_tol>\S+))")
CONTINUITY_LINE = re.compile(r"Time step continuity errors\s*:\s*sum local\s*=\s*(\S+)")
FIELD_RESIDUAL_LINE = re.compile(r"(?m)^(U0|U1|he|p|nuTilda)\s+initRes:\s*(\S+)")


def control_end_time(path):
    text = re.sub(r"/\*.*?\*/|//[^\n]*", "", Path(path).read_text(), flags=re.S)
    def scalar(name):
        match = re.search(r"\b" + name + r"\s+([-+0-9.eE]+)\s*;", text)
        if not match:
            raise ValueError(f"CL stopping requires a numeric {name} in {path}")
        value = float(match[1])
        if not math.isfinite(value):
            raise ValueError(f"Nonfinite {name} in {path}")
        return value
    end = scalar("endTime")
    if scalar("startTime") != 0 or scalar("deltaT") != 1 or end <= 0:
        raise ValueError("This steady CL stopping policy requires startTime=0, deltaT=1 and endTime>0")
    return end


ITERATION_CAP_RANGE = (1000, 20000)


def set_control_end_time(path, cap):
    """Rewrite the single ``endTime`` entry of a controlDict (recorded cap override).

    Used only by ``migration/launch_baseline_audit.sh`` for an explicit
    ``PRIMAL_ITERATION_CAP`` in a fresh snapshot. Returns (old, new) endTime.
    """
    cap_text = str(cap).strip()
    if not re.fullmatch(r"[1-9]\d*", cap_text) or not ITERATION_CAP_RANGE[0] <= int(cap_text) <= ITERATION_CAP_RANGE[1]:
        raise ValueError(f"PRIMAL_ITERATION_CAP must be an integer in {ITERATION_CAP_RANGE}; got {cap!r}")
    path = Path(path)
    old = control_end_time(path)
    text, count = re.subn(r"(?m)^(\s*endTime\s+)[-+0-9.eE]+(\s*;)", r"\g<1>" + cap_text + r"\g<2>", path.read_text())
    if count != 1:
        raise ValueError(f"Expected exactly one endTime entry in {path}; found {count}")
    path.write_text(text)
    return old, control_end_time(path)


def history_print_options(env):
    """Opt-in per-N-iteration primal printing; empty (DAFoam default) when off."""
    raw = env.get("PRIMAL_HISTORY_INTERVAL", "0").strip() or "0"
    try:
        interval = int(raw)
    except ValueError:
        raise ValueError("PRIMAL_HISTORY_INTERVAL must be a non-negative integer") from None
    if interval < 0:
        raise ValueError("PRIMAL_HISTORY_INTERVAL must be a non-negative integer")
    # printInterval governs the steady primal screen output (DASolver::isPrintTime);
    # printIntervalUnsteady is set too so unsteady solvers behave the same.
    return {"printInterval": interval, "printIntervalUnsteady": interval} if interval else {}


def _optional_limit(env, name):
    raw = env.get(name, "").strip().lower()
    if raw in ("", "0", "off", "none"):
        return None
    value = float(raw)
    if not math.isfinite(value) or value <= 0:
        raise ValueError(f"{name} must be a finite positive limit (or unset/off)")
    return value


def stopping_settings(task, env, end_time):
    mode = env.get("PRIMAL_MODE", "auto").strip().lower()
    if mode not in ("auto", "cold", "strict"):
        raise ValueError("PRIMAL_MODE must be auto, cold, or strict")
    name = env.get("PRIMAL_STOP_POLICY", "residual_or_cl").strip().lower()
    if name not in ("residual_or_cl", "residual", "legacy"):
        raise ValueError("PRIMAL_STOP_POLICY must be residual_or_cl, residual, or legacy")
    cold = task == "run_model" and mode != "strict"
    minimum = 1500 if cold else 25
    std, slope, fraction = -1.0, -1.0, 0.25
    rule = "none"
    if name == "residual_or_cl":
        std = float(env.get("PRIMAL_CL_STD_TOL", "1e-4"))
        slope = float(env.get("PRIMAL_CL_SLOPE_TOL", "1e-7"))
        fraction = float(env.get("PRIMAL_CL_WINDOW_FRACTION", "0.25"))
        minimum = max(minimum, int(env.get("PRIMAL_CL_MIN_ITERS", "100")))
        if any(not math.isfinite(v) or v <= 0 for v in (std, slope, fraction)) or fraction > 1:
            raise ValueError("CL tolerances must be finite and positive; window fraction must be <=1")
        if int(env.get("PRIMAL_CL_MIN_ITERS", "100")) < 1:
            raise ValueError("PRIMAL_CL_MIN_ITERS must be positive")
        minimum = max(minimum, math.ceil(8 / fraction))
        rule = env.get("PRIMAL_ANGLE_CHANGE_RULE", "residual").strip().lower()
        if rule not in ("residual", "none"):
            raise ValueError("PRIMAL_ANGLE_CHANGE_RULE must be residual or none")
    elif name == "legacy" and cold:
        std, slope = 2e-3, 1e-5
    # Must equal the primalMinResTol runScript.py passes to DAFoam (same variable),
    # otherwise every residual stop fails the tolerance-match check.
    residual_tolerance = float(env.get("PRIMAL_MIN_RES_TOL", "1.0e-7"))
    if not math.isfinite(residual_tolerance) or residual_tolerance <= 0:
        raise ValueError("PRIMAL_MIN_RES_TOL must be finite and positive")
    if not math.isfinite(end_time) or minimum >= end_time:
        raise ValueError("Primal minimum iterations must be below the finite iteration limit")
    # Optional floors a native CL stop must also meet, taken from the solver's
    # last printed statistics. Off by default: calibration showed that floors
    # miss slow drift, so the decided rule relies on the angle-change rule.
    co_requirements = {
        "continuity_max": _optional_limit(env, "PRIMAL_CL_CONTINUITY_MAX"),
        "field_residual_max": _optional_limit(env, "PRIMAL_CL_FIELD_RESIDUAL_MAX"),
        "applies_to": "native_cl_stops",
    }
    options = {
        "primalMinIters": minimum,
        "primalFuncStdTol": {"stdTol": std, "slopeTol": slope,
                             "funcNames": ["CL"], "nStepsFrac": fraction},
    }
    policy = {
        "schema_version": POLICY_SCHEMA_VERSION, "name": name, "cl_enabled": std > 0,
        "min_iterations": minimum, "end_time": end_time,
        "std_tolerance": std, "slope_tolerance_per_iteration": slope,
        "window_fraction": fraction, "minimum_window_samples": 8,
        "normalization": "abs(mean(CL))", "residual_tolerance": residual_tolerance,
        "cold_start": cold,
        # "residual": a transition solve (angle, operating input, mesh
        # coordinates, owner or unknown/unaccepted state) must end on the
        # residual criterion. "none": any enabled criterion may end it. The
        # historical key name is kept; transition_rule is the same value.
        "angle_change_rule": rule if std > 0 else "none",
        "transition_rule": rule if std > 0 else "none",
        "angle_input_name": "patchV", "angle_input_index": 1,
        "angle_tolerance_deg": 1e-6,
        # Informational since schema 3: a seed angle alone never makes a solve warm.
        "seed_angle_deg": None, "seed_angle_source": "not_evaluated",
        "seed_state": None,
        "max_invocations": max(1, math.ceil(end_time / (minimum + 1))),
        "iteration_budget": {
            "cumulative_cap": end_time, "per_invocation_cap": end_time,
            "eligible_if": "cumulative_iterations < cumulative_cap",
            "continuation_requires_remaining_above": minimum + 1,
            "exact_interruption_available": False,
            "max_overshoot": max(0.0, end_time - minimum - 2),
        },
        "co_requirements": co_requirements,
    }
    return options, policy


VECTOR = r"uniform\s*\(\s*([-+0-9.eE]+)\s+([-+0-9.eE]+)\s+([-+0-9.eE]+)\s*\)"


def seed_state_angle_deg(case_dir="0"):
    """Inlet angle of the seed U field (an unreadable seed is reported as None)."""
    import gzip
    folder = Path(case_dir)
    for name, opener in (("U", open), ("U.gz", gzip.open)):
        path = folder / name
        if not path.is_file():
            continue
        try:
            with opener(path, "rt", encoding="utf-8", errors="replace") as stream:
                text = stream.read()
        except OSError:
            return None, f"unreadable:{name}"
        for source, pattern in (("inletValue", r"\binletValue\s+" + VECTOR),
                                ("internalField", r"\binternalField\s+" + VECTOR)):
            matches = re.findall(pattern, text)
            if matches:
                ux, uy = float(matches[-1][0]), float(matches[-1][1])
                if math.isfinite(ux) and math.isfinite(uy) and (ux or uy):
                    return math.degrees(math.atan2(uy, ux)), f"{folder}/{name}:{source}"
        return None, f"no_uniform_vector:{name}"
    return None, "missing"


def policy_from_log(text):
    matches = re.findall(r"(?m)^" + re.escape(POLICY_PREFIX) + r"(.+)$", text)
    return json.loads(matches[-1]) if matches else None


def guard_from_log(text):
    matches = re.findall(r"(?m)^" + re.escape(GUARD_PREFIX) + r"(.+)$", text)
    return json.loads(matches[-1]) if matches else None


def _number(text):
    try:
        return float(str(text).rstrip(",;"))
    except (TypeError, ValueError):
        return float("nan")


def _finite_or_none(value):
    return value if isinstance(value, (int, float)) and math.isfinite(value) else None


def parse_stop_statistics(text, end_time, api_iteration=None):
    """Identify the criterion that ended one solvePrimal invocation.

    The native loop prints ``Time = t`` followed by ``Minimal residual ...`` or
    ``Functions max std ...`` exactly when a criterion ends it (residual is
    checked first), and prints nothing when it simply reaches endTime. Evidence
    that is absent, nonfinite or inconsistent with the API iteration yields
    ``criterion=None`` (never an assumption of convergence).
    """
    stats = {"criterion": None, "coincident_criterion": None, "iteration": None,
             "minimal_residual": None, "residual_tolerance": None,
             "relative_std": None, "std_tolerance": None,
             "relative_slope_per_iteration": None, "slope_tolerance": None,
             "continuity_error": None, "field_initial_residuals": {},
             "field_residual_max": None, "reason": None}
    api = float(api_iteration) if api_iteration is not None else float("nan")
    match = None
    for match in STOP_MARKER.finditer(text or ""):
        pass
    before = text[:match.start()] if match else (text or "")
    continuity = [abs(_number(v)) for v in CONTINUITY_LINE.findall(before)]
    if continuity and math.isfinite(continuity[-1]):
        stats["continuity_error"] = continuity[-1]
    fields = {}
    for name, value in FIELD_RESIDUAL_LINE.findall(before):
        fields[name] = abs(_number(value))
    stats["field_initial_residuals"] = {k: v for k, v in fields.items() if math.isfinite(v)}
    if fields and all(math.isfinite(v) for v in fields.values()):
        stats["field_residual_max"] = max(fields.values())
    cap = math.isfinite(api) and api >= end_time - 0.5
    if match is None:
        if cap:
            stats.update(criterion="iteration_cap", iteration=api)
        else:
            stats["reason"] = "no_final_statistics"
        return stats
    t = _number(match["t"])
    stats["iteration"] = t if math.isfinite(t) else None
    if match["res"] is not None:
        found, values = "residual", (match["res"], match["res_tol"])
        stats.update(minimal_residual=_finite_or_none(_number(values[0])),
                     residual_tolerance=_finite_or_none(_number(values[1])))
        sane = (stats["minimal_residual"] is not None and stats["residual_tolerance"] is not None
                and 0 <= stats["minimal_residual"] < stats["residual_tolerance"])
    else:
        found = "cl"
        stats.update(relative_std=_finite_or_none(_number(match["std"])),
                     std_tolerance=_finite_or_none(_number(match["std_tol"])),
                     relative_slope_per_iteration=_finite_or_none(abs(_number(match["slope"]))),
                     slope_tolerance=_finite_or_none(_number(match["slope_tol"])))
        sane = (None not in (stats["relative_std"], stats["std_tolerance"],
                             stats["relative_slope_per_iteration"], stats["slope_tolerance"])
                and 0 <= stats["relative_std"] < stats["std_tolerance"]
                and 0 <= stats["relative_slope_per_iteration"] < stats["slope_tolerance"])
    if not sane or stats["iteration"] is None:
        stats["reason"] = "nonfinite_or_inconsistent_statistics"
        return stats
    if math.isfinite(api) and abs(stats["iteration"] - api) > 0.5:
        stats["reason"] = "statistics_do_not_match_solver_iteration"
        return stats
    if stats["iteration"] >= end_time - 0.5:
        # The force-enabled checkPrimalFailure accepts endTime unconditionally;
        # a criterion that coincides with the cap is conservatively a cap stop.
        stats.update(criterion="iteration_cap", coincident_criterion=found)
        return stats
    stats["criterion"] = found
    return stats


def evaluate_co_requirements(policy, stats, enforced):
    """Per-scenario co-requirement report; unverifiable required floors fail."""
    cfg = (policy or {}).get("co_requirements") or {}
    report = {}
    for key, limit, value in (
            ("continuity", cfg.get("continuity_max"), stats.get("continuity_error")),
            ("field_residual", cfg.get("field_residual_max"), stats.get("field_residual_max"))):
        if limit is None:
            status = "not_required"
        elif value is None or not math.isfinite(value):
            status = "not_checked"
        else:
            status = "passed" if value <= limit else "failed"
        report[key] = {"limit": limit, "value": _finite_or_none(value), "status": status,
                       "enforced": bool(enforced and limit is not None)}
    report["satisfied"] = all(v["status"] in ("not_required", "passed")
                              for v in report.values() if isinstance(v, dict))
    return report


def native_cl_stop(text, policy):
    """Recognize a native CL stop only with explicit policy and complete evidence."""
    if not policy or not policy.get("cl_enabled"):
        return None
    matches = list(NATIVE_STOP.finditer(text))
    if not matches:
        return None
    match = matches[-1]
    try:
        std, std_tol, slope, slope_tol = map(float, match.groups())
        iterations = re.findall(r"(?m)^Time =\s*([-+0-9.eE]+)\s*$", text[:match.start()])
        iteration = float(iterations[-1]) if iterations else float("nan")
        guard = guard_from_log(text)
        accepted = guard["accepted"] if guard else False
        # A runtime record that names the terminating criterion is authoritative:
        # an earlier CL stop that the boundary continued past is not the stop.
        if guard and guard.get("criterion") not in (None, "cl"):
            return None
        numbers = (std, std_tol, slope, slope_tol, iteration)
        if not (accepted and all(math.isfinite(v) for v in numbers)
                and 0 <= std < std_tol and 0 <= slope < slope_tol
                and math.isclose(std_tol, policy["std_tolerance"], rel_tol=1e-6)
                and math.isclose(slope_tol, policy["slope_tolerance_per_iteration"], rel_tol=1e-6)
                and policy["min_iterations"] < iteration < policy["end_time"]):
            return None
    except (ValueError, KeyError, TypeError):
        return None
    return {"method": "native_cl_std_slope", "relative_std": std,
            "relative_slope_per_iteration": slope, "iteration": iteration,
            "window_fraction": policy["window_fraction"],
            "normalization": "abs(mean(CL))"}


def scenario_convergence_basis(bases):
    """Combine per-scenario terminating criteria into the report-level basis."""
    bases = list(bases)
    if not bases or any(b not in ("residual", "cl_only") for b in bases):
        return None
    if all(b == "residual" for b in bases):
        return "residual"
    if all(b == "cl_only" for b in bases):
        return "cl_only"
    return "mixed_residual_cl"


class NullCapture:
    """Capture stand-in for ranks that print nothing (and for unit tests)."""
    text = ""

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class StdoutTee:
    """Tee file descriptor 1 through ``tee`` and keep the tail of the output.

    The native solver writes with C++ ``Info`` straight to descriptor 1 while
    holding the GIL, so a Python reader thread could deadlock it; an external
    ``tee`` keeps the log live for operators and leaves the text to parse.
    """
    TAIL_BYTES = 1 << 20

    def __init__(self):
        self.text = ""

    @staticmethod
    def _flush():
        for stream in (sys.stdout, sys.stderr):
            with contextlib.suppress(Exception):
                stream.flush()
        with contextlib.suppress(Exception):
            import ctypes
            ctypes.CDLL(None).fflush(None)

    def __enter__(self):
        tee = shutil.which("tee")
        if tee is None:
            raise RuntimeError("The coreutils 'tee' program is required to read the solver's "
                               "final statistics; install it in the solver image or set "
                               "PRIMAL_STOP_POLICY=residual")
        self._flush()
        self._saved = os.dup(1)
        handle = tempfile.NamedTemporaryFile(prefix="primal_stdout_", delete=False)
        handle.close()
        self._path = handle.name
        self._proc = subprocess.Popen([tee, self._path], stdin=subprocess.PIPE, stdout=self._saved)
        os.dup2(self._proc.stdin.fileno(), 1)
        return self

    def __exit__(self, *exc):
        try:
            self._flush()
        finally:
            os.dup2(self._saved, 1)
            os.close(self._saved)
            self._proc.stdin.close()
            self._proc.wait(timeout=60)
        try:
            with open(self._path, "rb") as stream:
                stream.seek(0, os.SEEK_END)
                stream.seek(max(0, stream.tell() - self.TAIL_BYTES))
                self.text = stream.read().decode("utf-8", errors="replace")
        finally:
            with contextlib.suppress(OSError):
                os.unlink(self._path)
        return False


# -- solve-state identity ----------------------------------------------------------
def array_digest(values):
    """SHA-256 of a float array's bytes (rank-local; e.g. volume coordinates)."""
    try:
        import numpy
        data = numpy.ascontiguousarray(numpy.asarray(values, dtype=float)).tobytes()
    except ImportError:
        data = json.dumps([float(v) for v in values]).encode()
    return hashlib.sha256(data).hexdigest()


def combine_rank_digests(digests):
    """Rank-ordered global digest; any unknown rank makes the whole unknown."""
    digests = list(digests)
    if not digests or any(not isinstance(d, str) for d in digests):
        return None
    return hashlib.sha256(json.dumps({"ranks": len(digests), "digests": digests}).encode()).hexdigest()


def _file_digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def field_hashes(fields_dir):
    """SHA-256 of every file under a time directory, keyed by relative path."""
    folder = Path(fields_dir)
    if not folder.is_dir():
        return None
    return {str(item.relative_to(folder)): _file_digest(item)
            for item in sorted(folder.rglob("*")) if item.is_file()}


def mesh_identity(mesh_dir):
    """Separate point-coordinate and connectivity digests of a polyMesh."""
    folder = Path(mesh_dir)
    if not folder.is_dir():
        return None
    points, connectivity = hashlib.sha256(), hashlib.sha256()
    found_points = False
    for item in sorted(folder.rglob("*")):
        if not item.is_file():
            continue
        name = str(item.relative_to(folder))
        target = points if name in ("points", "points.gz") else connectivity
        found_points |= target is points
        target.update(name.encode() + b"\0" + item.read_bytes())
    return {"points_sha256": points.hexdigest() if found_points else None,
            "connectivity_sha256": connectivity.hexdigest()}


def solve_state(*, origin, accepted, owner=None, angle_deg=None, operating=None,
                coords_digest=None, criterion=None, solve_index=None, unknown_reasons=()):
    """The context of the flow state a solver holds (JSON-serializable)."""
    return {"schema_version": STATE_SCHEMA_VERSION, "origin": origin, "accepted": accepted,
            "owner": owner, "angle_deg": angle_deg, "operating": operating,
            "coords_digest": coords_digest, "criterion": criterion,
            "solve_index": solve_index, "unknown_reasons": list(unknown_reasons)}


def _atomic_write_json(path, payload):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(payload, indent=2, allow_nan=False) + "\n")
    os.replace(temporary, path)


def state_provenance(task, state, solves):
    return {"schema_version": STATE_SCHEMA_VERSION, "kind": PROVENANCE_KIND,
            "policy_schema_version": POLICY_SCHEMA_VERSION, "task": task,
            "solves": solves, "state": state,
            "written_at": datetime.now(timezone.utc).isoformat()}


def bind_seed_certificate(provenance_path, state_dir, output, *, require_owner=None,
                          require_task=None):
    """Bind the last accepted solve of a finished run to its archived fields.

    ``state_dir`` holds ``polyMesh`` and ``0`` exactly as a later run restores
    them. The certificate records their SHA-256 so that a later process can
    prove it was seeded from this state; mapFields or any other restoration
    changes the hashes and leaves the seed uncertified (a transition).
    """
    provenance_path, state_dir = Path(provenance_path), Path(state_dir)
    provenance_bytes = provenance_path.read_bytes()
    provenance = json.loads(provenance_bytes)
    state = provenance.get("state") if isinstance(provenance, dict) else None
    problems = []
    if provenance.get("kind") != PROVENANCE_KIND or provenance.get("schema_version") != STATE_SCHEMA_VERSION:
        problems.append("unknown_provenance_schema")
    if not isinstance(state, dict) or state.get("accepted") is not True:
        problems.append("state_not_accepted")
    else:
        if state.get("criterion") not in ("residual", "cl"):
            problems.append("criterion_not_established")
        for key in ("owner", "coords_digest"):
            if not isinstance(state.get(key), str):
                problems.append(f"{key}_unknown")
        if not isinstance(state.get("angle_deg"), (int, float)):
            problems.append("angle_unknown")
        if require_owner is not None and state.get("owner") != require_owner:
            problems.append("owner_mismatch")
    if require_task is not None and provenance.get("task") != require_task:
        problems.append("task_mismatch")
    fields = field_hashes(state_dir / "0")
    mesh = mesh_identity(state_dir / "polyMesh")
    if not fields:
        problems.append("fields_missing")
    if not mesh or mesh["points_sha256"] is None:
        problems.append("mesh_missing")
    if problems:
        raise ValueError("Cannot certify primal seed state: " + ", ".join(problems))
    certificate = {"schema_version": STATE_SCHEMA_VERSION, "kind": CERTIFICATE_KIND,
                   "state": state, "task": provenance.get("task"),
                   "provenance_sha256": hashlib.sha256(provenance_bytes).hexdigest(),
                   "fields": fields, "mesh": mesh,
                   "created_at": datetime.now(timezone.utc).isoformat()}
    _atomic_write_json(output, certificate)
    return certificate


def load_seed_state(case_dir=".", certificate=None):
    """Classify the seed the solver starts from (root ``0`` and ``constant/polyMesh``).

    Only a certificate whose field and mesh hashes match exactly yields a known,
    accepted seed state. Everything else (no certificate, mapFields, another
    restoration, remesh) is an uncertified seed that requires residual convergence.
    """
    case = Path(case_dir)
    path = Path(certificate) if certificate else case / DEFAULT_SEED_CERTIFICATE
    report = {"schema_version": STATE_SCHEMA_VERSION, "certificate_path": str(path),
              "certificate_sha256": None, "source": "uncertified", "reasons": [], "state": None}
    reasons = report["reasons"]
    data = None
    if not path.is_file():
        reasons.append("no_certificate")
    else:
        try:
            report["certificate_sha256"] = _file_digest(path)
            data = json.loads(path.read_text())
            if data.get("kind") != CERTIFICATE_KIND or data.get("schema_version") != STATE_SCHEMA_VERSION:
                reasons.append("unknown_certificate_schema")
                data = None
        except (OSError, ValueError, AttributeError):
            reasons.append("unreadable_certificate")
            data = None
    if data is not None:
        mesh = mesh_identity(case / "constant/polyMesh") or {}
        recorded = data.get("mesh") or {}
        if mesh.get("connectivity_sha256") != recorded.get("connectivity_sha256"):
            reasons.append("seed_mesh_connectivity_changed")
        if mesh.get("points_sha256") != recorded.get("points_sha256"):
            reasons.append("seed_mesh_coordinates_changed")
        if field_hashes(case / "0") != data.get("fields"):
            reasons.append("seed_fields_changed")
        state = data.get("state") or {}
        if state.get("accepted") is not True:
            reasons.append("certified_state_not_accepted")
        if not reasons:
            report["source"] = "certified"
            report["state"] = solve_state(
                origin="certified_seed", accepted=True, owner=state.get("owner"),
                angle_deg=state.get("angle_deg"), operating=state.get("operating"),
                coords_digest=state.get("coords_digest"), criterion=state.get("criterion"))
            return report
        report["source"] = "certificate_rejected"
    report["state"] = solve_state(origin="uncertified_seed", accepted=None,
                                  unknown_reasons=["seed_uncertified", *reasons])
    return report


def scenario_owner_from_stack(max_depth=64):
    """Scenario owning the current solve: first path segment of the calling
    OpenMDAO system (MPhys ``solve_nonlinear``); None when not identifiable."""
    frame = sys._getframe(1)
    for _ in range(max_depth):
        if frame is None:
            break
        candidate = frame.f_locals.get("self")
        path = getattr(candidate, "pathname", None)
        if isinstance(path, str) and path:
            return path.split(".", 1)[0]
        frame = frame.f_back
    return None


def assess_transition(policy, state, request):
    """Decide whether a solve may end on CL (pure; identical on every rank).

    ``state`` is the context of the fields the solver holds; ``request`` holds
    the requested ``owner``, ``angle_deg``, ``operating`` inputs and global
    ``coords_digest`` plus ``fields_replaced`` (an unidentified field write).
    """
    reasons = []
    if not state:
        reasons.append("state_unknown")
    else:
        if state.get("accepted") is None:
            reasons.extend(r for r in (state.get("unknown_reasons") or ["state_unknown"])
                           if r not in reasons)
            if "state_unknown" not in reasons and "seed_uncertified" not in reasons:
                reasons.append("state_unknown")
        elif state.get("accepted") is not True:
            reasons.append("predecessor_not_accepted")
    state = state or {}
    requested_angle, state_angle = request.get("angle_deg"), state.get("angle_deg")
    tolerance = policy.get("angle_tolerance_deg", 1e-6)
    if requested_angle is None or state_angle is None:
        reasons.append("angle_unknown")
        angle_differs = True
    else:
        angle_differs = abs(requested_angle - state_angle) > tolerance
        if angle_differs:
            reasons.append("angle_changed")
    if request.get("operating") is None or state.get("operating") is None:
        reasons.append("operating_condition_unknown")
    elif request["operating"] != state["operating"]:
        reasons.append("operating_condition_changed")
    if request.get("coords_digest") is None or state.get("coords_digest") is None:
        reasons.append("mesh_coordinates_unknown")
    elif request["coords_digest"] != state["coords_digest"]:
        reasons.append("mesh_coordinates_changed")
    if request.get("owner") is None or state.get("owner") is None:
        reasons.append("owner_unknown")
    elif request["owner"] != state["owner"]:
        reasons.append("scenario_owner_changed")
    if request.get("fields_replaced"):
        reasons.append("fields_replaced")
    rule = policy.get("transition_rule", policy.get("angle_change_rule", "none"))
    required = rule == "residual" and bool(reasons)
    return {"schema_version": STATE_SCHEMA_VERSION, "rule": rule,
            "residual_required": required, "reasons": reasons,
            "requested": {k: request.get(k) for k in ("owner", "angle_deg", "operating", "coords_digest")},
            "state": {k: state.get(k) for k in ("origin", "accepted", "owner", "angle_deg",
                                                 "coords_digest", "criterion", "solve_index")},
            "angle_differs": bool(angle_differs)}


class PrimalStoppingBoundary:
    """Wrap solvePrimal; observe (never alter) the inputs and state transfers.

    Per solve it (1) establishes from explicit state context whether the solve
    is a transition, (2) parses the solver's final statistics to learn which
    criterion ended the loop, (3) continues CL stops on transition solves while
    an in-budget residual stop remains possible, (4) enforces optional
    co-requirements on native CL stops and (5) rejects iteration-cap,
    over-budget and unverifiable stops. Decisions are made from collectively
    gathered inputs and broadcast from rank 0 (the only rank that prints), so
    every rank takes the same collective path.
    """

    def __init__(self, wrapped, policy, reporter=None, *, comm=None, capture=None,
                 seed_state=None, owner_resolver=None, state_reporter=None):
        self._wrapped = wrapped
        self._policy = policy
        self._reporter = reporter
        self._comm = comm
        self._capture = capture or NullCapture
        self._owner_resolver = owner_resolver
        self._state_reporter = state_reporter
        self._operating = {}
        self._local_coords = None
        # Rank-local identity of the fields in memory: a key into _states.
        self._states = {"seed": seed_state or solve_state(
            origin="uncertified_seed", accepted=None, unknown_reasons=["seed_uncertified"])}
        self._local_key = "seed"
        self._field_keys = {}
        self._solves = 0

    def __getattr__(self, name):
        attribute = getattr(self._wrapped, name)
        if name in STATE_MUTATING_CALLS and callable(attribute):
            def call(*args, **kwargs):
                self._local_key = "replaced:" + name
                if name == "readMeshPoints":
                    self._local_coords = None
                return attribute(*args, **kwargs)
            return call
        return attribute

    # -- observed transfers ---------------------------------------------------
    def setSolverInput(self, *args, **kwargs):
        # Observe the requested inputs, then forward the call unchanged.
        try:
            name, kind, values = args[0], args[1], args[3]
            if kind == "volCoord":
                self._local_coords = array_digest(values)
            else:
                numbers = [float(v) for v in values]
                self._operating[name] = numbers if all(math.isfinite(v) for v in numbers) else None
        except (IndexError, TypeError, ValueError):
            if args and isinstance(args[0], str):
                self._operating[args[0]] = None
            else:
                self._operating["<unparsed>"] = None
        return self._wrapped.setSolverInput(*args, **kwargs)

    def getOFFields(self, states, *args, **kwargs):
        result = self._wrapped.getOFFields(states, *args, **kwargs)
        with contextlib.suppress(TypeError, ValueError):
            self._field_keys[array_digest(states)] = self._local_key
        return result

    def updateOFFields(self, states, *args, **kwargs):
        try:
            digest = array_digest(states)
        except (TypeError, ValueError):
            digest = None
        # Fields read back from a known state restore that state's context
        # (mphys setStates/linearize); anything else is an unidentified state.
        self._local_key = self._field_keys.get(digest, "replaced:updateOFFields")
        return self._wrapped.updateOFFields(states, *args, **kwargs)

    def updateOFMesh(self, coords, *args, **kwargs):
        try:
            self._local_coords = array_digest(coords)
        except (TypeError, ValueError):
            self._local_coords = None
        return self._wrapped.updateOFMesh(coords, *args, **kwargs)

    # -- helpers ---------------------------------------------------------------
    @property
    def _parallel(self):
        return self._comm is not None and getattr(self._comm, "size", 1) > 1

    def _requested_angle(self):
        values = self._operating.get(self._policy.get("angle_input_name", "patchV"))
        try:
            return values[self._policy.get("angle_input_index", 1)]
        except (IndexError, TypeError):
            return None

    def _assess(self):
        owner = None
        if self._owner_resolver is not None:
            with contextlib.suppress(Exception):
                owner = self._owner_resolver()
        local = (self._local_coords, self._local_key, owner)
        gathered = self._comm.allgather(local) if self._parallel else [local]
        keys = {item[1] for item in gathered}
        owners = {item[2] for item in gathered}
        key = keys.pop() if len(keys) == 1 else None
        state = self._states.get(key) if key and not key.startswith("replaced:") else None
        # The angle is compared with its tolerance; every other operating
        # input (inlet speed, any further solver input) must match exactly.
        operating = {k: (None if v is None else list(v)) for k, v in sorted(self._operating.items())}
        if any(v is None for v in operating.values()):
            operating = None
        else:
            with contextlib.suppress(KeyError, IndexError):
                operating[self._policy.get("angle_input_name", "patchV")][
                    self._policy.get("angle_input_index", 1)] = "angle"
        request = {"owner": owners.pop() if len(owners) == 1 else None,
                   "angle_deg": self._requested_angle(), "operating": operating,
                   "coords_digest": combine_rank_digests(item[0] for item in gathered),
                   "fields_replaced": key is None or key.startswith("replaced:")}
        assessment = assess_transition(self._policy, state, request)
        if self._parallel:
            # Every rank computed the same decision from gathered inputs; the
            # root's copy is broadcast so the collective path cannot diverge.
            assessment = self._comm.bcast(assessment, root=0)
        return assessment

    def _statistics(self, text, iteration):
        stats = None
        if self._comm is None or self._comm.rank == 0:
            stats = parse_stop_statistics(text, self._policy["end_time"], iteration)
        if self._parallel:
            stats = self._comm.bcast(stats, root=0)
        return stats

    def _tolerances_match(self, criterion, stats):
        # The criterion must have fired against the policy's own tolerances.
        policy = self._policy
        if criterion == "residual":
            pairs = ((stats["residual_tolerance"], policy["residual_tolerance"]),)
        else:
            pairs = ((stats["std_tolerance"], policy["std_tolerance"]),
                     (stats["slope_tolerance"], policy["slope_tolerance_per_iteration"]))
        return all(found is not None and math.isclose(found, wanted, rel_tol=1e-6)
                   for found, wanted in pairs)

    def _remove_solution_dir(self, iteration):
        # Mirror pyDAFoam.deletePrevPrimalSolTime so a superseded intermediate
        # time directory cannot be promoted later as "the latest solution".
        rank = self._comm.rank if self._parallel else 0
        name = f"processor{rank}/{iteration:g}" if self._parallel else f"{iteration:g}"
        path = Path.cwd() / name
        if path.is_dir():
            shutil.rmtree(path)

    def solvePrimal(self, *args, **kwargs):
        policy = self._policy
        transition = self._assess()
        residual_required = transition["residual_required"]
        cap = float((policy.get("iteration_budget") or {}).get("cumulative_cap", policy["end_time"]))
        log, cumulative, refused = [], 0.0, False
        while True:
            with self._capture() as capture:
                status = self._wrapped.solvePrimal(*args, **kwargs)
            iteration = float(self._wrapped.getPrevPrimalSolTime()) if status == 0 else float("nan")
            cl = float(self._wrapped.getTimeOpFuncVal("CL")) if status == 0 else float("nan")
            stats = (self._statistics(getattr(capture, "text", ""), iteration)
                     or parse_stop_statistics("", policy["end_time"], iteration))
            valid = status == 0 and math.isfinite(iteration) and math.isfinite(cl)
            criterion = stats["criterion"] if valid else None
            if valid:
                cumulative += iteration
            log.append({"iteration": _finite_or_none(iteration), "criterion": criterion,
                        "coincident_criterion": stats["coincident_criterion"]})
            reason, again, fired = None, False, False
            if status != 0:
                reason = "native_failure"
            elif not valid:
                reason = "nonfinite_state"
            elif criterion == "iteration_cap" or iteration >= policy["end_time"]:
                # Native loop exits only on residual/CL convergence or endTime; the
                # force-enabled checkPrimalFailure returns zero even at endTime.
                criterion, reason = "iteration_cap", "iteration_cap"
            elif iteration <= policy["min_iterations"]:
                reason = "premature_exit"
            elif criterion is None:
                reason = stats["reason"] or "criterion_not_established"
            elif not self._tolerances_match(criterion, stats):
                reason = "statistics_tolerance_mismatch"
            else:
                fired = True
                if criterion == "cl" and residual_required:
                    # Continue only while an in-budget residual stop is possible:
                    # a re-invocation cannot stop before min_iterations + 1.
                    again = (len(log) < policy.get("max_invocations", 1)
                             and cumulative + policy["min_iterations"] + 1 < cap)
                    refused = not again
                    reason = None if again else "transition_requires_residual"
                elif cumulative >= cap:
                    reason = "iteration_budget_exceeded"
            if again:
                if self._reporter:
                    print(CONTINUE_PREFIX + json.dumps(
                        {"invocation": len(log), "iteration": iteration, "cumulative_iterations": cumulative,
                         "remaining_budget": cap - cumulative,
                         "reason": "cl_stop_on_transition_solve"}, allow_nan=False), flush=True)
                self._remove_solution_dir(iteration)
                continue
            enforced = criterion == "cl" and not residual_required
            co = evaluate_co_requirements(policy, stats, enforced)
            if reason is None and enforced and not co["satisfied"]:
                reason = "co_requirement_failed"
            break
        accepted = reason is None
        rule_applied = "residual_required" if residual_required else "cl_allowed"
        angle = {"requested_deg": transition["requested"]["angle_deg"],
                 "state_deg": transition["state"]["angle_deg"],
                 "state_angle_known": transition["state"]["angle_deg"] is not None,
                 "differs": transition["angle_differs"],
                 "rule": transition["rule"], "rule_applied": rule_applied}
        basis = ({"residual": "residual", "cl": "cl_only"}.get(criterion) if accepted else
                 "over_budget" if reason == "iteration_budget_exceeded" else "not_converged")
        record = {"schema_version": POLICY_SCHEMA_VERSION, "accepted": accepted,
                  "iteration": _finite_or_none(iteration),
                  "cumulative_iterations": _finite_or_none(cumulative) if cumulative else None,
                  "invocations": len(log), "invocation_log": log,
                  "CL": _finite_or_none(cl), "native_exit_status": int(status),
                  "stop_policy": policy["name"],
                  "criterion": criterion if criterion in CRITERIA else None,
                  "basis": basis, "rejection_reason": reason,
                  "solver_convergence": {"criterion": criterion if fired else None,
                                         "converged": fired,
                                         "residual_converged": fired and criterion == "residual"},
                  "budget": {"cumulative_cap": cap, "cumulative_iterations": cumulative,
                             "remaining": cap - cumulative, "eligible": cumulative < cap,
                             "overshoot": max(0.0, cumulative - cap),
                             "continuations": len(log) - 1, "continuation_refused": refused,
                             "exact_interruption_available": False},
                  "angle_change": angle, "transition": transition,
                  "co_requirements": co,
                  "final_statistics": {k: _finite_or_none(v) if not isinstance(v, (dict, str, type(None))) else v
                                       for k, v in stats.items()
                                       if k != "reason"}}
        if self._reporter:
            self._reporter(record)
        # The fields now belong to this solve. Only an accepted solve defines a
        # usable state; any other outcome leaves an unconverged state that the
        # next solve must treat as a transition.
        self._solves += 1
        key = f"solve:{self._solves}"
        requested = transition["requested"]
        if accepted:
            state = solve_state(origin="solve", accepted=True, owner=requested["owner"],
                                angle_deg=requested["angle_deg"], operating=requested["operating"],
                                coords_digest=requested["coords_digest"], criterion=criterion,
                                solve_index=self._solves)
        else:
            state = solve_state(origin="failed_solve" if status != 0 else "rejected_solve",
                                accepted=False, owner=requested["owner"], criterion=criterion,
                                solve_index=self._solves)
        self._states[key] = state
        self._local_key = key
        if self._state_reporter:
            self._state_reporter(state, self._solves)
        return status if accepted or status != 0 else 1


def main(argv=None):
    parser = argparse.ArgumentParser(description="Primal stopping state tools")
    commands = parser.add_subparsers(dest="command", required=True)
    bind = commands.add_parser("bind-seed-certificate",
                               help="certify an archived polyMesh/0 state from a finished run")
    bind.add_argument("--provenance", default=DEFAULT_STATE_PROVENANCE)
    bind.add_argument("--state-dir", required=True)
    bind.add_argument("--output", required=True)
    bind.add_argument("--require-owner")
    bind.add_argument("--require-task")
    check = commands.add_parser("seed-state", help="classify the seed of a case directory")
    check.add_argument("--case-dir", default=".")
    check.add_argument("--certificate")
    args = parser.parse_args(argv)
    try:
        if args.command == "bind-seed-certificate":
            result = bind_seed_certificate(args.provenance, args.state_dir, args.output,
                                           require_owner=args.require_owner, require_task=args.require_task)
            summary = {"certified": True, "output": args.output, "state": result["state"]}
        else:
            summary = load_seed_state(args.case_dir, args.certificate)
    except (OSError, ValueError) as error:
        print(json.dumps({"certified": False, "error": str(error)}))
        return 1
    print(json.dumps(summary, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
