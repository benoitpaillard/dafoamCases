#!/usr/bin/env python3
"""Fixture cases for the task 4.3 workflow-step harness.

Inputs are copies of compact evidence from ``logs/analysis/*/evidence``
(``EVIDENCE_FILES``; provenance and source digests in
``fixtures/workflow_steps/inputs/SOURCES.json``).  Small synthetic reports
cover branches the evidence never reached (rejections, NaN, missing keys).
Every case runs in a fresh temporary tree: ``{TMP}`` in arguments and written
files is that tree, ``@text:`` passes an input file's text the way ``$(...)``
would capture it.
"""

from __future__ import annotations

import json

CONTROL = "snappy_control_20261005/evidence/stages/current_joint_run_20260901T091641Z/02_joint/remesh_validation"
PILOT = "snappy_clstop_pilot_20261007/evidence/stages/current_joint_run_20260901T091641Z/02_joint/remesh_validation"
CONFIRMATION = "clstop_confirmation_20261008/evidence/stages/current_joint_run_20260901T091641Z/02_joint/remesh_validation"
RESIDUAL = "residual_history_control_20261007/evidence/stages/current_joint_run_20260901T091641Z/02_joint/remesh_validation"
AUDIT = "baseline_audit_20261005/evidence/stages/current_joint_run_20260901T091641Z/02_joint/remesh_validation"
C1_RUN = "joint_continuation_c1_20261008/evidence/stages/current_joint_run_20261008T165324Z/01_joint"
C1 = f"{C1_RUN}/remesh_validation"
P3MM = "topology_perturbation_pair_20261008/evidence/topology_perturb_main_p3mm"
M3MM = "topology_perturbation_pair_20261008/evidence/topology_perturb_main_m3mm"

C1_CANDIDATES = (
    "interpolation_4_0p5000", "interpolation_4_0p7500", "interpolation_4_0p7812",
    "interpolation_4_0p7891", "interpolation_4_0p7969", "interpolation_4_0p8125",
    "interpolation_4_0p8750", "interpolation_5_0p1250", "interpolation_5_0p1562",
    "interpolation_5_0p1641", "interpolation_5_0p1719", "interpolation_5_0p1875",
    "interpolation_5_0p2500", "interpolation_5_0p5000", "interpolation_6_0p0625",
    "interpolation_6_0p0703", "interpolation_6_0p0781", "interpolation_6_0p0938",
    "interpolation_6_0p1250", "interpolation_6_0p2500", "interpolation_6_0p5000",
    "iteration_4", "iteration_5", "iteration_6", "probe_6_minus_0p1250",
    "probe_6_plus_0p1250", "shape_baseline",
)

EVIDENCE_FILES = {
    # October 5 snappy control (reference) and its baseline candidate.
    "control/remesh_validation/validation.json": f"{CONTROL}/validation.json",
    "control/remesh_validation/candidates.json": f"{CONTROL}/candidates.json",
    "control/remesh_validation/model_agreement.json": f"{CONTROL}/model_agreement.json",
    "control/remesh_validation/baseline_cache_decision.json": f"{CONTROL}/baseline_cache_decision.json",
    **{f"control/shape_baseline/{name}": f"{CONTROL}/candidates/shape_baseline/{name}" for name in (
        "validation.json", "strict.json", "primary_capture.json", "mesh_provenance.json",
        "profile_regularity.json", "cad/main.dat", "cad/flap.dat", "cad/geometry.json",
        "FFD/twoElementFFD.xyz", "case_state/polyMesh/boundary")},
    # October 7 CL-stopping pilot and residual-history control.
    "pilot/remesh_validation/validation.json": f"{PILOT}/validation.json",
    "pilot/remesh_validation/model_agreement.json": f"{PILOT}/model_agreement.json",
    "pilot/remesh_validation/baseline_cache_decision.json": f"{PILOT}/baseline_cache_decision.json",
    **{f"pilot/shape_baseline/{name}": f"{PILOT}/candidates/shape_baseline/{name}" for name in (
        "validation.json", "strict.json", "primary_capture.json", "mesh_provenance.json")},
    "residual/remesh_validation/validation.json": f"{RESIDUAL}/validation.json",
    "residual/remesh_validation/model_agreement.json": f"{RESIDUAL}/model_agreement.json",
    "residual/remesh_validation/baseline_cache_decision.json": f"{RESIDUAL}/baseline_cache_decision.json",
    **{f"residual/shape_baseline/{name}": f"{RESIDUAL}/candidates/shape_baseline/{name}" for name in (
        "validation.json", "strict.json", "primary_capture.json", "mesh_provenance.json")},
    # October 8 confirmation pilot.
    "confirmation/remesh_validation/validation.json": f"{CONFIRMATION}/validation.json",
    "confirmation/remesh_validation/model_agreement.json": f"{CONFIRMATION}/model_agreement.json",
    "confirmation/remesh_validation/baseline_cache_decision.json": f"{CONFIRMATION}/baseline_cache_decision.json",
    **{f"confirmation/shape_baseline/{name}": f"{CONFIRMATION}/candidates/shape_baseline/{name}" for name in (
        "validation.json", "strict.json", "primary_capture.json", "mesh_provenance.json",
        "profile_regularity.json")},
    # October 5 Gmsh baseline audit (unaccepted).
    "audit/remesh_validation/baseline_cache_decision.json": f"{AUDIT}/baseline_cache_decision.json",
    **{f"audit/shape_baseline/{name}": f"{AUDIT}/candidates/shape_baseline/{name}" for name in (
        "validation.json", "strict.json", "profile_regularity.json",
        "mesh_artifacts/mesh_summary.json")},
    # October 8 joint continuation c1: real screening/full/rejected tree.
    **{f"c1/{name}": f"{C1_RUN}/{name}" for name in (
        "baseline.json", "fairness_limit.json", "shape_window.json", "design_envelope.json",
        "separation_guard.json", "baseline_primary_state/primary_capture.json")},
    **{f"c1/remesh_validation/{name}": f"{C1}/{name}" for name in (
        "validation.json", "candidates.json", "recovery.json", "model_agreement.json",
        "baseline_cache_decision.json")},
    **{f"c1/remesh_validation/candidates/{name}/validation.json": f"{C1}/candidates/{name}/validation.json"
       for name in C1_CANDIDATES},
    **{f"c1/remesh_validation/candidates/interpolation_4_0p7812/{name}":
       f"{C1}/candidates/interpolation_4_0p7812/{name}" for name in (
        "screening.json", "strict.json", "primary_capture.json", "mesh_provenance.json",
        "profile_regularity.json")},
    "c1/remesh_validation/candidates/iteration_6/profile_regularity.json":
        f"{C1}/candidates/iteration_6/profile_regularity.json",
    # October 8 +/-3 mm topology pair.
    **{f"p3mm/candidate/{name}": f"{P3MM}/candidate/{name}" for name in (
        "validation.json", "strict.json", "primary_capture.json", "mesh_provenance.json")},
    **{f"p3mm/remesh_validation/{name}": f"{P3MM}/remesh_validation/{name}" for name in (
        "validation.json", "model_agreement.json", "baseline_cache_decision.json")},
    **{f"m3mm/candidate/{name}": f"{M3MM}/candidate/{name}" for name in (
        "validation.json", "strict.json", "profile_regularity.json")},
    "m3mm/remesh_validation/baseline_cache_decision.json": f"{M3MM}/remesh_validation/baseline_cache_decision.json",
    # Task 3.2 refinement offset +1 record.
    "refinement/offset_p1/mesh_refinement.json": "refinement_meshes_20261008/evidence/offset_p1/mesh_refinement.json",
}

# Large logs reduced to the lines the provenance code reads.
DERIVED_FILES = {
    "control/shape_baseline/mesh.log": (f"{CONTROL}/candidates/shape_baseline/mesh.log", r"^Exec\s*:"),
    "audit/shape_baseline/mesh.log": (f"{AUDIT}/candidates/shape_baseline/mesh.log", r"^Exec\s*:"),
}

VALIDATIONS = {
    "control_selected": "control/remesh_validation/validation.json",
    "control_baseline": "control/shape_baseline/validation.json",
    "pilot_selected": "pilot/remesh_validation/validation.json",
    "pilot_baseline": "pilot/shape_baseline/validation.json",
    "residual_selected": "residual/remesh_validation/validation.json",
    "residual_baseline": "residual/shape_baseline/validation.json",
    "confirmation_selected": "confirmation/remesh_validation/validation.json",
    "confirmation_baseline": "confirmation/shape_baseline/validation.json",
    "audit_baseline": "audit/shape_baseline/validation.json",
    "c1_selected": "c1/remesh_validation/validation.json",
    "c1_full": "c1/remesh_validation/candidates/interpolation_4_0p7812/validation.json",
    "c1_screen_pass": "c1/remesh_validation/candidates/interpolation_4_0p7500/validation.json",
    "c1_screen_fail": "c1/remesh_validation/candidates/interpolation_4_0p7891/validation.json",
    "c1_iteration_6": "c1/remesh_validation/candidates/iteration_6/validation.json",
    "c1_baseline": "c1/remesh_validation/candidates/shape_baseline/validation.json",
    "c1_probe_minus": "c1/remesh_validation/candidates/probe_6_minus_0p1250/validation.json",
    "p3mm_candidate": "p3mm/candidate/validation.json",
    "p3mm_selected": "p3mm/remesh_validation/validation.json",
    "m3mm_candidate": "m3mm/candidate/validation.json",
}

SELECTED = ("control_selected", "pilot_selected", "residual_selected", "confirmation_selected",
            "c1_selected", "p3mm_selected")

PRIMARY_CAPTURES = {
    "control": "control/shape_baseline/primary_capture.json",
    "pilot": "pilot/shape_baseline/primary_capture.json",
    "residual": "residual/shape_baseline/primary_capture.json",
    "confirmation": "confirmation/shape_baseline/primary_capture.json",
    "c1_cycle_baseline": "c1/baseline_primary_state/primary_capture.json",
    "c1_full": "c1/remesh_validation/candidates/interpolation_4_0p7812/primary_capture.json",
    "p3mm": "p3mm/candidate/primary_capture.json",
}

MODEL_AGREEMENTS = {
    "control": "control/remesh_validation/model_agreement.json",
    "pilot": "pilot/remesh_validation/model_agreement.json",
    "residual": "residual/remesh_validation/model_agreement.json",
    "confirmation": "confirmation/remesh_validation/model_agreement.json",
    "c1": "c1/remesh_validation/model_agreement.json",
    "p3mm": "p3mm/remesh_validation/model_agreement.json",
}

CACHE_DECISIONS = {
    "control": ("control/remesh_validation/baseline_cache_decision.json", "control_selected"),
    "pilot": ("pilot/remesh_validation/baseline_cache_decision.json", "pilot_baseline"),
    "residual": ("residual/remesh_validation/baseline_cache_decision.json", "residual_baseline"),
    "confirmation": ("confirmation/remesh_validation/baseline_cache_decision.json", "confirmation_baseline"),
    "audit": ("audit/remesh_validation/baseline_cache_decision.json", "audit_baseline"),
    "c1": ("c1/remesh_validation/baseline_cache_decision.json", "c1_baseline"),
    "p3mm": ("p3mm/remesh_validation/baseline_cache_decision.json", "p3mm_candidate"),
    "m3mm": ("m3mm/remesh_validation/baseline_cache_decision.json", "m3mm_candidate"),
}

STRICT_RESULTS = {
    "control": "control/shape_baseline/strict.json",
    "pilot": "pilot/shape_baseline/strict.json",
    "residual": "residual/shape_baseline/strict.json",
    "confirmation": "confirmation/shape_baseline/strict.json",
    "audit": "audit/shape_baseline/strict.json",
    "c1_full": "c1/remesh_validation/candidates/interpolation_4_0p7812/strict.json",
    "c1_cycle_baseline": "c1/baseline.json",
    "p3mm": "p3mm/candidate/strict.json",
    "m3mm": "m3mm/candidate/strict.json",
}

DEFAULT_TRUST = (
    "0.003", "0.000375", "0.045",
    "0.002", "0.00025", "0.025",
    "0.75", "0.125", "4.0",
    "1.5", "0.25", "8.0",
    "0.001", "0.000125", "0.005",
)
REFERENCE_CL = "3.394693148763606"


def _json(value):
    return json.dumps(value, indent=2) + "\n"


def _copy(source, target):
    return ("copy", source, target)


def _write(target, content):
    return ("write", target, content)


def _mkdir(target):
    return ("mkdir", target)


def _c1_tree(target="candidates", with_state=True):
    setup = [_copy(f"c1/remesh_validation/candidates/{name}/validation.json",
                   f"{target}/{name}/validation.json") for name in C1_CANDIDATES]
    if with_state:
        for name in ("shape_baseline", "interpolation_4_0p7812"):
            setup += [_mkdir(f"{target}/{name}/case_state/polyMesh"), _mkdir(f"{target}/{name}/case_state/0")]
    return setup


def _cache_tree(validation="confirmation/shape_baseline/validation.json"):
    """A byte-identical cache candidate, shape base and active mesh."""
    setup = [_copy(validation, "source/validation.json"),
             _copy("control/shape_baseline/profile_regularity.json", "source/profile_regularity.json"),
             _copy("control/shape_baseline/mesh.log", "source/mesh.log"),
             _copy("control/shape_baseline/case_state/polyMesh/boundary", "source/case_state/polyMesh/boundary"),
             _mkdir("source/case_state/0"),
             _copy("control/shape_baseline/case_state/polyMesh/boundary", "constant/polyMesh/boundary"),
             _copy("confirmation/shape_baseline/strict.json", "baseline.json")]
    for name in ("cad/main.dat", "cad/flap.dat", "cad/geometry.json", "FFD/twoElementFFD.xyz"):
        setup += [_copy(f"control/shape_baseline/{name}", f"source/{name}"),
                  _copy(f"control/shape_baseline/{name}", f"base/{name}")]
    return setup


CACHE_ARGS = ["{TMP}/source", "{TMP}/base", "{TMP}/constant/polyMesh", "{TMP}/baseline.json", "0.002", "snappy"]

REGULARITY_FAIRNESS = {
    "satisfied": False,
    "elements": {
        "main": {"max_turn_deg": 2.1, "limit_deg": 5.0, "fairness": {"surfaces": {
            "upper": {"curvature_variation_ratio": 3.71, "satisfied": False},
            "lower": {"curvature_variation_ratio": 1.2, "satisfied": True}}}},
        "flap": {"max_turn_deg": 1.0, "limit_deg": 5.0, "fairness": {"surfaces": {
            "upper": {"curvature_variation_ratio": "nan", "satisfied": True}}}},
    },
}
REGULARITY_TURN = {
    "satisfied": False,
    "elements": {"main": {"max_turn_deg": 6.5, "limit_deg": 5.0, "fairness": None},
                 "flap": {"max_turn_deg": 1.0, "limit_deg": 5.0}},
}


def build_cases():
    cases = []

    def add(heredoc, label, args, setup=(), env=None):
        case = {"id": f"{heredoc}/{label}", "heredoc": heredoc, "setup": list(setup), "args": list(args)}
        if env:
            case["env"] = env
        cases.append(case)

    # rvw-0084 numeric validation controls.
    defaults = ["0.002", "0.125", "5.0", "3.5", "0.002", "0.001"]
    add("rvw-0084", "defaults", defaults)
    add("rvw-0084", "zero_gain_full_fraction", ["0", "1.0", "0.5", "1.0001", "1e-9", "1e-9"])
    for index, value, label in ((0, "-0.001", "negative_gain"), (0, "nan", "nan_gain"),
                                (1, "0", "zero_fraction"), (1, "1.5", "large_fraction"),
                                (2, "0", "zero_turn"), (3, "1.0", "unit_fairness"),
                                (3, "inf", "infinite_fairness"), (4, "0", "zero_capture_cl"),
                                (5, "-1", "negative_capture_angle"), (2, "abc", "non_numeric")):
        args = list(defaults)
        args[index] = value
        add("rvw-0084", label, args)

    # rvw-0132 restartable cached baseline directory.  logs/validated_result.json
    # is a byte-identical copy of the selected remesh_validation/validation.json.
    c1_selected_dir = "stages/current_joint_run_20261008T165324Z/01_joint/remesh_validation/candidates/interpolation_4_0p7812"
    report_args = ["{TMP}", "{TMP}/logs/validated_result.json"]
    add("rvw-0132", "c1_relative_exists", report_args,
        [_copy("c1/remesh_validation/validation.json", "logs/validated_result.json"), _mkdir(c1_selected_dir)])
    add("rvw-0132", "c1_relative_missing", report_args, [_copy("c1/remesh_validation/validation.json", "logs/validated_result.json")])
    add("rvw-0132", "confirmation_relative_exists", report_args,
        [_copy("confirmation/remesh_validation/validation.json", "logs/validated_result.json"),
         _mkdir("stages/current_joint_run_20260901T091641Z/02_joint/remesh_validation/candidates/shape_baseline")])
    add("rvw-0132", "absolute_exists", report_args,
        [_write("logs/validated_result.json", _json({"restartable": True, "selected_candidate_dir": "{TMP}/cand"})),
         _mkdir("cand")])
    add("rvw-0132", "not_restartable", report_args,
        [_write("logs/validated_result.json", _json({"restartable": False, "selected_candidate_dir": "cand"})),
         _mkdir("cand")])
    add("rvw-0132", "no_restartable_key", report_args,
        [_write("logs/validated_result.json", _json({"selected_candidate_dir": "cand"})), _mkdir("cand")])
    add("rvw-0132", "null_directory", report_args,
        [_write("logs/validated_result.json", _json({"restartable": True, "selected_candidate_dir": None}))])
    add("rvw-0132", "missing_key", report_args, [_write("logs/validated_result.json", _json({"restartable": True}))])
    add("rvw-0132", "list_report", report_args, [_write("logs/validated_result.json", "[]\n")])
    add("rvw-0132", "invalid_json", report_args, [_write("logs/validated_result.json", "{not json\n")])
    add("rvw-0132", "missing_report", report_args)

    # rvw-0174 baseline cache decision.
    add("rvw-0174", "eligible_snappy", CACHE_ARGS, _cache_tree())
    add("rvw-0174", "control_report", CACHE_ARGS,
        _cache_tree("control/shape_baseline/validation.json"))
    add("rvw-0174", "audit_not_restartable", CACHE_ARGS, _cache_tree("audit/shape_baseline/validation.json"))
    add("rvw-0174", "backend_mismatch", CACHE_ARGS[:-1] + ["body_fitted_full_quad"], _cache_tree())
    add("rvw-0174", "geometry_differs", CACHE_ARGS,
        _cache_tree() + [_write("base/cad/main.dat", "changed\n")])
    add("rvw-0174", "active_mesh_differs", CACHE_ARGS,
        _cache_tree() + [_write("constant/polyMesh/boundary", "changed\n")])
    add("rvw-0174", "lift_outside_tolerance", CACHE_ARGS[:4] + ["1e-12", "snappy"],
        _cache_tree() + [_copy("c1/baseline.json", "baseline.json")])
    add("rvw-0174", "refinement_offset_mismatch", CACHE_ARGS, _cache_tree(),
        env={"MESH_REFINEMENT_LEVEL_OFFSET": "1"})
    add("rvw-0174", "refinement_offset_recorded", CACHE_ARGS,
        _cache_tree() + [_copy("refinement/offset_p1/mesh_refinement.json", "source/mesh_refinement.json")],
        env={"MESH_REFINEMENT_LEVEL_OFFSET": "1"})
    add("rvw-0174", "stale_provenance_record", CACHE_ARGS,
        _cache_tree() + [_copy("confirmation/shape_baseline/mesh_provenance.json", "source/mesh_provenance.json")])
    add("rvw-0174", "gmsh_body_fitted_evidence", CACHE_ARGS[:-1] + ["body_fitted_full_quad"],
        _cache_tree() + [_copy("audit/shape_baseline/mesh.log", "source/mesh.log"),
                         _copy("audit/shape_baseline/mesh_artifacts/mesh_summary.json",
                               "source/mesh_artifacts/mesh_summary.json")])
    add("rvw-0174", "missing_cache_report", CACHE_ARGS,
        [step for step in _cache_tree() if step[-1] != "source/validation.json"])
    add("rvw-0174", "invalid_tolerance", CACHE_ARGS[:4] + ["0", "snappy"], _cache_tree())

    # rvw-0198 reused-baseline annotation.
    for label, (decision, validation) in CACHE_DECISIONS.items():
        add("rvw-0198", label, ["{TMP}/dest/validation.json", "{TMP}/source", "3.3946931488", f"@text:{decision}"],
            [_copy(VALIDATIONS[validation], "dest/validation.json")])
    add("rvw-0198", "non_numeric_optimizer_cl",
        ["{TMP}/dest/validation.json", "{TMP}/source", "abc", "@text:c1/remesh_validation/baseline_cache_decision.json"],
        [_copy(VALIDATIONS["c1_selected"], "dest/validation.json")])

    # rvw-0405 / ijw-0405 primary-capture MPI status.
    for heredoc in ("rvw-0405", "ijw-0405"):
        for label, capture in PRIMARY_CAPTURES.items():
            for status in ("0", "137"):
                add(heredoc, f"{label}_status_{status}", ["{TMP}/primary_capture.json", status],
                    [_copy(capture, "primary_capture.json")])
        add(heredoc, "non_integer_status", ["{TMP}/primary_capture.json", "x"],
            [_copy(PRIMARY_CAPTURES["control"], "primary_capture.json")])

    # rvw-0416 archived mesh provenance.
    snappy_candidate = [_copy("control/shape_baseline/mesh.log", "cand/mesh.log"),
                        _copy("control/shape_baseline/case_state/polyMesh/boundary", "cand/case_state/polyMesh/boundary")]
    add("rvw-0416", "snappy", ["{TMP}/cand", "snappy"], snappy_candidate)
    add("rvw-0416", "snappy_refinement_p1", ["{TMP}/cand", "snappy"],
        snappy_candidate + [_copy("refinement/offset_p1/mesh_refinement.json", "cand/mesh_refinement.json")])
    add("rvw-0416", "snappy_replaces_stale_record", ["{TMP}/cand", "snappy"],
        snappy_candidate + [_copy("control/shape_baseline/mesh_provenance.json", "cand/mesh_provenance.json")])
    add("rvw-0416", "backend_mismatch", ["{TMP}/cand", "body_fitted_full_quad"], snappy_candidate)
    add("rvw-0416", "missing_mesh", ["{TMP}/cand", "snappy"], snappy_candidate[:1])
    add("rvw-0416", "gmsh_audit", ["{TMP}/cand", "body_fitted_full_quad"],
        [_copy("audit/shape_baseline/mesh.log", "cand/mesh.log"),
         _copy("audit/shape_baseline/mesh_artifacts/mesh_summary.json", "cand/mesh_artifacts/mesh_summary.json"),
         _copy("control/shape_baseline/case_state/polyMesh/boundary", "cand/case_state/polyMesh/boundary")])

    # rvw-0483 pre-mesh fairness rejection report.
    regularity = {
        "control_pass": "control/shape_baseline/profile_regularity.json",
        "c1_iteration_6": "c1/remesh_validation/candidates/iteration_6/profile_regularity.json",
        "m3mm": "m3mm/candidate/profile_regularity.json",
    }
    for label, source in regularity.items():
        add("rvw-0483", label, ["{TMP}/c/profile_regularity.json", "{TMP}/c/validation.json", "6", "3.4477332967894068"],
            [_copy(source, "c/profile_regularity.json")])
    for label, report in (("fairness_failure", REGULARITY_FAIRNESS), ("turn_failure", REGULARITY_TURN),
                          ("empty", {})):
        for iteration, optimizer_cl in (("interpolation_4_0.875", "3.43"), ("probe_6_-0.125", "nan")):
            add("rvw-0483", f"{label}_{iteration}", ["{TMP}/c/profile_regularity.json", "{TMP}/c/validation.json",
                                                    iteration, optimizer_cl],
                [_write("c/profile_regularity.json", _json(report).replace('"nan"', "NaN"))])
    add("rvw-0483", "non_numeric_optimizer_cl",
        ["{TMP}/c/profile_regularity.json", "{TMP}/c/validation.json", "5", "abc"],
        [_write("c/profile_regularity.json", _json(REGULARITY_TURN))])

    # rvw-0502 fresh-mesh rejection report.
    for label, iteration, optimizer_cl in (("integer", "5", "3.4258559256644965"),
                                           ("interpolation", "interpolation_6_0.0703125", "3.3817"),
                                           ("base", "base", "3.3946931488"), ("negative", "-3", "1e-3"),
                                           ("nan_cl", "4", "nan"), ("non_numeric_cl", "4", "abc")):
        add("rvw-0502", label, ["{TMP}/c/validation.json", iteration, optimizer_cl], [_mkdir("c")])
    add("rvw-0502", "overwrites_existing", ["{TMP}/c/validation.json", "6", "3.4477332967894068"],
        [_copy(VALIDATIONS["c1_iteration_6"], "c/validation.json")])

    # Report readers and annotators applied to every evidence validation report.
    synthetic_validations = {
        "strict_null": {"strict_residual": None},
        "strict_nan_cl": {"strict_residual": {"CL": float("nan"), "CD": 0.03}},
        "strict_missing_cd": {"strict_residual": {"CL": 3.4}},
        "strict_text_cl": {"strict_residual": {"CL": "abc", "CD": 0.03}},
        "empty": {},
    }

    def validation_setups():
        for label, source in VALIDATIONS.items():
            yield label, [_copy(source, "c/validation.json")]
        for label, report in synthetic_validations.items():
            yield label, [_write("c/validation.json", json.dumps(report, indent=2) + "\n")]

    for label, setup in validation_setups():
        args = ["{TMP}/c/validation.json"]
        add("rvw-0585", label, args, setup)
        add("rvw-0603", label, args, setup)
        add("rvw-0781", label, args, setup)
        add("ijw-0719", label, args, setup)
        add("rvw-0843", label, args + [REFERENCE_CL], setup)
        add("ijw-0671", label, args, setup)
        add("ijw-0677", label, args, setup)
        add("rvw-1099", label, args, setup)
    for label in SELECTED + ("c1_full", "m3mm_candidate"):
        add("ijw-0683", label, ["{TMP}/c/validation.json"], [_copy(VALIDATIONS[label], "c/validation.json")])
    add("rvw-0843", "missing_report", ["{TMP}/c/validation.json", REFERENCE_CL])
    add("rvw-0843", "not_restartable_nan_fallback", ["{TMP}/c/validation.json", "nan"],
        [_copy(VALIDATIONS["m3mm_candidate"], "c/validation.json")])
    add("rvw-0843", "restartable_ignores_bad_fallback", ["{TMP}/c/validation.json", "abc"],
        [_copy(VALIDATIONS["c1_full"], "c/validation.json")])
    add("rvw-0843", "non_numeric_fallback", ["{TMP}/c/validation.json", "abc"])
    add("rvw-1099", "c1_screening_record", ["{TMP}/c/screening.json"],
        [_copy("c1/remesh_validation/candidates/interpolation_4_0p7812/screening.json", "c/screening.json")])

    # rvw-0655 cold-diagnostic summary.
    for label in ("control_baseline", "confirmation_baseline", "audit_baseline", "c1_screen_pass",
                  "c1_screen_fail", "m3mm_candidate"):
        add("rvw-0655", label, ["{TMP}/cold_validation.json"], [_copy(VALIDATIONS[label], "cold_validation.json")])
    cold_reports = {
        "stable_bounded": {"cold_force_stable": True, "cold_start": {
            "CL": 3.39, "CD": 0.03, "main_separation": 0.01, "main_separation_limit": 0.3,
            "flap_separation": 0.02, "flap_separation_limit": 0.3}},
        "main_separated": {"cold_force_stable": True, "cold_start": {
            "CL": 3.1, "CD": 0.05, "main_separation": 0.45, "main_separation_limit": 0.3}},
        "nan_flap_separation": {"cold_start": {
            "CL": 3.1, "CD": 0.05, "flap_separation": float("nan"), "flap_separation_limit": 0.3}},
        "missing_limit": {"cold_start": {"CL": 3.1, "CD": 0.05, "main_separation": 0.9}},
        "nan_cl": {"cold_force_stable": False, "cold_start": {"CL": float("nan"), "CD": 0.05}},
        "missing_cd": {"cold_start": {"CL": 3.1}},
        "null_state": {"cold_start": None},
        "empty": {},
    }
    for label, report in cold_reports.items():
        add("rvw-0655", label, ["{TMP}/cold_validation.json"], [_write("cold_validation.json", json.dumps(report) + "\n")])

    # rvw-0716 full-tier annotation (adjoint, branch seed, cold diagnostic, field state).
    def full_tree(validation, provenance, capture, stall_probe=True):
        setup = [_copy(validation, "c/validation.json")]
        if provenance:
            setup.append(_copy(provenance, "c/mesh_provenance.json"))
        if capture:
            setup.append(_copy(capture, "c/primary_capture.json"))
        if stall_probe:
            setup.append(_mkdir("c/scenario_states/stall_probe"))
        return setup

    c1_dir = "c1/remesh_validation/candidates/interpolation_4_0p7812"
    full_sources = {
        "c1_full": (VALIDATIONS["c1_full"], f"{c1_dir}/mesh_provenance.json", f"{c1_dir}/primary_capture.json"),
        "control": (VALIDATIONS["control_baseline"], "control/shape_baseline/mesh_provenance.json",
                    PRIMARY_CAPTURES["control"]),
        "confirmation": (VALIDATIONS["confirmation_baseline"], "confirmation/shape_baseline/mesh_provenance.json",
                         PRIMARY_CAPTURES["confirmation"]),
        "pilot": (VALIDATIONS["pilot_baseline"], "pilot/shape_baseline/mesh_provenance.json", PRIMARY_CAPTURES["pilot"]),
        "p3mm": (VALIDATIONS["p3mm_candidate"], "p3mm/candidate/mesh_provenance.json", PRIMARY_CAPTURES["p3mm"]),
        "m3mm_not_validated": (VALIDATIONS["m3mm_candidate"], "p3mm/candidate/mesh_provenance.json", None),
    }
    full_args = {
        "adjoint_passed_mapped": ["0", "1", "1", "1", "0", "1", "0", "0", "0"],
        "adjoint_failed": ["1", "1", "1", "1", "0", "1", "0", "0", "0"],
        "adjoint_not_required": ["0", "0", "0", "0", "0", "1", "0", "0", "0"],
        "cold_enabled": ["0", "1", "1", "1", "3", "0", "1", "2", "1"],
    }
    for source_label, (validation, provenance, capture) in full_sources.items():
        for args_label, args in full_args.items():
            add("rvw-0716", f"{source_label}_{args_label}", ["{TMP}/c/validation.json", *args],
                full_tree(validation, provenance, capture))
    add("rvw-0716", "no_capture_no_probe", ["{TMP}/c/validation.json", *full_args["adjoint_passed_mapped"]],
        full_tree(VALIDATIONS["c1_full"], f"{c1_dir}/mesh_provenance.json", None, stall_probe=False))
    add("rvw-0716", "missing_provenance", ["{TMP}/c/validation.json", *full_args["adjoint_passed_mapped"]],
        full_tree(VALIDATIONS["c1_full"], None, f"{c1_dir}/primary_capture.json"))

    # rvw-0817 / json-field CL of baseline and strict results.
    for label, source in STRICT_RESULTS.items():
        add("rvw-0817", label, ["{TMP}/baseline.json"], [_copy(source, "baseline.json")])
    add("rvw-0817", "empty_result", ["{TMP}/baseline.json"], [_write("baseline.json", "{}\n")])
    add("rvw-0817", "missing_file", ["{TMP}/baseline.json"])

    # rvw-0893 failed recovery targets in the real c1 tree.
    for label, base, count in (("c1_two", REFERENCE_CL, "2"), ("c1_zero", REFERENCE_CL, "0"),
                               ("c1_one", REFERENCE_CL, "1"), ("c1_five", REFERENCE_CL, "5"),
                               ("c1_above_all", "3.5", "2"), ("c1_nan_base", "nan", "2")):
        add("rvw-0893", label, ["{TMP}/candidates", base, count], _c1_tree(with_state=False))
    add("rvw-0893", "empty_tree", ["{TMP}/candidates", REFERENCE_CL, "2"], [_mkdir("candidates")])
    add("rvw-0893", "cold_validation_fallback", ["{TMP}/candidates", REFERENCE_CL, "2"],
        [_write("candidates/iteration_7/cold_validation.json", _json({"optimizer_cl": 3.5})),
         _write("candidates/iteration_8/validation.json", _json({"optimizer_cl": 3.45, "screening_passed": True})),
         _write("candidates/iteration_9/validation.json", "{broken\n"),
         _write("candidates/iteration_x/validation.json", _json({"optimizer_cl": 3.6}))])

    # rvw-0902 optimizer CL of a listed candidate.
    for iteration in ("4", "5", "6", "99"):
        add("rvw-0902", f"c1_iteration_{iteration}", ["{TMP}/candidates.json", iteration],
            [_copy("c1/remesh_validation/candidates.json", "candidates.json")])
    add("rvw-0902", "control_empty_list", ["{TMP}/candidates.json", "4"],
        [_copy("control/remesh_validation/candidates.json", "candidates.json")])
    add("rvw-0902", "non_integer_iteration", ["{TMP}/candidates.json", "4.5"],
        [_copy("c1/remesh_validation/candidates.json", "candidates.json")])

    # Bisection arithmetic (rvw-0919, rvw-0924/0961, rvw-0929/0972).
    for low, high in (("0.0", "1.0"), ("0.5", "1.0"), ("0.75", "0.8125"), ("0.78125", "0.7890625"),
                      ("0.0", "0.0078125"), ("0.0625", "0.078125")):
        add("rvw-0919", f"{low}_{high}", [low, high])
    for heredoc in ("rvw-0924", "rvw-0961"):
        for fraction in ("0.5", "0.75", "0.78125", "0.0703125", "0.125", "1.0", "0.0", "0.99999",
                         "0.00005", "-0.125", "0.015625"):
            add(heredoc, fraction, [fraction])
        add(heredoc, "non_numeric", ["abc"])
    for heredoc in ("rvw-0929", "rvw-0972"):
        for target, fraction in (("3.4477332967894068", "0.5"), ("3.4027849528985765", "0.78125"),
                                 ("3.4477332967894068", "-0.125"), ("3.4258559256644965", "0.125"),
                                 ("3.4477332967894068", "1.0"), ("3.4477332967894068", "0.0")):
            add(heredoc, f"{target}_{fraction}", [REFERENCE_CL, target, fraction])
        add(heredoc, "empty_target", [REFERENCE_CL, "", "0.5"])

    # rvw-0999 best screened or restartable CL; rvw-1074 finalists; rvw-1130 selection.
    add("rvw-0999", "c1_tree", ["{TMP}/candidates"], _c1_tree())
    add("rvw-0999", "control_baseline_only", ["{TMP}/candidates"],
        [_copy(VALIDATIONS["control_baseline"], "candidates/shape_baseline/validation.json")])
    add("rvw-0999", "empty_tree", ["{TMP}/candidates"], [_mkdir("candidates")])
    add("rvw-0999", "nonfinite_values", ["{TMP}/candidates"],
        [_write("candidates/a/validation.json", '{"restartable": true, "validated_cl": NaN}\n'),
         _write("candidates/b/validation.json", '{"screening_passed": true, "screening_cl": Infinity}\n'),
         _write("candidates/c/validation.json", '{"screening_passed": true, "screening_cl": null}\n'),
         _write("candidates/d/validation.json", '{"screening_passed": true, "screening_cl": 3.3}\n')])
    add("rvw-0999", "invalid_report", ["{TMP}/candidates"], _c1_tree() + [_write("candidates/z/validation.json", "{x\n")])
    for limit in ("1", "3", "30"):
        add("rvw-1074", f"c1_limit_{limit}", ["{TMP}/candidates", limit], _c1_tree())
    add("rvw-1074", "empty_tree", ["{TMP}/candidates", "3"], [_mkdir("candidates")])
    add("rvw-1074", "skips_invalid_reports", ["{TMP}/candidates", "3"],
        _c1_tree() + [_write("candidates/z/validation.json", "{x\n"),
                      _write("candidates/y/validation.json", '{"screening_passed": true, "screening_cl": "abc"}\n'),
                      _write("candidates/w/validation.json", '{"screening_passed": false, "screening_cl": 9.0}\n')])
    add("rvw-1130", "c1_tree", ["{TMP}/candidates"], _c1_tree())
    add("rvw-1130", "c1_tree_without_state", ["{TMP}/candidates"], _c1_tree(with_state=False))
    add("rvw-1130", "c1_baseline_state_only", ["{TMP}/candidates"],
        _c1_tree(with_state=False) + [_mkdir("candidates/shape_baseline/case_state/polyMesh"),
                                      _mkdir("candidates/shape_baseline/case_state/0")])
    add("rvw-1130", "empty_tree", ["{TMP}/candidates"], [_mkdir("candidates")])

    # rvw-1031 alternate-recovery trigger.
    for label, best, base, gain in (("c1_gain", "3.4043072579828424", REFERENCE_CL, "0.002"),
                                    ("p3mm_small_gain", "3.3953805141113733", REFERENCE_CL, "0.002"),
                                    ("zero_gain_equal", REFERENCE_CL, REFERENCE_CL, "0"),
                                    ("no_candidate", "-inf", REFERENCE_CL, "0.002"),
                                    ("negative_gain", "3.40", REFERENCE_CL, "-0.1")):
        add("rvw-1031", label, [best, base, gain])

    # rvw-1052 recovery report.
    recovery_args = {
        "c1": [REFERENCE_CL, "0.002", "6", "0", "3.4043072579828424", "3.4043072579828424", "6 4 5"],
        "triggered": [REFERENCE_CL, "0.002", "6", "1", "3.3953805141113733", "3.3990000000000000", "6 4"],
        "baseline_only": [REFERENCE_CL, "0.002", "", "0", "-inf", "-inf", ""],
        "non_integer_target": [REFERENCE_CL, "0.002", "6", "0", "3.4", "3.4", "6 x"],
    }
    for label, args in recovery_args.items():
        add("rvw-1052", label, ["{TMP}/recovery.json", *args])

    # rvw-1165 final selection annotation.
    for label in SELECTED + ("m3mm_candidate",):
        for baseline_only in ("0", "1"):
            add("rvw-1165", f"{label}_baseline_only_{baseline_only}",
                ["{TMP}/validation.json", "{TMP}/candidates/selected", baseline_only],
                [_copy(VALIDATIONS[label], "validation.json")])

    # ijw-0137 / 0154 / 0169 control validation.
    for label, args in (("defaults", ["3.5", "0.95"]), ("unit_ratio", ["1.0", "0.95"]),
                        ("nan_ratio", ["nan", "0.95"]), ("zero_boundary", ["3.5", "0"]),
                        ("boundary_above_one", ["3.5", "1.0001"]), ("boundary_one", ["3.5", "1.0"]),
                        ("non_numeric", ["abc", "0.95"])):
        add("ijw-0137", label, args)
    trust_defaults = list(DEFAULT_TRUST) + ["0.5", "1.5", "0.10", "0.75"]
    add("ijw-0154", "defaults", trust_defaults)
    for index, value, label in ((1, "0.004", "main_minimum_above_initial"), (8, "0.5", "aoa_maximum_below_initial"),
                                (10, "0", "zero_rotation_minimum"), (12, "nan", "nan_translation"),
                                (3, "inf", "infinite_flap"), (15, "1.0", "shrink_one"), (16, "1.0", "expand_one"),
                                (17, "0.8", "accept_above_expand"), (17, "-0.1", "negative_accept"),
                                (18, "0.10", "equal_ratios"), (0, "abc", "non_numeric")):
        args = list(trust_defaults)
        args[index] = value
        add("ijw-0154", label, args)
    for value in ("0.02", "0", "-0.01", "nan", "inf", "abc"):
        add("ijw-0169", value, [value])

    # ijw-0704 fairness summary.
    add("ijw-0704", "c1", ["{TMP}/fairness_limit.json"], [_copy("c1/fairness_limit.json", "fairness_limit.json")])
    for label, report in (("null_maximum", {"maximum_selected_ratio": None}), ("empty", {}),
                          ("limited", {"fairness_limited": True, "maximum_selected_ratio": 3.4,
                                       "fairness_rejection_count": 2})):
        add("ijw-0704", label, ["{TMP}/fairness_limit.json"], [_write("fairness_limit.json", _json(report))])

    # ijw-0735 separation-guard record.
    for label, main, flap in (("defaults", "0.30", "0.30"), ("custom", "0.25", "0.35"),
                              ("non_numeric", "abc", "0.30")):
        add("ijw-0735", label, ["{TMP}/separation_guard.json", main, flap])
    add("ijw-0735", "overwrites_c1_record", ["{TMP}/separation_guard.json", "0.30", "0.30"],
        [_copy("c1/separation_guard.json", "separation_guard.json")])

    # ijw-0760 trust-window update.
    for label, source in MODEL_AGREEMENTS.items():
        add("ijw-0760", label, ["{TMP}/model_agreement.json", *DEFAULT_TRUST, "0.5", "1.5"],
            [_copy(source, "model_agreement.json")])
    for label, report in (("keep", {"decision": "keep", "agreement_ratio": 0.4}),
                          ("expand_at_cap", {"decision": "expand", "agreement_ratio": 1.0}),
                          ("unknown_decision", {"decision": "grow"}),
                          ("missing_decision", {"agreement_ratio": 0.4})):
        add("ijw-0760", label, ["{TMP}/model_agreement.json", *DEFAULT_TRUST, "0.5", "1.5"],
            [_write("model_agreement.json", _json(report))])
    shrunk = list(DEFAULT_TRUST)
    shrunk[0] = "0.000375"
    add("ijw-0760", "shrink_at_floor", ["{TMP}/model_agreement.json", *shrunk, "0.5", "1.5"],
        [_copy(MODEL_AGREEMENTS["control"], "model_agreement.json")])
    invalid = list(DEFAULT_TRUST)
    invalid[0] = "0.1"
    add("ijw-0760", "radius_outside_window", ["{TMP}/model_agreement.json", *invalid, "0.5", "1.5"],
        [_copy(MODEL_AGREEMENTS["control"], "model_agreement.json")])

    # ijw-0800 / 0814 / 0820 / 0826 fields of captured JSON text.
    add("ijw-0800", "c1", ["@text:c1/shape_window.json"])
    add("ijw-0800", "active_true", ['{"shape_window_active": true}'])
    add("ijw-0800", "missing_key", ['{"other": 1}'])
    add("ijw-0814", "c1", ["@text:c1/design_envelope.json"])
    add("ijw-0814", "expanded_true", ['{"envelope_expanded": true, "aoa_max": 24.0, "flap_max": 60.0}'])
    add("ijw-0814", "invalid_json", ["not json"])
    for heredoc in ("ijw-0820", "ijw-0826"):
        add(heredoc, "c1", ["@text:c1/design_envelope.json"])
        add(heredoc, "expanded", ['{"envelope_expanded": true, "aoa_max": 24.0, "flap_max": 60.0}'])
        add(heredoc, "integer_limits", ['{"aoa_max": 22, "flap_max": 50}'])

    # ijw-0832 / 0853 cycle bookkeeping.
    for label, previous, current in (("first_cycle", "", "3.4043072579828424"),
                                     ("gain", REFERENCE_CL, "3.4043072579828424"),
                                     ("loss", "3.4043072579828424", "3.3953805141113733"),
                                     ("tiny", "3.39469315", "3.394693148763606"),
                                     ("nan_current", REFERENCE_CL, "nan"),
                                     ("non_numeric_previous", "abc", "3.4")):
        add("ijw-0832", label, [previous, current])
    for label, improvement, tolerance in (("nan", "nan", "0.002"), ("gain", "0.009614109219236", "0.002"),
                                          ("small", "0.001", "0.002"), ("loss", "-0.0089", "0.002"),
                                          ("equal", "0.002", "0.002"), ("exponent", "-1e-05", "0.002")):
        add("ijw-0853", label, [improvement, tolerance])
    return cases
