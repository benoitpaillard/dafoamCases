#!/usr/bin/env python3
"""Small Python steps of the remesh-validation and joint-optimization workflows.

robust_validation_workflow.sh and iterative_joint_workflow.sh call these
through their ``workflow_step`` helper::

    PYTHONPATH="$case_dir/post" python -m workflow_steps STEP ARG...

Each step was a ``python - ARG... <<'PY'`` heredoc until task 4.3 and keeps
that heredoc's code, positional string arguments, stdout, files and exit
status byte for byte (``post/test_workflow_steps.py``).  Arguments stay
strings and are converted inside each step exactly as the heredoc did.  A
step returns ``None`` (exit 0) or an explicit exit status;
``raise SystemExit(message)`` still prints the message and exits 1.
"""

from __future__ import annotations

import json
import math
import os
import sys
from pathlib import Path


# -- input controls (validated before any CFD starts) ---------------------

def check_validation_controls(gain, fraction, max_turn, fairness_ratio, capture_cl, capture_angle):
    """robust_validation_workflow.sh: recovery/probe/fairness/capture controls."""
    gain, fraction, max_turn, fairness_ratio, capture_cl, capture_angle = map(
        float, (gain, fraction, max_turn, fairness_ratio, capture_cl, capture_angle))
    if not math.isfinite(gain) or gain < 0.0:
        raise SystemExit("VALIDATION_RECOVERY_GAIN must be finite and nonnegative")
    if not math.isfinite(fraction) or not 0.0 < fraction <= 1.0:
        raise SystemExit("VALIDATION_SYMMETRIC_PROBE_MAX_FRACTION must be in (0, 1]")
    if not math.isfinite(max_turn) or max_turn <= 0.0:
        raise SystemExit("PROFILE_MAX_TURN_DEG must be finite and positive")
    if not math.isfinite(fairness_ratio) or fairness_ratio <= 1.0:
        raise SystemExit("PROFILE_MAX_CURVATURE_VARIATION_RATIO must be finite and greater than one")
    if not math.isfinite(capture_cl) or capture_cl <= 0.0:
        raise SystemExit("PRIMARY_CAPTURE_CL_TOLERANCE must be finite and positive")
    if not math.isfinite(capture_angle) or capture_angle <= 0.0:
        raise SystemExit("PRIMARY_CAPTURE_ANGLE_TOLERANCE_DEG must be finite and positive")


def check_fairness_controls(limit, boundary):
    """iterative_joint_workflow.sh: cumulative fairness limit and boundary fraction."""
    limit, boundary = map(float, (limit, boundary))
    if not math.isfinite(limit) or limit <= 1.0:
        raise SystemExit("PROFILE_MAX_CURVATURE_VARIATION_RATIO must be finite and greater than one")
    if not math.isfinite(boundary) or not 0.0 < boundary <= 1.0:
        raise SystemExit("FAIRNESS_BOUNDARY_FRACTION must be in (0, 1]")


def check_trust_controls(*arguments):
    """iterative_joint_workflow.sh: five (initial, minimum, maximum) trust windows,
    shrink/expand factors and accept/expand agreement ratios (19 values)."""
    values = list(map(float, arguments))
    for offset, name in ((0, "main"), (3, "flap"), (6, "AOA"), (9, "rotation"), (12, "translation")):
        current, minimum, maximum = values[offset:offset + 3]
        if not all(map(math.isfinite, (current, minimum, maximum))) or not 0 < minimum <= current <= maximum:
            raise SystemExit(f"Invalid {name} trust window: require 0 < minimum <= initial <= maximum")
    shrink, expand, accept_ratio, expand_ratio = values[15:]
    if not 0 < shrink < 1 or expand <= 1:
        raise SystemExit("Trust shrink/expand factors must satisfy 0 < shrink < 1 < expand")
    if not 0 <= accept_ratio <= expand_ratio:
        raise SystemExit("Trust agreement ratios must satisfy 0 <= accept <= expand")


def check_mesh_violation_limit(limit):
    """iterative_joint_workflow.sh: relative mesh-violation limit."""
    limit = float(limit)
    if not math.isfinite(limit) or limit < 0.0:
        raise SystemExit("MESH_VIOLATION_RELATIVE_LIMIT must be finite and non-negative")


# -- restartable baseline cache (robust_validation_workflow.sh) ------------

def baseline_cache_dir(case_dir, report_path):
    """Print the selected candidate of a restartable validated report, if it exists."""
    root = Path(case_dir)
    try:
        report = json.load(open(report_path))
        selected = Path(report["selected_candidate_dir"])
        if not selected.is_absolute():
            selected = root / selected
        if report.get("restartable", False) and selected.is_dir():
            print(selected)
    except (OSError, KeyError, TypeError, json.JSONDecodeError):
        pass


def baseline_cache_decision(source_dir, shape_base, active_mesh, baseline_result,
                            cl_tolerance, mesh_backend):
    """Print the compact cache decision; exit 0 only when the cache is eligible."""
    import validation_recovery

    # ACCEPTANCE_CERTIFICATE_POLICY=required (set by robust_validation_workflow.sh)
    # qualifies the cache by its acceptance certificate in the working case;
    # unset, the decision and its keys are the legacy ones.
    required = os.environ.get("ACCEPTANCE_CERTIFICATE_POLICY") == "required"
    decision = validation_recovery.baseline_cache_decision(
        source_dir, shape_base, active_mesh, baseline_result, cl_tolerance, mesh_backend,
        active_case_dir=Path.cwd() if required else None)
    print(json.dumps(decision, separators=(",", ":")))
    return 0 if decision["eligible"] else 1


def mark_reused_baseline(path, source, optimizer_cl, decision_json):
    """Annotate a copied cache validation report as the reused baseline."""
    report = json.load(open(path))
    report["candidate_iteration"] = "base"
    report["optimizer_cl"] = float(optimizer_cl)
    report["baseline_cache"] = {
        "reused": True,
        "source_candidate_dir": source,
        "policy": (
            "byte-identical CAD/FFD and strict objective adjoint on the proven "
            "target backend; predicted and actual gains use their own mesh baselines"
        ),
        "decision": json.loads(decision_json),
    }
    report.pop("selected_candidate_dir", None)
    open(path, "w").write(json.dumps(report, indent=2) + "\n")


# -- candidate validation records (robust_validation_workflow.sh) ---------

def record_primary_exit_status(path, status):
    """Add the run_primary MPI status to primary_capture.json (both workflows)."""
    status = int(status)
    report = json.load(open(path))
    report["mpi_exit_status"] = status
    report["recovered_after_nonzero_exit"] = status != 0
    open(path, "w").write(json.dumps(report, indent=2) + "\n")


def record_mesh_provenance(candidate_dir, mesh_backend):
    """Write mesh_provenance.json; fail unless the archived mesh proves the backend."""
    import validation_recovery

    validation_recovery.record_mesh_provenance(candidate_dir, mesh_backend)


def write_premesh_rejection(regularity_path, output_path, iteration, optimizer_cl):
    """validation.json for a candidate rejected by CAD slope/curvature fairness."""
    from validation_recovery import premesh_rejection_report

    regularity = json.load(open(regularity_path))
    report = premesh_rejection_report(regularity, iteration, optimizer_cl)
    open(output_path, "w").write(json.dumps(report, indent=2) + "\n")


def write_mesh_rejection(path, iteration, optimizer_cl):
    """validation.json for a candidate whose fresh mesh failed generation or quality."""
    try:
        iteration_value = int(iteration)
    except ValueError:
        iteration_value = iteration
    report = {
        "validated": False,
        "restartable": False,
        "validated_cl": None,
        "candidate_iteration": iteration_value,
        "optimizer_cl": float(optimizer_cl),
        "rejection_stage": "fresh_mesh_generation",
        "failure_reason": "body-fitted topology or mesh-quality gate failed",
    }
    open(path, "w", encoding="utf-8").write(json.dumps(report, indent=2) + "\n")


def strict_retryable(path):
    """Print 1 when the strict solve left finite CL and CD (another block may help)."""
    state = json.load(open(path)).get("strict_residual") or {}
    values = [state.get("CL"), state.get("CD")]
    print(int(all(value is not None and math.isfinite(float(value)) for value in values)))


def mark_screening_passed(path):
    """Record a passed screen; screening ranks but never promotes a candidate."""
    report = json.load(open(path))
    report["validation_tier"] = "screening"
    report["screening_passed"] = True
    report["screening_cl"] = report.get("validated_cl")
    report["restartable"] = False
    # Screening ranks candidates but never promotes one into the next cycle.
    report["validated"] = False
    report["validated_cl"] = None
    open(path, "w").write(json.dumps(report, indent=2) + "\n")


def cold_diagnostic_state(path):
    """Print "stable bounded" (0/1 each) for the non-vetoing cold diagnostic."""
    report = json.load(open(path))
    state = report.get("cold_start") or {}
    stable = bool(report.get("cold_force_stable", False))
    bounded = True
    for key in ("CL", "CD"):
        value = state.get(key)
        bounded = bounded and value is not None and math.isfinite(float(value))
    for element in ("main", "flap"):
        value = state.get(f"{element}_separation")
        limit = state.get(f"{element}_separation_limit")
        if value is not None and limit is not None:
            bounded = bounded and math.isfinite(float(value)) and float(value) <= float(limit)
    print(int(stable), int(bounded))


def finalize_full_validation(path, adjoint_status, adjoint_required, branch_requested,
                             branch_succeeded, cold_status, cold_bounded, cold_stable,
                             cold_blocks, cold_enabled):
    """Full-tier record: mesh provenance, adjoint, branch seed, cold diagnostic, field state."""
    status = int(adjoint_status)
    required = bool(int(adjoint_required))
    branch_requested = bool(int(branch_requested))
    branch_succeeded = bool(int(branch_succeeded))
    cold_status = int(cold_status)
    cold_bounded = bool(int(cold_bounded))
    cold_stable = bool(int(cold_stable))
    cold_blocks = int(cold_blocks)
    cold_enabled = bool(int(cold_enabled))
    report = json.load(open(path))
    report["validation_tier"] = "full"
    report["mesh_provenance"] = json.loads(Path(path).with_name("mesh_provenance.json").read_text())
    report["mesh_backend"] = report["mesh_provenance"]["mesh_backend"]
    # Imported here, after the provenance read, as in the former heredoc (which
    # put "post" on sys.path; this module is itself imported from there).
    from analyze_cl_convergence import attach_adjoint_status
    report["adjoint_scope"] = "high_lift.aero_post.CL objective"
    report["restartable"] = bool(report.get("validated", False) and status == 0)
    attach_adjoint_status(report, required=required, exit_status=status)
    report["branch_seed"] = {
        "requested": branch_requested,
        "succeeded": branch_succeeded,
        "method": "mapFields/cellPointInterpolate" if branch_requested else "reference_continuation",
    }
    report["cold_diagnostic"] = {
        "enabled": cold_enabled,
        "authoritative": False,
        "non_vetoing": True,
        "exit_status": cold_status,
        "bounded": cold_bounded,
        "force_stable": cold_stable,
        "blocks_completed": cold_blocks,
    }
    primary_path = Path(path).with_name("primary_capture.json")
    report["field_state"] = {
        "authoritative_scenario": "high_lift",
        "case_state": "case_state",
        "high_lift_state": "scenario_states/high_lift",
        "stall_probe_state": "scenario_states/stall_probe" if primary_path.parent.joinpath("scenario_states/stall_probe").is_dir() else None,
        "capture_validation": "primary_capture.json",
    }
    if primary_path.is_file():
        report["primary_capture"] = json.load(open(primary_path))
    if not report["restartable"]:
        report["validated"] = False
        report["validated_cl"] = None
    open(path, "w").write(json.dumps(report, indent=2) + "\n")


def mark_screening_failed(path):
    """Record a failed screen."""
    report = json.load(open(path))
    report["validation_tier"] = "screening"
    report["screening_passed"] = False
    report["screening_cl"] = None
    report["restartable"] = False
    open(path, "w").write(json.dumps(report, indent=2) + "\n")


# -- recovery and backtracking (robust_validation_workflow.sh) ------------

def json_field(path, key):
    """Print one top-level field of a JSON file (baseline CL, validated report fields)."""
    print(json.load(open(path))[key])


def validated_base_lift(validation_path, transient_fallback):
    """Print the restartable fresh-mesh base lift, else the transient baseline lift."""
    import validation_recovery

    print(validation_recovery.validated_base_lift(validation_path, transient_fallback))


def rank_failed_targets(candidate_dir, validated_base, recovery_count):
    """Print the ranked failed endpoints to backtrack toward, one per line."""
    import validation_recovery

    print(*validation_recovery.rank_failed_targets(candidate_dir, validated_base, recovery_count),
          sep="\n")


def candidate_optimizer_cl(candidates_path, iteration):
    """Print the optimizer CL of one listed accepted iteration (nothing if absent)."""
    for item in json.load(open(candidates_path)):
        if int(item["iteration"]) == int(iteration):
            print(item["optimizer_cl"])
            break


def bisection_fraction(low, high):
    """Print the midpoint of the backtracking interval."""
    print(0.5 * (float(low) + float(high)))


def fraction_tag(fraction):
    """Print the candidate-directory tag of a fraction (0.78125 -> 0p7812)."""
    print(f"{float(fraction):.4f}".replace(".", "p"))


def interpolate_cl(base, target, fraction):
    """Print the linearly predicted CL at a fraction of the base-to-target step."""
    base, target, fraction = map(float, (base, target, fraction))
    print(base + fraction * (target - base))


def best_candidate_cl(candidate_dir):
    """Print the best restartable or screened CL, or -inf."""
    values = []
    for path in Path(candidate_dir).glob("*/validation.json"):
        report = json.loads(path.read_text())
        if report.get("restartable", False):
            value = report.get("validated_cl")
        elif report.get("screening_passed", False):
            value = report.get("screening_cl")
        else:
            value = None
        if value is not None and math.isfinite(float(value)):
            values.append(float(value))
    print(max(values) if values else "-inf")


def needs_alternate_recovery(best_lift, validated_base, required_gain):
    """Print 1 when the primary direction missed the required fresh-mesh gain."""
    import validation_recovery

    print(int(validation_recovery.needs_alternate_recovery(best_lift, validated_base, required_gain)))


def write_recovery_report(path, fallback, required, primary, triggered, before, after, targets):
    """Write recovery.json for the backtracking/alternate-direction search."""
    report = {
        "fallback_cl": float(fallback),
        "required_gain": float(required),
        "primary_target": int(primary) if primary else None,
        "recovery_triggered": bool(int(triggered)),
        "best_after_primary": float(before),
        "best_after_recovery": float(after),
        "backtrack_targets": [int(value) for value in targets.split()],
    }
    open(path, "w").write(json.dumps(report, indent=2) + "\n")


# -- finalists and selection (robust_validation_workflow.sh) --------------

def rank_finalists(candidate_dir, limit):
    """Print the best screened candidate directories, highest screening CL first."""
    root, limit = Path(candidate_dir), int(limit)
    values = []
    for report_path in root.glob("*/validation.json"):
        try:
            report = json.loads(report_path.read_text())
            value = float(report.get("screening_cl"))
        except (OSError, TypeError, ValueError, json.JSONDecodeError):
            continue
        if report.get("screening_passed", False) and math.isfinite(value):
            values.append((value, report_path.parent))
    for _, candidate in sorted(values, reverse=True)[:limit]:
        print(candidate)


def finalist_identity(path):
    """Print "candidate_iteration optimizer_cl" of a screened finalist."""
    report = json.load(open(path))
    print(report["candidate_iteration"], report["optimizer_cl"])


def select_restartable_candidate(candidate_dir):
    """Print the restartable candidate with archived state and maximum validated CL."""
    candidates = []
    for report_path in Path(candidate_dir).glob("*/validation.json"):
        report = json.loads(report_path.read_text())
        state = report_path.parent / "case_state"
        if report.get("restartable", False) and (state / "polyMesh").is_dir() and (state / "0").is_dir():
            candidates.append((float(report["validated_cl"]), report_path.parent))
    if not candidates:
        raise SystemExit("No candidate passed fresh-mesh strict and adjoint validation")
    print(max(candidates, key=lambda item: item[0])[1])


def finalize_selection(path, selected_dir, baseline_only):
    """Record the selected candidate in the workflow validation.json and report it."""
    report_path = Path(path)
    report = json.loads(report_path.read_text())
    report["selected_candidate_dir"] = selected_dir
    report["baseline_only"] = bool(int(baseline_only))
    report_path.write_text(json.dumps(report, indent=2) + "\n")
    print(
        f"Robust selection: iteration {report['candidate_iteration']}, "
        f"validated CL {report['validated_cl']:.8f}"
    )


# -- joint remesh-cycle bookkeeping (iterative_joint_workflow.sh) ---------

def fairness_limit_summary(path):
    """Print "fairness_limited maximum_ratio rejection_count" (nan when no ratio)."""
    report = json.load(open(path))
    maximum = report.get("maximum_selected_ratio")
    maximum = math.nan if maximum is None else float(maximum)
    print(
        int(report.get("fairness_limited", False)),
        maximum,
        int(report.get("fairness_rejection_count", 0)),
    )


def validated_separation(path):
    """Print "main flap" strict separated fractions of the validated design."""
    report = json.load(open(path))
    strict = report.get("strict_residual") or {}
    main = strict.get("main_separation", math.nan)
    flap = strict.get("flap_separation", math.nan)
    print(f"{main} {flap}")


def write_separation_guard(path, main, flap):
    """Write separation_guard.json: the fixed separated-area guard of the cycle."""
    main, flap = float(main), float(flap)
    report = {
        "policy": "fixed separated-area guard; strict primal and adjoint restartability authoritative",
        "guard_tightened": False,
        "validation_mismatch": False,
        "current_main_limit": main,
        "current_flap_limit": flap,
        "next_main_limit": main,
        "next_flap_limit": flap,
    }
    open(path, "w").write(json.dumps(report, indent=2) + "\n")


def update_trust_windows(path, *window_values):
    """Apply the model-agreement decision to the five trust radii.

    ``window_values`` are five (current, minimum, maximum) triples (main, flap,
    AOA, rotation, translation) then the shrink and expand factors.  Records
    before/after in model_agreement.json and prints
    "decision ratio main flap aoa rotation translation".
    """
    from model_agreement import update_radius

    values = list(map(float, window_values))
    report = json.load(open(path))
    decision = report["decision"]
    updated = []
    before = {}
    after = {}
    for offset, name in (
        (0, "main_shape_m"),
        (3, "flap_shape_m"),
        (6, "aoa_deg"),
        (9, "flap_rotation_deg"),
        (12, "flap_translation_m"),
    ):
        current, minimum, maximum = values[offset:offset + 3]
        value = update_radius(
            current, decision, minimum, maximum, values[15], values[16]
        )
        before[name] = current
        after[name] = value
        updated.append(value)
    report["trust_window_before"] = before
    report["trust_window_after"] = after
    open(path, "w").write(json.dumps(report, indent=2) + "\n")
    ratio = report.get("agreement_ratio")
    ratio = float("nan") if ratio is None else float(ratio)
    print(decision, ratio, *updated)


def json_text_int(text, key):
    """Print int(field) of JSON text captured from a tool (shape window, envelope)."""
    print(int(json.loads(text)[key]))


def json_text_field(text, key):
    """Print a field of JSON text captured from a tool (design-envelope limits)."""
    print(json.loads(text)[key])


def cycle_improvement(previous, current):
    """Print the validated-lift change from the previous cycle, nan on the first."""
    current = float(current)
    print("nan" if not previous else current - float(previous))


def below_tolerance(improvement, tolerance):
    """Print 1 when the cycle improvement is below the lift tolerance."""
    print(int(float(improvement) < float(tolerance)))


STEPS = {
    "check-validation-controls": check_validation_controls,
    "check-fairness-controls": check_fairness_controls,
    "check-trust-controls": check_trust_controls,
    "check-mesh-violation-limit": check_mesh_violation_limit,
    "baseline-cache-dir": baseline_cache_dir,
    "baseline-cache-decision": baseline_cache_decision,
    "mark-reused-baseline": mark_reused_baseline,
    "record-primary-exit-status": record_primary_exit_status,
    "record-mesh-provenance": record_mesh_provenance,
    "write-premesh-rejection": write_premesh_rejection,
    "write-mesh-rejection": write_mesh_rejection,
    "strict-retryable": strict_retryable,
    "mark-screening-passed": mark_screening_passed,
    "cold-diagnostic-state": cold_diagnostic_state,
    "finalize-full-validation": finalize_full_validation,
    "mark-screening-failed": mark_screening_failed,
    "json-field": json_field,
    "validated-base-lift": validated_base_lift,
    "rank-failed-targets": rank_failed_targets,
    "candidate-optimizer-cl": candidate_optimizer_cl,
    "bisection-fraction": bisection_fraction,
    "fraction-tag": fraction_tag,
    "interpolate-cl": interpolate_cl,
    "best-candidate-cl": best_candidate_cl,
    "needs-alternate-recovery": needs_alternate_recovery,
    "write-recovery-report": write_recovery_report,
    "rank-finalists": rank_finalists,
    "finalist-identity": finalist_identity,
    "select-restartable-candidate": select_restartable_candidate,
    "finalize-selection": finalize_selection,
    "fairness-limit-summary": fairness_limit_summary,
    "validated-separation": validated_separation,
    "write-separation-guard": write_separation_guard,
    "update-trust-windows": update_trust_windows,
    "json-text-int": json_text_int,
    "json-text-field": json_text_field,
    "cycle-improvement": cycle_improvement,
    "below-tolerance": below_tolerance,
}


def main(argv=None):
    argv = sys.argv[1:] if argv is None else list(argv)
    if not argv or argv[0] not in STEPS:
        print("usage: python -m workflow_steps STEP [ARG...]\nsteps: " + " ".join(STEPS), file=sys.stderr)
        return 2
    return STEPS[argv[0]](*argv[1:])


if __name__ == "__main__":
    raise SystemExit(main())
