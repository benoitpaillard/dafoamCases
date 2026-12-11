#!/usr/bin/env python3
"""Fixed-connectivity derivative experiments (adaptive-topology T07).

Scaled directional finite differences on the **October 5 snappy mesh, deformed
only by pyGeo + IDWarp** (never remeshed), compared with the adjoint totals of
the same model. Every design evaluation starts a fresh process from the same
verified primary seed (October 5 ``case_state``), evaluates both scenarios
(``high_lift`` and ``stall_probe``) with residual-only stopping, and records the
physical design-variable increments actually applied.

The module is standard-library only (it also runs with the solver host's
``python3`` inside a study ``prepare`` step). Functions that touch OpenMDAO are
duck-typed and import nothing heavy at module import time.

Subcommands (``python3 post/topology/derivatives.py <command> -h``):

``build-design``    write/check the frozen experiment design (the scientific contract)
``build-manifest``  write/check ``studies/adaptive_topology/derivatives.json`` (T06 launcher manifest)
``plan``            a-priori signal/noise table from the saved October 5 CL adjoint
``mapping``         offline FFD/shape-function mapping report from the pinned FFD file
``prepare-case``    (study prepare, host) pinned CAD/FFD, seed identity and the DV point file
``run-case``        (study container) run the derivative solve, parse and qualify it
``collect-inputs``  (gate prepare, host) copy hash-verified sibling results into the gate workdir
``gate``            (gate container) assess one phase; exit 4 stops later phases
``analyze``         offline assessment of a collected study (``launch_topology_study.py --collect``)

Nothing here launches a study, a mesher or a remote command by itself.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

POST = Path(__file__).resolve().parents[1]
ROOT = POST.parent
if str(POST) not in sys.path:
    sys.path.insert(0, str(POST))
from topology import identity  # noqa: E402

SCHEMA_VERSION = 1
DESIGN_PATH = "studies/adaptive_topology/derivatives_design.json"
MANIFEST_PATH = "studies/adaptive_topology/derivatives.json"
POLICY_PATH = "studies/adaptive_topology/policy_frozen.json"
EXIT_OK, EXIT_DIAGNOSTIC, EXIT_FAILED, EXIT_USAGE = 0, 4, 5, 2
SQRT2 = math.sqrt(2.0)

# Design-variable groups of runScript.py, in physical units. patchV index 0 is
# the fixed 50 m/s velocity magnitude; only index 1 (AOA, deg) is a design var.
DV_SIZES = {"patchV": 2, "flapRotation": 1, "flapTranslation": 2, "mainShape": 14, "flapShape": 10}
DV_UNITS = {"patchV": "deg (index 1; index 0 is the fixed velocity)", "flapRotation": "deg",
            "flapTranslation": "m", "mainShape": "m (FFD control-point displacement)",
            "flapShape": "m (FFD control-point displacement)"}
DV_ACTIVE = {"patchV": [1], "flapRotation": [0], "flapTranslation": [0, 1],
             "mainShape": list(range(14)), "flapShape": list(range(10))}
FFD_STREAMWISE = {"mainShape": 8, "flapShape": 6}
FFD_VOLUME = {"mainShape": 0, "flapShape": 1}
SOLVER_LOG = "logs/derivative_solver.log"
DETERMINISTIC_RELATIVE_FLOOR = 1.0e-10

# ----------------------------------------------------------------- frozen inputs
# Saved October 5 CL adjoint (physical units, dCL per DV unit). Planning and a
# consistency diagnostic only: agreement between adjoint runs is not
# independent derivative verification (policy_frozen.json).
OCT5_CL_GRADIENT = {
    "patchV": [0.01289891],
    "flapRotation": [0.03219143],
    "flapTranslation": [0.65448782, -6.59437183],
    "mainShape": [-0.71534038, 0.91041293, 0.17017919, 0.97267058, 0.21909323, 1.12040409, 0.20025232,
                  0.67151477, 0.2372021, 0.21007512, 1.16638868, 1.14351065, -1.82030548, -0.08552451],
    "flapShape": [0.28137139, 0.35767434, 0.42277238, 1.27501928, 0.69737817, 1.50812795, -0.04269504,
                  0.56671107, 1.96074581, 0.8387101],
}
OCT5_CL_GRADIENT_SOURCE = {
    "paths": ["handoff_20261009/restart/snappy_control_20261005/candidate/adjoint.log",
              "logs/analysis/snappy_control_20261005/evidence/stages/current_joint_run_20260901T091641Z/"
              "02_joint/remesh_validation/candidates/shape_baseline/adjoint.log"],
    "sha256": "87398cc9e80e3159f4c2d060e08b9d8cd291e610838d50cb819636ae9503ddb0",
    "line": "('high_lift.aero_post.CL', <dv>): array(...) printed by compute_validation_adjoint",
    "units": "dCL per DV unit: 1/deg for patchV[1] and flapRotation, 1/m otherwise",
}
# c1 major-1 accepted step (UNO eval record 7, iteration 4), decoded to physical
# units with that run's optimizer_settings.json scalers. The validated c1
# candidate interpolation_4_0.78125 is 0.78125 times this step.
C1_MAJOR1_DELTA = {
    "patchV": [0.0, 0.06250000000000089],
    "flapRotation": [0.0625],
    "flapTranslation": [6.513961585369756e-05, -0.000125],
    "mainShape": [-0.000625, 0.000625, 0.0004259385861414493, 0.000625, 0.0005483827706027531, 0.000625,
                  0.0005005482520706587, 0.000625, 0.0005936028436744938, 0.0005250449716590073, 0.000625,
                  0.000625, -0.000625, -0.00021450140460279468],
    "flapShape": [0.00031361931732929414, 0.0003989570686686603, 0.0004166666666666667, 0.0004166666666666667,
                  0.0004166666666666667, 0.0004166666666666667, -4.5728510507832e-05, 0.0004166666666666667,
                  0.0004166666666666667, 0.0004166666666666667],
}
C1_FRACTION = 0.78125
C1_SOURCE = {
    "history": "logs/analysis/joint_continuation_c1_20261008/evidence/stages/current_joint_run_20261008T165324Z/"
               "01_joint/OptView.hst",
    "history_sha256": "e68f7956c02c5848a2ffa5fa7664b4617c54ff751d1341d7fd3f530063d7f340",
    "optimizer_settings_sha256": "3666a0f2e284611a55d6bcf28d03a3314a7e82b2ba93de8bc40868c946780c95",
    "records": {"base": "0", "major1": "7 (iter 4, isMajor)"},
    "selected_design": "interpolation_4_0.78125 (export/selected_design.json sha256 "
                       "f083a3a824c7769f85b397478bddf61b2fe4f635608b172dfd3764d392418088)",
    "check": "base AOA 14.822860841358523 + 0.78125 x 0.0625 = 14.871688966358523 (selected_design.json)",
}
TRUST_RADII = {"mainShape": 0.003, "flapShape": 0.002, "patchV": 0.75, "flapRotation": 1.5,
               "flapTranslation": 0.001}
REFERENCE = {
    "checkpoint": "snappy_control_20261005",
    "record": "logs/analysis/snappy_control_20261005/restart_checkpoint.json",
    "record_sha256": "212f7d2dcc946fea7a2ef38222f0b01956da998ddd34a9c27aa52535f5277134",
    "mesh_digest": "0bdba560ca08af6603c294d9053a730ef2c9825c2b6c4f2962aea799e760db2a",
    "mesh_cells": 17096,
    "validated_cl": 3.394693148763606,
    "t01_strict_cl": 3.3946932049038594,
    "aoa_deg": 14.822860841358523,
    "domain_bounding_box_m": [[-8.0, -6.0, 0.0], [12.0, 6.0, 0.1]],
    "case_files": {
        "cad/main.dat": {"source": "handoff/restart/latest_snappy/candidate/cad/main.dat",
                         "sha256": "e2ece26b86a926413a3556a34e091b629ddb8b961936bd43b2786ad7dbff8bbf"},
        "cad/flap.dat": {"source": "handoff/restart/latest_snappy/candidate/cad/flap.dat",
                         "sha256": "4df233ce834b4e581d6844eb4d8d6ac9bdadc25af2703dcabb7afeb49d157251"},
        "cad/geometry.json": {"source": "handoff/restart/latest_snappy/candidate/cad/geometry.json",
                              "sha256": "3d306bfd355e56647aee1f8dd08b009b08946a7c452857fa9af0ff44dd7724c4"},
        "FFD/twoElementFFD.xyz": {"source": "handoff/restart/latest_snappy/candidate/FFD/twoElementFFD.xyz",
                                  "sha256": "d50205651d6133c694cb4d3bed85a6565ed3ffdb76dc30ff9ae7ee8b2f4db408"},
    },
}
IMAGE = {"tag": "dafoam/opt-packages:v5.1.0-geograd-stallguard-gmsh",
         "id": "sha256:9ad739b9ae4c3b75528726ae22302f628b7f76121e83092dbd10cdca0f0c92eb"}
MESH_QUALITY = {"checkMeshThreshold": {"maxAspectRatio": 5000.0, "maxNonOrth": 75.0, "maxSkewness": 8.0},
                "MESH_SKEWNESS_MAX": 7.5, "MESH_NONORTHO_MAX": 74.0}
SOLVER_ENV = {
    "PRIMAL_STOP_POLICY": "residual", "PRIMAL_MODE": "strict", "PRIMAL_HISTORY_INTERVAL": "20",
    "OPT_STAGE": "joint", "BASELINE_AOA": repr(REFERENCE["aoa_deg"]),
    "MAIN_SHAPE_BOUND": "0.003", "FLAP_SHAPE_BOUND": "0.002", "LOCAL_AOA_TRUST_DEG": "0.75",
    "LOCAL_FLAP_ROTATION_TRUST_DEG": "1.5", "LOCAL_FLAP_TRANSLATION_TRUST_M": "0.001",
    "PROFILE_FAIRNESS_REFERENCE_DIR": "reference/analytic_cad", "ENABLE_SEPARATION_CONSTRAINT": "1",
    "ENABLE_STALL_SLOPE_CONSTRAINT": "1", "SEPARATION_MEASURE_MODE": "separatedAreaFraction",
    "STALL_PROBE_DELTA_DEG": "1.0", "MESH_SKEWNESS_MAX": "7.5", "MESH_NONORTHO_MAX": "74.0",
    "WRITE_DEFORMED_FFDS": "0",
}
GEOMETRIC_VECTOR_RESPONSES = {
    "geometry.mainThickness": 50, "geometry.flapThickness": 36, "geometry.mainVolume": 1,
    "geometry.flapVolume": 1, "geometry.mainCumulativeFairness": 2, "geometry.flapCumulativeFairness": 2,
    "main_fairness.lower_second_difference": 6, "main_fairness.upper_second_difference": 6,
    "flap_fairness.lower_second_difference": 4, "flap_fairness.upper_second_difference": 4,
}


# ------------------------------------------------------------------ basic I/O

def utc_now():
    return datetime.now(timezone.utc).isoformat()


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def plain(value):
    """JSON-safe copy of solver values. NumPy arrays of any stride/dtype go through ``tolist``; non-finite -> None."""
    if value is None or isinstance(value, (bool, str)):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, complex):
        return plain(value.real) if value.imag == 0 else [plain(value.real), plain(value.imag)]
    if isinstance(value, dict):
        return {("|".join(str(p) for p in key) if isinstance(key, tuple) else str(key)): plain(item)
                for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [plain(item) for item in value]
    tolist = getattr(value, "tolist", None)
    if callable(tolist):
        return plain(tolist())
    item = getattr(value, "item", None)
    if callable(item):
        return plain(item())
    return str(value)


def dumps(data):
    return json.dumps(plain(data), indent=2, sort_keys=True, allow_nan=False) + "\n"


def write_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp-{os.getpid()}")
    temporary.write_text(dumps(data))
    os.replace(temporary, path)
    return path


def read_json(path):
    return json.loads(Path(path).read_text())


def flat(values):
    """Float list of a scalar or nested numeric list (None stays None)."""
    if values is None:
        return None
    if isinstance(values, (int, float)) and not isinstance(values, bool):
        return [float(values)]
    out = []
    for item in values:
        sub = flat(item)
        if sub is None:
            return None
        out.extend(sub)
    return out


# --------------------------------------------------------------- design (frozen)

def unit_vector(group, index):
    vector = [0.0] * DV_SIZES[group]
    vector[index] = 1.0
    return vector


def trust_norm(components):
    """Normalised trust utilisation max_i |v_i| / r_i over active components (policy_frozen.json definition)."""
    value = 0.0
    for group, vector in components.items():
        for index in DV_ACTIVE[group]:
            value = max(value, abs(vector[index]) / TRUST_RADII[group])
    return value


def c1_components():
    step = {group: [C1_FRACTION * v for v in vector] for group, vector in C1_MAJOR1_DELTA.items()}
    norm = trust_norm(step)
    return {group: [v / norm for v in vector] for group, vector in step.items()}, step, norm


def directional_derivative(gradient, components):
    """g . d for a gradient given per DV group over *active* components (patchV: AOA only)."""
    total = 0.0
    for group, vector in components.items():
        values = gradient.get(group)
        if values is None:
            continue
        active = DV_ACTIVE[group]
        if len(values) != len(active):
            raise ValueError(f"gradient {group} has {len(values)} entries; expected {len(active)}")
        total += sum(g * vector[i] for g, i in zip(values, active))
    return total


def default_design():
    """The frozen T07 experiment design (also written to DESIGN_PATH; tests check they agree)."""
    c1_unit, c1_step, c1_norm = c1_components()
    directions = [
        {"id": "main10", "phase": "main10", "label": "mainShape[10]: FFD (6,0,*) lower face near the main TE",
         "components": {"mainShape": unit_vector("mainShape", 10)}, "h_unit": "m", "steps": [7.5e-4, 1.5e-3, 3.0e-3],
         "rationale": "Prescribed first direction (plan T07, findings 21/23): +/-0.75, 1.5, 3 mm, smallest pair first."},
        {"id": "flap5", "phase": "flap5", "label": "flapShape[5]: FFD (3,1,*) flap upper face, aft-middle",
         "components": {"flapShape": unit_vector("flapShape", 5)}, "h_unit": "m", "steps": [5.0e-4, 1.0e-3, 2.0e-3],
         "rationale": "Interior flap coordinate with the largest October 5 dCL (1.508 1/m); 1/4, 1/2, 1 x the 2 mm "
                      "flap trust radius."},
        {"id": "aoa", "phase": "aoa", "label": "angle of attack patchV[1]",
         "components": {"patchV": [0.0, 1.0]}, "h_unit": "deg", "steps": [0.0625, 0.125, 0.25],
         "rationale": "dCL/dAOA 0.0129/deg against a 0.029 one-degree secant implies curvature ~-0.032/deg^2 and a "
                      "lift maximum ~0.4 deg above the operating point; steps stay on the rising side."},
        {"id": "flap_rotation", "phase": "flap-rotation", "label": "flapRotation (positive = flap down)",
         "components": {"flapRotation": [1.0]}, "h_unit": "deg", "steps": [0.125, 0.25, 0.5],
         "rationale": "dCL 0.032/deg; 0.5 deg moves the flap TE ~2.7 mm, a moderate IDWarp deformation."},
        {"id": "flap_tx", "phase": "flap-tx", "label": "flapTranslation x",
         "components": {"flapTranslation": [1.0, 0.0]}, "h_unit": "m", "steps": [5.0e-4, 1.0e-3, 2.0e-3],
         "rationale": "Weakest planned slope (0.654 1/m): the smallest pair still gives a central difference 1.5x "
                      "the meaningful-signal threshold."},
        {"id": "flap_ty", "phase": "flap-ty", "label": "flapTranslation y",
         "components": {"flapTranslation": [0.0, 1.0]}, "h_unit": "m", "steps": [2.5e-4, 5.0e-4, 1.0e-3],
         "rationale": "Strong slope (-6.59 1/m) and slot-clearance coupling; 1/4, 1/2, 1 x the 1 mm trust radius."},
        {"id": "c1", "phase": "c1", "label": "c1 step, normalised to unit trust utilisation",
         "components": c1_unit, "h_unit": "dimensionless trust utilisation", "steps": [0.04, 0.08, 0.16],
         "rationale": f"d = v / max_i(|v_i|/r_i) with v = {C1_FRACTION} x the c1 major-1 step (the validated "
                      f"candidate); |v|_T = {c1_norm:.12g}, so h = 0.16 is 0.983 x the validated c1 step.",
         "physical_step_at_h1": c1_step, "trust_norm_of_c1_step": c1_norm},
    ]
    for direction in directions:
        slope = directional_derivative(OCT5_CL_GRADIENT, direction["components"])
        direction["planned_cl_slope"] = slope
        direction["signal_plan"] = [
            {"h": h, "predicted_cl_central_difference": abs(slope) * 2 * h,
             "meaningful_threshold": 10 * SQRT2 * 3.0e-5,
             "noise_to_signal": SQRT2 * 3.0e-5 / max(abs(slope) * 2 * h, 1e-300),
             "meaningful": abs(slope) * 2 * h >= 10 * SQRT2 * 3.0e-5}
            for h in direction["steps"]]
    responses = [
        {"id": "cl", "name": "high_lift.aero_post.CL", "kind": "cfd", "role": "objective", "unit": "CL",
         "noise_prior": 3.0e-5, "noise_prior_source": "policy u_CL_path", "requirement": "verified",
         "stop_on_clear_disagreement": True, "bound": None},
        {"id": "stall_margin", "name": "stall_margin.value", "kind": "cfd", "role": "stall-probe lift-slope margin",
         "unit": "CL", "noise_prior": SQRT2 * 3.0e-5,
         "noise_prior_source": "difference of two independently converged CL values, sqrt(2) u_CL_path",
         "requirement": "verified_or_inactive_consistent", "stop_on_clear_disagreement": True,
         "bound": {"lower": 0.0, "scaler": 10.0}},
        {"id": "main_separation", "name": "high_lift.aero_post.mainSeparation", "kind": "cfd",
         "role": "custom separation (main)", "unit": "area fraction", "noise_prior": None,
         "noise_prior_source": "measured by the noise cases", "requirement": "verified_or_inactive_consistent",
         "stop_on_clear_disagreement": False, "bound": {"upper": 0.30, "scaler": 1 / 0.30}},
        {"id": "flap_separation", "name": "high_lift.aero_post.flapSeparation", "kind": "cfd",
         "role": "custom separation (flap)", "unit": "area fraction", "noise_prior": None,
         "noise_prior_source": "measured by the noise cases", "requirement": "verified_or_inactive_consistent",
         "stop_on_clear_disagreement": False, "bound": {"upper": 0.30, "scaler": 1 / 0.30}},
        {"id": "slot_ks", "name": "geometry.slotGeoGrad_KS", "kind": "geometric", "role": "slot clearance (GeoGrad KS)",
         "unit": "KS distance metric", "noise_prior": None, "requirement": "verified_or_exact_zero",
         "stop_on_clear_disagreement": False, "bound": {"upper": 2.8406e-2, "scaler": 40.0}},
        {"id": "slot_perimeter", "name": "geometry.slotGeoGrad_perim", "kind": "geometric",
         "role": "slot intersection perimeter", "unit": "m", "noise_prior": None,
         "requirement": "verified_or_exact_zero", "stop_on_clear_disagreement": False,
         "bound": {"upper": 0.0, "scaler": 10.0}},
    ]
    for name, size in GEOMETRIC_VECTOR_RESPONSES.items():
        responses.append({"id": name.replace(".", "_").lower(), "name": name, "kind": "geometric", "size": size,
                          "role": "geometric constraint", "unit": "ratio or m", "noise_prior": None,
                          "requirement": "verified_or_exact_zero", "stop_on_clear_disagreement": False,
                          "bound": "driver metadata (cumulative bounds)"})
    for name, bound in (("high_lift.aero_post.skewness", 7.5), ("high_lift.aero_post.nonOrtho", 74.0)):
        responses.append({"id": name.rsplit(".", 1)[1].lower(), "name": name, "kind": "mesh_quality",
                          "role": "deformed-mesh quality KS (optimizer constraint)", "unit": "KS metric",
                          "noise_prior": None, "requirement": "monitored", "stop_on_clear_disagreement": False,
                          "bound": {"upper": bound}})
    evaluations = 1 + 2 * 2 + sum(2 * len(d["steps"]) for d in directions)
    policy = read_json(ROOT / POLICY_PATH)
    deriv = policy["derivative_verification"]
    numerics = policy["numerics"]
    return {
        "schema_version": SCHEMA_VERSION,
        "name": "fixed-connectivity-derivatives",
        "version": "1.0.0",
        "status": "frozen_T07",
        "frozen_by": {"task_id": "T07", "attempt_id": "20261110T135628Z_66d988",
                      "plan_id": "adaptive_topology_20261009", "date": "2026-11-10"},
        "purpose": "Independent scaled directional finite-difference and Taylor checks of the adjoint objective and "
                   "critical constraint derivatives on fixed connectivity. Not a lift result, not a mesh-recipe "
                   "test and not a replacement for snappy validation.",
        "policy": {"path": POLICY_PATH, "sha256": sha256_file(ROOT / POLICY_PATH),
                   "policy_version": policy["policy_version"]},
        "reference": REFERENCE,
        "image": IMAGE,
        "mesh_mode": {
            "kind": "fixed_connectivity_idwarp",
            "description": "The verified October 5 polyMesh is restored in a fresh workdir for every case. pyGeo moves "
                           "the design surfaces and IDWarp deforms the volume coordinates in memory; faces, owner, "
                           "neighbour, boundary and the on-disk points never change. No snappyHexMesh, blockMesh or "
                           "mapFields runs anywhere in this study.",
            "fresh_remesh": False,
            "connectivity_check": "constant/polyMesh directory digest and connectivity hash equal the checkpoint "
                                  "before and after each solve",
            "mesh_quality_gates": {**MESH_QUALITY, "rule": "DAFoam checkMesh on every deformed mesh before every solve "
                                   "must print 'Mesh OK.' with unchanged thresholds; the optimizer KS limits are "
                                   "recorded (a violation flags but does not invalidate a converged solve)."},
            "farfield_protection": "The printed domain bounding box of every deformed mesh must equal the reference "
                                   "box (farfield and both symmetry planes); design-surface motion must stay in-plane "
                                   "(|dz| <= 1e-12 m); the 'Boundary openness' and volume checks must pass.",
            "seed": "Each design evaluation is a fresh process from the verified October 5 primary seed (0/ and "
                    "polyMesh, checked against the checkpoint record). +h and -h therefore start from identical "
                    "states; the stall probe follows the high-lift solve in the same fixed order.",
        },
        "solver": {
            "task": "runScript.py -task derivative_point | derivative_totals (via workflow.sh run_mpi)",
            "stop_policy": "residual", "residual_tolerance": 1.0e-7,
            "iteration_cap": numerics["diagnostic_iteration_cap"]["value"], "cap_kind": "diagnostic",
            "production_cap_unchanged": numerics["production_iteration_cap"]["value"],
            "cap_rationale": "Recorded diagnostic cap (policy numerics.diagnostic_iteration_cap) so residual-only "
                             "derivative evidence is not truncated by the production optimizer budget. "
                             "system/controlDict and every production default stay at 4000.",
            "scenario_primals_per_evaluation": 2, "ranks": 16, "env": SOLVER_ENV,
            "base_design_variables": "patchV=[50, BASELINE_AOA]; flapRotation, flapTranslation, mainShape, "
                                     "flapShape = 0 (the checkpoint geometry)",
        },
        "design_variables": {group: {"size": DV_SIZES[group], "active": DV_ACTIVE[group], "unit": DV_UNITS[group],
                                     "trust_radius_initial": TRUST_RADII[group]} for group in DV_SIZES},
        "responses": responses,
        "noise": {
            "per_solve_noise": "u_R = max(prior, measured range of the residual-converged noise set); a smaller "
                               "measurement never loosens a prior (policy).",
            "noise_set": ["base (from the seed)", "noise-main10-h3p leg 2: x0 restarted from the +3 mm state",
                          "noise-main10-h3m leg 2: x0 restarted from the -3 mm state"],
            "deterministic_floor": f"geometric and mesh-quality responses: u_R = {DETERMINISTIC_RELATIVE_FLOOR} x "
                                   "max(1, |R|) (round-off allowance)",
            "branch_suspect": "measured range > 10 x prior is reported for review; u_R still follows the policy",
            "identical_start_checks": ["noise legs 1 repeat main10-h3p/h3m from the same seed",
                                       "adjoint-task primal repeats base"],
            "identical_start_limit": numerics["same_model_repeatability_target_abs"]["value"],
        },
        "acceptance": {
            "source": "policy_frozen.json derivative_verification (unchanged numbers)",
            "coverage_factor_k": policy["uncertainty_model"]["coverage_factor_k"]["value"],
            "fd_estimate": deriv["fd_estimate"] + "; with actual applied increments h+ and h-: "
                                                  "D = [R(h+) - R(h-)] / (h+ - h-)",
            "fd_noise": deriv["fd_noise"]["formula"], "fd_truncation": deriv["fd_truncation"]["formula"],
            "u_D": deriv["u_D"], "meaningful_signal": deriv["meaningful_signal"]["definition"],
            "meaningful_rule": deriv["meaningful_component_rule"],
            "near_zero_rule": deriv["near_zero_component_rule"],
            "relative_error_target": numerics["gradient_relative_error_target"]["value"],
            "relative_error_ceiling": numerics["gradient_relative_error_ceiling"]["value"],
            "noise_to_signal_max": numerics["gradient_noise_to_signal_max"]["value"],
            "taylor": {"remainder": deriv["taylor_test"]["remainder"],
                       "noise_floor": "3 sqrt(2) u_R; points below it are excluded from the slope fit",
                       "order_band": deriv["taylor_test"]["provisional_order_band"],
                       "minimum_resolved_step_sizes": 2,
                       "unresolved": "fewer than two resolved step sizes: Taylor test not passed (CFD responses)"},
            "verification_levels": "Levels whose truncation estimate e_trunc(h) = (4/3)|D(h) - D(h/2)| exists (the "
                                   "two larger steps) can verify; the smallest pair has noise only and can support "
                                   "or contradict but not verify.",
            "deterministic_interpretation": "T07 freeze for geometric/mesh-quality responses only (round-off noise): "
                                            "remainders entirely below the floor mean exact linearity and pass the "
                                            "Taylor test; |g.d| and |D| both below the floor is 'consistent_zero'. "
                                            "Not applied to CFD responses.",
            "activity": "A constraint component is active when its optimizer-scaled slack |scaler| x (bound - value) "
                        "<= 0.05 at the base point (provisional, recorded); a component at its bound with an "
                        "identically zero adjoint row (e.g. a zero intersection perimeter) is an inactive indicator.",
            "requirements": {
                "verified": "status must be 'verified'",
                "verified_or_inactive_consistent": "verified; or an inactive component that is "
                                                   "'consistent_unresolved' (policy near-zero rule) or 'inconclusive' "
                                                   "with |g.d - D| <= k u_D at every level (no disagreement within "
                                                   "the uncertainty). An active component must verify. Statuses are "
                                                   "unchanged; this is a T07 proposal T09 may tighten.",
                "verified_or_exact_zero": "every component verified or consistent_zero (deterministic)",
                "monitored": "reported only",
            },
            "clear_disagreement": "status 'fail' at a level with a truncation estimate, at every available level, a "
                                  "meaningful sign mismatch, or a near-zero disagreement (adjoint meaningful, FD "
                                  "slope within noise of zero)",
            "decision_owner": "T09 independently recomputes and decides the scientific gate; this design only fixes "
                              "the experiment, its data and the stop rule.",
        },
        "reference_cl_adjoint": {"source": OCT5_CL_GRADIENT_SOURCE, "gradient": OCT5_CL_GRADIENT},
        "c1": {"source": C1_SOURCE, "major1_delta": C1_MAJOR1_DELTA, "fraction": C1_FRACTION,
               "trust_radii": TRUST_RADII},
        "directions": directions,
        "budget": {
            "max_design_evaluations": 48, "design_evaluations": evaluations,
            "count": "base 1 + noise cases 2 x 2 legs + 7 directions x 3 levels x 2 signs",
            "adjoint_tasks": 1, "adjoint_task_primal_evaluations": 1,
            "scenario_primals_per_evaluation": 2, "job_wall_cap_seconds": 21600,
            "wall_seconds": {"evaluation": 330, "noise": 600, "adjoint": 1200, "gate": 180},
            "max_attempts_per_case": 1,
            "timing_basis": "T01/task 1.6: ~10,900 primal iterations plus an adjoint in 183-246 s at 16 ranks "
                            "(<=0.018 s/iteration); October 5 strict solve 1245 iterations in ~14.5 s on jony3. "
                            "Two 8000-iteration solves ~190-290 s.",
        },
        "commands": {
            "regenerate": ["python3 post/topology/derivatives.py build-design",
                           "python3 post/topology/derivatives.py build-manifest"],
            "dry_run": "python3 migration/launch_topology_study.py --study " + MANIFEST_PATH +
                       " --label <label> --record logs/remote_<label>.json --dry-run",
            "launch_T08": "python3 migration/launch_topology_study.py --study " + MANIFEST_PATH +
                          " --label {label} --record {record}",
            "resume": "python3 migration/launch_topology_study.py --resume-record logs/remote_<label>.json "
                      "--study " + MANIFEST_PATH,
            "collect": "python3 migration/launch_topology_study.py --collect logs/remote_<label>.json",
            "analyze": "python3 post/topology/derivatives.py analyze --collected "
                       "logs/analysis/adaptive_topology/<label>/collected/<utc> --output "
                       "logs/analysis/adaptive_topology/derivatives/t07_tool_assessment.json",
            "note": "The T07 analyzer output is an aid; T09 recomputes independently and writes "
                    "logs/analysis/adaptive_topology/derivatives/summary.json (the go/no-go gate).",
        },
        "stop_rules": [
            "base or adjoint rejected/failed: stop (no comparison possible)",
            "a phase gate exits 4: stop later phases; completed phases are retained",
            "gate exits 4 on clear disagreement of a stop_on_clear_disagreement response (CL, stall margin) or when "
            "every evaluation of the phase was rejected (systematic failure)",
            "any failed (infrastructure) case stops the study (T06 driver); rejected evaluations are data gaps",
        ],
    }


def validate_design(design):
    """Problems (empty when the design satisfies the T07 contract)."""
    problems = []
    if design.get("schema_version") != SCHEMA_VERSION:
        problems.append("schema_version")
    seen_ids = set()
    for direction in design.get("directions", []):
        did = direction.get("id")
        if did in seen_ids:
            problems.append(f"duplicate direction {did}")
        seen_ids.add(did)
        steps = direction.get("steps", [])
        if len(steps) < 2 or any(not (isinstance(h, (int, float)) and h > 0 and math.isfinite(h)) for h in steps):
            problems.append(f"{did}: needs >=2 positive finite steps")
        elif steps != sorted(steps) or any(abs(b / a - 2.0) > 1e-12 for a, b in zip(steps, steps[1:])):
            problems.append(f"{did}: steps must be smallest first and halve exactly (step-halving ladder)")
        components = direction.get("components", {})
        if not components:
            problems.append(f"{did}: no components")
        for group, vector in components.items():
            if group not in DV_SIZES or len(vector) != DV_SIZES[group]:
                problems.append(f"{did}: bad group {group}")
                continue
            if any(not math.isfinite(v) for v in vector):
                problems.append(f"{did}: non-finite component")
            inactive = [i for i, v in enumerate(vector) if v != 0.0 and i not in DV_ACTIVE[group]]
            if inactive:
                problems.append(f"{did}: moves inactive {group} components {inactive}")
        for item in direction.get("signal_plan", []):
            if not item.get("meaningful"):
                problems.append(f"{did}: planned CL signal at h={item['h']} is below the meaningful threshold")
    budget = design.get("budget", {})
    count = 1 + 2 * 2 + sum(2 * len(d.get("steps", [])) for d in design.get("directions", []))
    if count != budget.get("design_evaluations"):
        problems.append(f"design_evaluations {budget.get('design_evaluations')} != counted {count}")
    if count > 48 or budget.get("max_design_evaluations") != 48:
        problems.append(f"{count} design evaluations exceed the 48 cap")
    solver = design.get("solver", {})
    if solver.get("stop_policy") != "residual" or solver.get("env", {}).get("PRIMAL_STOP_POLICY") != "residual":
        problems.append("derivative solves must be residual-only")
    if solver.get("cap_kind") != "diagnostic" or solver.get("iteration_cap") != 8000 \
            or solver.get("production_cap_unchanged") != 4000:
        problems.append("iteration cap must be the recorded 8000 diagnostic cap (production 4000 unchanged)")
    if design.get("mesh_mode", {}).get("fresh_remesh") is not False:
        problems.append("fresh remeshing inside finite differences is forbidden")
    names = [r["name"] for r in design.get("responses", [])]
    for required in ("high_lift.aero_post.CL", "stall_margin.value", "high_lift.aero_post.mainSeparation",
                     "high_lift.aero_post.flapSeparation", "geometry.slotGeoGrad_KS"):
        if required not in names:
            problems.append(f"missing critical response {required}")
    if [d["id"] for d in design.get("directions", [])][:1] != ["main10"]:
        problems.append("mainShape[10] must be the first direction")
    single = set()
    for direction in design.get("directions", []):
        moved = [g for g, v in direction["components"].items() if any(v)]
        if len(moved) == 1:
            single.add(moved[0])
    for group in DV_SIZES:
        if group not in single:
            problems.append(f"DV group {group} has no single-group direction")
    return problems


def load_design(path=None):
    path = Path(path) if path else ROOT / DESIGN_PATH
    design = read_json(path)
    problems = validate_design(design)
    if problems:
        raise ValueError("Invalid derivative design: " + "; ".join(problems))
    return design


def direction_by_id(design, did):
    for direction in design["directions"]:
        if direction["id"] == did:
            return direction
    raise KeyError(did)


def response_by_name(design):
    return {r["name"]: r for r in design["responses"]}


# --------------------------------------------------------------------- cases

def increments_for(direction, h):
    return {group: [h * v for v in vector] for group, vector in direction["components"].items()}


def case_plan(design):
    """Ordered case specifications (the manifest and every tool derive cases from this)."""
    cases = [
        {"id": "base", "phase": "baseline", "kind": "base",
         "legs": [{"label": "x0", "direction": None, "h": 0.0, "increments": {}}],
         "description": "Base point x0 from the verified seed: R(x0) for Taylor remainders and the first noise sample."},
        {"id": "adjoint", "phase": "baseline", "kind": "adjoint",
         "legs": [{"label": "x0", "direction": None, "h": 0.0, "increments": {}}],
         "description": "Complete optimizer Jacobian at x0 (compute_totals, driver_scaling=False: physical units); "
                        "its primal repeats base from the same seed."},
    ]
    for index, direction in enumerate(design["directions"]):
        phase = direction["phase"]
        for level, h in enumerate(direction["steps"], start=1):
            for sign, tag in ((-1.0, "m"), (1.0, "p")):
                cases.append({"id": f"{direction['id'].replace('_', '-')}-h{level}{tag}", "phase": phase,
                              "kind": "evaluation", "direction": direction["id"], "level": level, "sign": sign,
                              "legs": [{"label": f"{tag}{level}", "direction": direction["id"], "h": sign * h,
                                        "increments": increments_for(direction, sign * h)}],
                              "description": f"{direction['label']}: h = {sign * h:+.6g} {direction['h_unit']}"})
        if index == 0:
            top = direction["steps"][-1]
            for sign, tag in ((1.0, "p"), (-1.0, "m")):
                cases.append({"id": f"noise-{direction['id']}-h{len(direction['steps'])}{tag}", "phase": phase,
                              "kind": "noise", "direction": direction["id"],
                              "legs": [{"label": "repeat", "direction": direction["id"], "h": sign * top,
                                        "increments": increments_for(direction, sign * top)},
                                       {"label": "x0_return", "direction": None, "h": 0.0, "increments": {}}],
                              "description": f"Return path: {sign * top:+.6g} {direction['h_unit']} (identical-start "
                                             "repeat), then x0 restarted from that state (path-noise sample)."})
        cases.append({"id": f"gate-{phase}", "phase": phase, "kind": "gate", "assess": direction["id"],
                      "legs": [], "description": f"Assess {direction['id']} (FD vs adjoint, Taylor, noise); exit 4 "
                                                 "stops later phases on clear disagreement."})
    return cases


def case_by_id(design, cid):
    for case in case_plan(design):
        if case["id"] == cid:
            return case
    raise KeyError(f"unknown derivative case {cid!r}")


def count_design_evaluations(design):
    return sum(len(c["legs"]) for c in case_plan(design) if c["kind"] in ("base", "evaluation", "noise"))


# ------------------------------------------------------------------ manifest

def build_manifest(design, root=ROOT):
    root = Path(root)
    policy = read_json(root / design["policy"]["path"])
    registry = read_json(root / "migration/hosts.json")
    seed_name = design["reference"]["checkpoint"]
    walls = design["budget"]["wall_seconds"]
    cap = design["solver"]["iteration_cap"]
    env = dict(design["solver"]["env"])
    cases_out, phases, stops, order = [], [], [], []
    plan = case_plan(design)
    for case in plan:
        cid, kind = case["id"], case["kind"]
        tool = ["python3", "post/topology/derivatives.py"]
        entry = {"id": cid, "phase": case["phase"], "kind": "command", "description": case["description"]}
        if kind == "gate":
            entry.update({
                "argv": tool + ["gate", "--design", DESIGN_PATH, "--case", cid],
                "prepare": [tool + ["collect-inputs", "--design", DESIGN_PATH, "--case", cid]],
                "depends_on": list(order), "wall_seconds": walls["gate"], "max_attempts": 1, "solver": False,
                "diagnostic_exit_codes": [EXIT_DIAGNOSTIC],
                "outputs": [f"results/{cid}.json", f"results/{cid}_inputs.json"]})
            stops.append({"id": f"stop-after-{cid}", "case": cid, "status_in": ["rejected"], "action": "stop"})
        else:
            wall = walls["adjoint"] if kind == "adjoint" else walls["noise"] if kind == "noise" else walls["evaluation"]
            entry.update({
                "argv": tool + ["run-case", "--design", DESIGN_PATH, "--case", cid],
                "env": env,
                "prepare": [["python3", "post/seed_primary_state.py", "--state-dir", "{checkpoint_dir}",
                             "--record", "{seed_record}", "--case-dir", ".", "--output", f"results/{cid}_seed.json"],
                            tool + ["prepare-case", "--design", DESIGN_PATH, "--case", cid]],
                "checkpoint": seed_name, "wall_seconds": wall, "max_attempts": 1, "solver": True,
                "iteration_cap": cap, "diagnostic_cap": True, "diagnostic_exit_codes": [EXIT_DIAGNOSTIC],
                "outputs": [f"results/{cid}.json", f"results/{cid}_prepare.json", f"results/{cid}_seed.json"]})
            if kind in ("base", "adjoint"):
                stops.append({"id": f"stop-without-{cid}", "case": cid, "status_in": ["rejected", "failed"],
                              "action": "stop"})
        cases_out.append(entry)
        order.append(cid)
        if not phases or phases[-1]["name"] != case["phase"]:
            phases.append({"name": case["phase"], "cases": []})
        phases[-1]["cases"].append(cid)
    total_wall = sum(c["wall_seconds"] * c["max_attempts"] for c in cases_out)
    solver_budget, overhead = 19800, 1800
    if total_wall > solver_budget:
        raise ValueError(f"case wall caps {total_wall}s exceed the solver budget")
    pinned = {DESIGN_PATH: sha256_file(root / DESIGN_PATH)}
    for spec in design["reference"]["case_files"].values():
        pinned[spec["source"]] = spec["sha256"]
    return {
        "schema_version": 1,
        "name": design["name"],
        "version": design["version"],
        "role": "derivatives",
        "description": ("T07 fixed-connectivity derivative study: October 5 snappy mesh deformed by pyGeo + IDWarp "
                        f"only, residual-only solves, {count_design_evaluations(design)} design evaluations "
                        "(<= 48), 1 adjoint task, 7 phase gates, 6 h job cap. Generated by "
                        "'python3 post/topology/derivatives.py build-manifest' from "
                        f"{DESIGN_PATH}; do not edit by hand."),
        "declared_case_count": len(cases_out),
        "limits": {"max_cases": len(cases_out)},
        "policy": {"path": design["policy"]["path"], "sha256": design["policy"]["sha256"]},
        "image": dict(design["image"]),
        "seed": {"checkpoint": seed_name},
        "checkpoints": {seed_name: {"source": "registry_seed", "record": registry["seeds"][seed_name]["record"],
                                    "record_sha256": design["reference"]["record_sha256"]}},
        "recipe": None,
        "pinned_files": dict(sorted(pinned.items())),
        "resources": {"ranks": policy["resources"]["mpi_ranks_requested"]["value"], "mpi_bind_to_cores": True,
                      "omp_threads": 1, "memory_cap_gib": policy["resources"]["memory_cap_max_gib"]["value"],
                      "min_memory_gib": 16, "min_available_ram_gib": 32, "swap": False,
                      "shm_gib": policy["resources"]["shared_memory_gib"]["value"],
                      "min_free_disk_gib": policy["resources"]["min_free_disk_gib"]["value"],
                      "min_free_inodes": policy["resources"]["min_free_inodes"]["value"],
                      "max_snapshot_gib": policy["resources"]["max_snapshot_gib"]["value"], "max_study_gib": 20,
                      "job_budget_seconds": design["budget"]["job_wall_cap_seconds"],
                      "solver_budget_seconds": solver_budget, "overhead_seconds": overhead, "poll_seconds": 30},
        "retries": {"max_attempts_per_case": design["budget"]["max_attempts_per_case"]},
        "per_solve_cap": {"production": policy["numerics"]["production_iteration_cap"]["value"],
                          "diagnostic": policy["numerics"]["diagnostic_iteration_cap"]["value"]},
        "stop_conditions": stops,
        "phases": phases,
        "cases": cases_out,
        "evidence_outputs": [
            {"path": "results/*.json", "kind": "json", "max_bytes": 4000000},
            {"path": "results/*.csv", "kind": "csv", "max_bytes": 2000000},
            {"path": SOLVER_LOG, "kind": "log_tail", "max_bytes": 8 * 2**20, "tail_lines": 600},
            {"path": "logs/primal_stopping_policy.json", "kind": "json", "max_bytes": 200000},
        ],
    }


# -------------------------------------------------------------- FFD mapping

def shape_function_points(group, index):
    """(i, j, pattern) of a runScript.shape_functions DV: interior (i, j) move +y; LE/TE modes move j=0 +y, j=1 -y."""
    n_i = FFD_STREAMWISE[group]
    interior = 2 * (n_i - 2)
    if 0 <= index < interior:
        i, j = index // 2 + 1, index % 2
        return [{"i": i, "j": j, "k": k, "direction": [0.0, 1.0, 0.0]} for k in (0, 1)]
    if index in (interior, interior + 1):
        i = 0 if index == interior else n_i - 1
        return [{"i": i, "j": j, "k": k, "direction": [0.0, 1.0 if j == 0 else -1.0, 0.0]}
                for j in (0, 1) for k in (0, 1)]
    raise IndexError(f"{group}[{index}] does not exist")


def parse_plot3d(text):
    """Blocks of an ASCII multi-block Plot3D file: [{'dims': (ni, nj, nk), 'points': {(i, j, k): (x, y, z)}}]."""
    tokens = text.split()
    count = int(tokens[0])
    dims = [tuple(int(tokens[1 + 3 * b + d]) for d in range(3)) for b in range(count)]
    values = [float(t) for t in tokens[1 + 3 * count:]]
    blocks, offset = [], 0
    for ni, nj, nk in dims:
        n = ni * nj * nk
        xs, ys, zs = (values[offset + c * n: offset + (c + 1) * n] for c in range(3))
        offset += 3 * n
        points = {}
        for k in range(nk):
            for j in range(nj):
                for i in range(ni):
                    p = i + ni * (j + nj * k)
                    points[(i, j, k)] = (xs[p], ys[p], zs[p])
        blocks.append({"dims": (ni, nj, nk), "points": points})
    if offset != len(values):
        raise ValueError("Plot3D value count does not match the block dimensions")
    return blocks


def offline_mapping_report(ffd_text, design=None):
    """Which FFD control points each direction moves, from the pinned FFD file and runScript's shape-function rule."""
    blocks = parse_plot3d(ffd_text)
    report = {"blocks": [{"volume": v, "dims": list(b["dims"])} for v, b in enumerate(blocks)], "shape_dvs": {}}
    for group in ("mainShape", "flapShape"):
        block = blocks[FFD_VOLUME[group]]
        if block["dims"] != (FFD_STREAMWISE[group], 2, 2):
            raise ValueError(f"{group} FFD block dims {block['dims']} differ from runScript's streamwise count")
        lower = [block["points"][(i, 0, 0)][1] for i in range(block["dims"][0])]
        upper = [block["points"][(i, 1, 0)][1] for i in range(block["dims"][0])]
        if group == "mainShape" and not all(lo < up for lo, up in zip(lower, upper)):
            raise ValueError("main FFD j=0 is not the lower face")
        entries = []
        for index in range(DV_SIZES[group]):
            points = shape_function_points(group, index)
            entries.append({"index": index, "points": [
                {**p, "xyz_m": list(block["points"][(p["i"], p["j"], p["k"])])} for p in points]})
        report["shape_dvs"][group] = entries
    if design is not None:
        report["directions"] = {}
        for direction in design["directions"]:
            moved = []
            for group, vector in direction["components"].items():
                if group in FFD_VOLUME:
                    for index, value in enumerate(vector):
                        if value:
                            moved.append({"group": group, "index": index, "weight": value,
                                          "ijk": [[p["i"], p["j"], p["k"]] for p in shape_function_points(group, index)]})
                elif any(vector):
                    moved.append({"group": group, "weight": vector, "effect": {
                        "patchV": "no geometry change (flow angle)", "flapRotation": "rigid flap rotation about flapAxis",
                        "flapTranslation": "rigid flap translation"}[group]})
            report["directions"][direction["id"]] = moved
    return report


def verify_ffd_record(ffd, increments, axis_point, tol_abs=1.0e-10, tol_rel=1.0e-9):
    """Compare pyGeo's actual FFD coefficient displacement with the expected DV mapping (runtime record).

    ``ffd``: {'local_index': [vol0 [i][j][k], vol1 ...], 'shapes': {group: [[[global, [dx,dy,dz]], ...], ...]},
    'orig': [[x,y,z], ...] (only the indices listed under 'moved' or all), 'moved': [[global, dx, dy, dz], ...]}.
    Returns {'status': 'pass'|'fail'|'unavailable', ...}.
    """
    if not ffd or ffd.get("error"):
        return {"status": "unavailable", "reason": (ffd or {}).get("error", "no FFD record")}
    try:
        local = ffd["local_index"]
        shapes = ffd["shapes"]
        orig = {int(k): v for k, v in ffd["orig"].items()}
        moved = {int(row[0]): row[1:4] for row in ffd["moved"]}
    except (KeyError, TypeError, ValueError) as exc:
        return {"status": "unavailable", "reason": f"malformed FFD record: {exc}"}
    problems = []
    # 1. the shape-function definitions equal runScript's (i, j, k) rule
    for group in ("mainShape", "flapShape"):
        volume = local[FFD_VOLUME[group]]
        listed = shapes.get(group, [])
        if len(listed) != DV_SIZES[group]:
            problems.append(f"{group}: {len(listed)} shape functions, expected {DV_SIZES[group]}")
            continue
        for index, shape in enumerate(listed):
            expected = {int(volume[p["i"]][p["j"]][p["k"]]): p["direction"] for p in shape_function_points(group, index)}
            actual = {int(g): [float(v) for v in d] for g, d in shape}
            if set(expected) != set(actual) or any(
                    max(abs(a - b) for a, b in zip(actual[g], expected[g])) > 1e-12 for g in expected):
                problems.append(f"{group}[{index}] maps to {sorted(actual)}; expected {sorted(expected)}")
    # 2. the coefficient displacement equals rigid flap motion plus shape contributions
    expected = {}
    rotation = (increments.get("flapRotation") or [0.0])[0]
    translation = increments.get("flapTranslation") or [0.0, 0.0]
    flap_points = sorted({int(g) for plane in local[1] for row in plane for g in row})
    if rotation or any(translation):
        theta = math.radians(-rotation)        # runScript: rot_z = -flapRotation (positive = flap down)
        c, s = math.cos(theta), math.sin(theta)
        for g in flap_points:
            if g not in orig:
                problems.append(f"original coefficient {g} missing from the record")
                continue
            x, y, z = orig[g]
            dx, dy = x - axis_point[0], y - axis_point[1]
            expected[g] = [axis_point[0] + c * dx - s * dy + translation[0] - x,
                           axis_point[1] + s * dx + c * dy + translation[1] - y, 0.0]
    for group in ("mainShape", "flapShape"):
        for index, value in enumerate(increments.get(group) or []):
            if not value:
                continue
            for g, direction in shapes[group][index]:
                row = expected.setdefault(int(g), [0.0, 0.0, 0.0])
                for axis in range(3):
                    row[axis] += value * float(direction[axis])
    worst = 0.0
    for g in sorted(set(expected) | set(moved)):
        want = expected.get(g, [0.0, 0.0, 0.0])
        got = moved.get(g, [0.0, 0.0, 0.0])
        error = max(abs(a - b) for a, b in zip(got, want))
        scale = max(abs(v) for v in want)
        worst = max(worst, error)
        if error > tol_abs + tol_rel * scale:
            problems.append(f"coefficient {g}: moved {got}, expected {want}")
    return {"status": "fail" if problems else "pass", "problems": problems[:20], "max_abs_error_m": worst,
            "expected_moved": len([g for g, v in expected.items() if any(abs(x) > 0 for x in v)]),
            "actual_moved": len(moved)}


# ------------------------------------------------------- runScript adapters

def require_residual_only(policy):
    if policy.get("name") != "residual" or policy.get("cl_enabled"):
        raise SystemExit("Derivative solves must use PRIMAL_STOP_POLICY=residual (residual-only, no native CL stop).")


def load_point(path):
    point = read_json(path)
    legs = point.get("legs")
    if not isinstance(legs, list) or not legs:
        raise ValueError("point file needs a nonempty legs list")
    for leg in legs:
        for group, vector in leg.get("increments", {}).items():
            if group not in DV_SIZES or len(vector) != DV_SIZES[group]:
                raise ValueError(f"bad increment group {group}")
            if any(not math.isfinite(float(v)) for v in vector):
                raise ValueError("non-finite increment")
            if group == "patchV" and vector[0] != 0.0:
                raise ValueError("the velocity magnitude patchV[0] is not a design variable")
    return point


def leg_values(base, increments):
    """Absolute DV values for one leg: every group is set (a return leg resets to the base)."""
    values = {}
    for group, size in DV_SIZES.items():
        start = [float(v) for v in base[group]]
        if len(start) != size:
            raise ValueError(f"base {group} has {len(start)} entries; expected {size}")
        delta = increments.get(group) or [0.0] * size
        values[group] = [a + float(b) for a, b in zip(start, delta)]
    return values


def _get(problem, name):
    return problem.get_val(name, get_remote=True)


def ffd_state(problem):
    """pyGeo FFD record for the runtime mapping check (never raises)."""
    try:
        import numpy as np
        dvgeo = problem.model.geometry.nom_getDVGeo()
        coef = np.real(np.asarray(dvgeo.FFD.coef))
        orig = np.real(np.asarray(dvgeo.origFFDCoef))
        delta = coef - orig
        moved = [[int(i), *[float(v) for v in delta[i]]] for i in range(delta.shape[0])
                 if float(np.max(np.abs(delta[i]))) > 1e-14]
        local = [np.asarray(dvgeo.getLocalIndex(v)).tolist() for v in (0, 1)]
        shapes = {}
        for group in ("mainShape", "flapShape"):
            shapes[group] = [[[int(k), plain(v)] for k, v in shape.items()] for shape in dvgeo.DV_listLocal[group].shapes]
        return {"local_index": local, "shapes": shapes, "moved": moved,
                "orig": {str(i): [float(v) for v in orig[i]] for i in range(orig.shape[0])},
                "pygeo_values": plain(dvgeo.getValues())}
    except Exception as exc:  # pragma: no cover - depends on the solver image
        return {"error": f"{type(exc).__name__}: {exc}"}


def surface_state(problem):
    """Design-surface displacement summary (in-plane check); never raises."""
    try:
        import numpy as np
        x0 = np.asarray(_get(problem, "geometry.x_aero0_geometry_input"), dtype=float).reshape(-1, 3)
        x1 = np.asarray(_get(problem, "geometry.x_aero0_geometry_output"), dtype=float).reshape(-1, 3)
        delta = x1 - x0
        norm = np.sqrt((delta ** 2).sum(axis=1))
        return {"points": int(x0.shape[0]), "max_displacement_m": float(norm.max()) if norm.size else 0.0,
                "max_abs_dz_m": float(np.abs(delta[:, 2]).max()) if norm.size else 0.0,
                "moved_points": int((norm > 1e-12).sum())}
    except Exception as exc:  # pragma: no cover - depends on the solver image
        return {"error": f"{type(exc).__name__}: {exc}"}


def collect_point(problem, extra_values=()):
    """Unscaled design variables and responses exactly as the optimizer sees them (collective on all ranks).

    ``extra_values`` names additional model outputs (study responses that are not driver responses).
    """
    driver = problem.driver
    record = {"design_variables": plain(driver.get_design_var_values(driver_scaling=False))}
    responses = {}
    responses.update(driver.get_objective_values(driver_scaling=False))
    responses.update(driver.get_constraint_values(driver_scaling=False))
    record["responses"] = plain(responses)
    values = {}
    for name in ("patchV", "flapRotation", "flapTranslation", "mainShape", "flapShape", "high_lift.aero_post.CD",
                 "stall_probe.aero_post.CL", "probe_flow.patchV_probe", "high_lift.aero_post.skewness",
                 *extra_values):
        try:
            values[name] = plain(_get(problem, name))
        except Exception as exc:  # pragma: no cover
            values[name] = {"error": f"{type(exc).__name__}: {exc}"}
    record["values"] = values
    record["ffd"] = ffd_state(problem)
    record["surface"] = surface_state(problem)
    return record


META_KEYS = ("name", "source", "size", "scaler", "adder", "lower", "upper", "equals", "ref", "ref0", "units",
             "indices", "linear", "distributed")


def driver_metadata(problem):
    meta = {}
    for kind, attribute in (("design_vars", "get_design_vars"), ("constraints", "get_constraints"),
                            ("objectives", "get_objectives")):
        try:
            items = getattr(problem.model, attribute)()
            meta[kind] = {str(name): {key: plain(entry.get(key)) for key in META_KEYS if key in entry}
                          for name, entry in items.items()}
        except Exception as exc:  # pragma: no cover
            meta[kind] = {"error": f"{type(exc).__name__}: {exc}"}
    return meta


def plain_totals(totals):
    out = {}
    for of, row in totals.items():
        out[str(of)] = {str(wrt): plain(value) for wrt, value in row.items()}
    return out


def physical_totals(totals, metadata):
    """Convert driver-scaled totals to physical units: dR/dx = dR_s/dx_s * scaler_x / scaler_R."""
    def scaler(entry):
        value = (entry or {}).get("scaler")
        return 1.0 if value is None else value
    responses = {**metadata.get("constraints", {}), **metadata.get("objectives", {})}
    out = {}
    for of, row in totals.items():
        s_r = scaler(responses.get(of))
        out[of] = {}
        for wrt, value in row.items():
            s_x = scaler(metadata.get("design_vars", {}).get(wrt))
            matrix = [list(r) for r in value]
            for i, r in enumerate(matrix):
                sr = s_r[i] if isinstance(s_r, list) else s_r
                for j, v in enumerate(r):
                    sx = s_x[j] if isinstance(s_x, list) else s_x
                    matrix[i][j] = v * sx / sr
            out[of][wrt] = matrix
    return out


# --------------------------------------------------------------- log parsing

NUMBER = r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?"
SOLVE_RE = re.compile(r"^Running Primal Solver\s+(\d+)")
TIME_RE = re.compile(r"^Time\s*=\s*(" + NUMBER + r")\s*$")
CONVERGED_RE = re.compile(r"^Minimal residual\s+(" + NUMBER + r")\s+satisfied the prescribed tolerance\s+(" + NUMBER + r")")
FUNCTION_RE = re.compile(r"^(CL|CD|skewness|nonOrtho|mainSeparation|flapSeparation):\s*(" + NUMBER + r")")
INIT_RE = re.compile(r"^(\w+)\s+initRes:\s*(" + NUMBER + r")")
CONTINUITY_RE = re.compile(r"^Time step continuity errors\s*:\s*sum local\s*=\s*(" + NUMBER + r")")
BBOX_RE = re.compile(r"Overall domain bounding box\s*\((" + NUMBER + r")\s+(" + NUMBER + r")\s+(" + NUMBER +
                     r")\)\s*\((" + NUMBER + r")\s+(" + NUMBER + r")\s+(" + NUMBER + r")\)")
QUALITY_PATTERNS = {
    "max_aspect_ratio": re.compile(r"Max aspect ratio\s*=\s*(" + NUMBER + ")"),
    "max_non_orthogonality": re.compile(r"Mesh non-orthogonality Max:\s*(" + NUMBER + ")"),
    "max_skewness": re.compile(r"Max skewness\s*=\s*(" + NUMBER + ")"),
    "min_volume": re.compile(r"Min volume\s*=\s*(" + NUMBER + ")"),
    "total_volume": re.compile(r"Total volume\s*=\s*(" + NUMBER + ")"),
}
FATAL_MARKERS = ("FOAM FATAL", "Traceback (most recent call last)", "Primal solution failed")
REMESH_MARKERS = ("snappyHexMesh", "blockMesh -", "mapFields", "extrudeMesh")


def _mesh_block(lines):
    text = "\n".join(lines)
    record = {"checked": True, "ok": "Mesh OK." in text, "failed_checks": None, "bounding_box": None,
              "boundary_openness_ok": bool(re.search(r"Boundary openness.*OK", text)),
              "warnings": [line for line in lines if "***" in line][:10]}
    failed = re.search(r"Failed\s+(\d+)\s+mesh checks", text)
    if failed:
        record["ok"] = False
        record["failed_checks"] = int(failed.group(1))
    match = BBOX_RE.search(text)
    if match:
        values = [float(v) for v in match.groups()]
        record["bounding_box"] = [values[:3], values[3:]]
    for key, pattern in QUALITY_PATTERNS.items():
        found = pattern.search(text)
        record[key] = float(found.group(1)) if found else None
    return record


def parse_solver_log(text):
    """Primal solves (in order), each with its preceding mesh-quality check, convergence and final functions."""
    lines = text.splitlines()
    solves, mesh_lines, in_mesh, current = [], [], False, None
    last_mesh = None
    for raw in lines:
        line = raw.strip()
        if line.startswith("Checking mesh quality"):
            in_mesh, mesh_lines = True, [line]
            continue
        if in_mesh:
            mesh_lines.append(line)
            if line.startswith("Mesh OK.") or re.match(r"Failed\s+\d+\s+mesh checks", line):
                in_mesh = False
                last_mesh = _mesh_block(mesh_lines)
            continue
        match = SOLVE_RE.match(line)
        if match:
            current = {"index": int(match.group(1)), "iterations": None, "residual_converged": False,
                       "minimal_residual": None, "tolerance": None, "ended": False, "functions": {},
                       "last_initial_residuals": {}, "last_continuity": None,
                       "mesh_check": last_mesh or {"checked": False, "ok": False}}
            last_mesh = None
            solves.append(current)
            continue
        if current is None or current["ended"]:
            continue
        match = TIME_RE.match(line)
        if match:
            current["iterations"] = int(float(match.group(1)))
            continue
        match = CONVERGED_RE.match(line)
        if match:
            current["residual_converged"] = True
            current["minimal_residual"] = float(match.group(1))
            current["tolerance"] = float(match.group(2))
            continue
        match = FUNCTION_RE.match(line)
        if match:
            current["functions"][match.group(1)] = float(match.group(2))
            continue
        match = INIT_RE.match(line)
        if match:
            current["last_initial_residuals"][match.group(1)] = float(match.group(2))
            continue
        match = CONTINUITY_RE.match(line)
        if match:
            current["last_continuity"] = float(match.group(1))
            continue
        if line == "End":
            current["ended"] = True
    return {"solves": solves,
            "fatal_markers": [m for m in FATAL_MARKERS if m in text],
            "remesh_markers": [m for m in REMESH_MARKERS if m in text]}


def parse_adjoint_log(text):
    reasons = [int(v) for v in re.findall(r"PetscConvergedReason:\s*(-?\d+)", text)]
    iterations = [int(v) for v in re.findall(r"Total iterations:\s*(\d+)", text)]
    completed = text.count("Residual tolerance satisfied, solution finished!")
    ok = bool(reasons) and all(r > 0 for r in reasons) and completed >= len(reasons)
    return {"linear_solves": len(reasons), "reasons": reasons, "gmres_iterations": iterations,
            "completed_markers": completed, "ok": ok}


# ------------------------------------------------------------- case prepare

def prepare_case(design, cid, workdir="."):
    """Host-side preparation after seed_primary_state.py restored polyMesh and 0/ in this fresh workdir."""
    workdir = Path(workdir)
    case = case_by_id(design, cid)
    if case["kind"] == "gate":
        raise ValueError("gate cases use collect-inputs")
    problems, copied = [], {}
    for target, spec in design["reference"]["case_files"].items():
        source = workdir / spec["source"]
        if not source.is_file() or sha256_file(source) != spec["sha256"]:
            problems.append(f"pinned case file {spec['source']} missing or modified")
            continue
        destination = workdir / target
        if destination.exists() and sha256_file(destination) != spec["sha256"]:
            problems.append(f"{target} already exists with other content (not a fresh workdir)")
            continue
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, destination)
        copied[target] = sha256_file(destination)
    geometry = read_json(workdir / "cad/geometry.json") if (workdir / "cad/geometry.json").is_file() else {}
    if abs(float(geometry.get("operating_aoa_deg", float("nan"))) - design["reference"]["aoa_deg"]) > 1e-12:
        problems.append("cad/geometry.json operating AOA differs from the checkpoint record")
    if design["solver"]["env"]["BASELINE_AOA"] != repr(design["reference"]["aoa_deg"]):
        problems.append("BASELINE_AOA does not equal the checkpoint AOA")
    leftovers = [p.name for p in workdir.glob("processor*")] + [p.name for p in workdir.glob("dRdWColoring_*")]
    if leftovers:
        problems.append(f"workdir is not fresh: {leftovers[:4]}")
    mesh = identity.mesh_identity(workdir / "constant/polyMesh")
    fields_digest = identity.directory_digest(workdir / "0")
    if mesh["directory_digest"] != design["reference"]["mesh_digest"]:
        problems.append("restored polyMesh digest differs from the checkpoint mesh digest")
    seed_report = workdir / f"results/{cid}_seed.json"
    seed = read_json(seed_report) if seed_report.is_file() else {}
    if not seed.get("record_verified"):
        problems.append("seed_primary_state.py did not verify the seed against the checkpoint record")
    point = {"schema_version": SCHEMA_VERSION, "case": cid, "kind": case["kind"], "legs": case["legs"]}
    point_path = write_json(workdir / f"results/{cid}_point.json", point)
    record = {"schema_version": SCHEMA_VERSION, "case": cid, "kind": case["kind"], "prepared_at": utc_now(),
              "design_sha256": sha256_file(workdir / DESIGN_PATH) if (workdir / DESIGN_PATH).is_file() else None,
              "case_files": copied,
              "seed": {"mesh_directory_digest": mesh["directory_digest"], "fields_digest": fields_digest,
                       "connectivity_sha256": mesh["connectivity_sha256"],
                       "coordinates_sha256": mesh["coordinates_sha256"], "boundary_sha256": mesh["boundary_sha256"],
                       "counts": mesh["counts"], "record_verified": bool(seed.get("record_verified")),
                       "record_fields": seed.get("fields")},
              "point": {"path": f"results/{cid}_point.json", "sha256": sha256_file(point_path)},
              "python": sys.version.split()[0], "problems": problems, "ok": not problems}
    write_json(workdir / f"results/{cid}_prepare.json", record)
    return record


# ------------------------------------------------------------- case running

def run_solver(workdir, stage, env, log_path, runner=None):
    """Run ``bash workflow.sh <stage>`` (DAFoam's own run_mpi: fresh decomposition, core binding)."""
    if runner is not None:
        return runner(workdir=Path(workdir), stage=stage, env=env, log_path=Path(log_path))
    Path(log_path).parent.mkdir(parents=True, exist_ok=True)
    with open(log_path, "w") as log:
        done = subprocess.run(["bash", "workflow.sh", stage], cwd=str(workdir), env=env, stdout=log,
                              stderr=subprocess.STDOUT)
    return done.returncode


def _close(a, b, rel=1e-12, absolute=1e-12):
    return abs(a - b) <= absolute + rel * max(abs(a), abs(b))


def qualify_leg(design, leg_spec, raw_leg, solves, base, axis_point):
    """Status of one evaluated leg: residual convergence, mesh gates, applied increments and DV mapping."""
    reasons, flags = [], []
    if raw_leg.get("analysis_error"):
        reasons.append("analysis_error: " + str(raw_leg["analysis_error"])[:200])
    cap = design["solver"]["iteration_cap"]
    for scenario, solve in zip(("high_lift", "stall_probe"), solves):
        if solve is None:
            reasons.append(f"{scenario}: no primal solve in the log")
            continue
        if not solve["residual_converged"] or (solve["minimal_residual"] or 1.0) > 1.0e-7:
            reasons.append(f"{scenario}: not residual-converged (iterations {solve['iterations']})")
        if solve["iterations"] is not None and solve["iterations"] > cap:
            reasons.append(f"{scenario}: iterations {solve['iterations']} exceed the cap {cap}")
        mesh = solve["mesh_check"]
        if not mesh.get("ok"):
            reasons.append(f"{scenario}: DAFoam checkMesh did not pass on the deformed mesh")
        box = mesh.get("bounding_box")
        want = design["reference"]["domain_bounding_box_m"]
        if box is None or any(not _close(a, b, 1e-9, 1e-9) for pa, pb in zip(box, want) for a, b in zip(pa, pb)):
            reasons.append(f"{scenario}: domain bounding box {box} differs from the reference (farfield moved)")
    if len([s for s in solves if s is not None]) != 2:
        reasons.append("expected exactly two scenario primals")
    applied = raw_leg.get("values", {})
    expected = leg_values(base, leg_spec["increments"])
    for group in DV_SIZES:
        got = flat(applied.get(group))
        if got is None or len(got) != DV_SIZES[group] or any(not _close(a, b) for a, b in zip(got, expected[group])):
            reasons.append(f"applied {group} {got} differs from requested {expected[group]}")
    mapping = verify_ffd_record(raw_leg.get("ffd"), leg_spec["increments"], axis_point) if axis_point else \
        {"status": "unavailable", "reason": "flap axis point not recorded"}
    if mapping["status"] == "fail":
        reasons.append("dv_mapping_mismatch: " + "; ".join(mapping["problems"][:3]))
    elif mapping["status"] == "unavailable":
        flags.append("dv_mapping_unverified")
    surface = raw_leg.get("surface") or {}
    if surface.get("error"):
        flags.append("surface_displacement_unavailable")
    elif surface.get("max_abs_dz_m", 0.0) > 1e-12:
        reasons.append(f"out-of-plane surface motion {surface['max_abs_dz_m']} m")
    responses = raw_leg.get("responses") or {}
    for name, bound in (("high_lift.aero_post.skewness", MESH_QUALITY["MESH_SKEWNESS_MAX"]),
                        ("high_lift.aero_post.nonOrtho", MESH_QUALITY["MESH_NONORTHO_MAX"])):
        # Skewness is monitored, not a driver constraint (November 11, 2026): fall back to the leg values.
        monitored = (raw_leg.get("values") or {}).get(name)
        value = flat(responses.get(name)) or (flat(monitored) if isinstance(monitored, (list, int, float)) else None)
        if value and value[0] > bound:
            flags.append(f"optimizer mesh constraint {name}={value[0]:.6g} > {bound}")
    hl = solves[0] if solves else None
    cl = flat(responses.get("high_lift.aero_post.CL"))
    if hl and cl and "CL" in hl["functions"] and abs(hl["functions"]["CL"] - cl[0]) > 1e-9 * max(1.0, abs(cl[0])):
        reasons.append("logged final CL differs from the OpenMDAO response")
    return {"status": "rejected" if reasons else "ok", "reasons": reasons, "flags": flags, "dv_mapping": mapping}


def run_case(design, cid, workdir=".", runner=None, environ=None):
    """Container side: solve, parse, qualify and write ``results/<cid>.json``. Returns the exit code."""
    workdir = Path(workdir)
    case = case_by_id(design, cid)
    environ = dict(os.environ if environ is None else environ)
    prepare = read_json(workdir / f"results/{cid}_prepare.json")
    summary = {"schema_version": SCHEMA_VERSION, "case": cid, "kind": case["kind"], "phase": case["phase"],
               "direction": case.get("direction"), "level": case.get("level"), "sign": case.get("sign"),
               "started_at": utc_now(), "seed": prepare.get("seed"), "status": None, "reasons": [], "legs": []}
    if not prepare.get("ok"):
        summary.update(status="failed", reasons=["prepare problems: " + "; ".join(prepare.get("problems", []))])
        write_json(workdir / f"results/{cid}.json", summary)
        return EXIT_FAILED
    for name, value in design["solver"]["env"].items():
        if environ.get(name) != value:
            summary.update(status="failed", reasons=[f"environment {name}={environ.get(name)!r}, expected {value!r}"])
            write_json(workdir / f"results/{cid}.json", summary)
            return EXIT_FAILED
    raw_path = workdir / f"results/{cid}_raw.json"
    environ.update({"DERIVATIVE_POINT_FILE": f"results/{cid}_point.json", "DERIVATIVE_OUTPUT": str(raw_path.relative_to(workdir))})
    stage = "derivative-totals" if case["kind"] == "adjoint" else "derivative-point"
    before = identity.mesh_identity(workdir / "constant/polyMesh")
    code = run_solver(workdir, stage, environ, workdir / SOLVER_LOG, runner)
    after = identity.mesh_identity(workdir / "constant/polyMesh")
    text = (workdir / SOLVER_LOG).read_text(errors="replace") if (workdir / SOLVER_LOG).is_file() else ""
    parsed = parse_solver_log(text)
    summary.update(solver_exit_code=code, finished_at=utc_now(),
                   log={"path": SOLVER_LOG, "sha256": sha256_file(workdir / SOLVER_LOG) if text else None})
    try:
        from extract_primal_history import parse_history, write_csv  # noqa: E402
        with open(workdir / f"results/{cid}_history.csv", "w") as stream:
            write_csv(parse_history(text), stream)
    except Exception as exc:  # history is evidence only, never fatal
        summary["history_error"] = f"{type(exc).__name__}: {exc}"
    if not raw_path.is_file():
        summary.update(status="failed", reasons=[f"solver exited {code} without a result (infrastructure failure)"],
                       fatal_markers=parsed["fatal_markers"])
        write_json(workdir / f"results/{cid}.json", summary)
        return EXIT_FAILED
    raw = read_json(raw_path)
    summary["raw"] = {"path": f"results/{cid}_raw.json", "sha256": sha256_file(raw_path)}
    reasons = []          # case-level: invalidate every leg
    constants = raw.get("constants", {})
    if constants.get("checkMeshThreshold") != MESH_QUALITY["checkMeshThreshold"]:
        summary.update(status="failed", reasons=["DAFoam checkMesh thresholds differ from the frozen values"])
        write_json(workdir / f"results/{cid}.json", summary)
        return EXIT_FAILED
    if raw.get("policy", {}).get("name") != "residual" or raw.get("policy", {}).get("cl_enabled"):
        reasons.append("solver policy is not residual-only")
    if raw.get("policy", {}).get("end_time") != design["solver"]["iteration_cap"]:
        reasons.append(f"solver end_time {raw.get('policy', {}).get('end_time')} is not the recorded cap")
    if before["directory_digest"] != after["directory_digest"] or \
            after["directory_digest"] != design["reference"]["mesh_digest"]:
        reasons.append("constant/polyMesh changed during the solve (connectivity not held)")
    if parsed["remesh_markers"]:
        reasons.append(f"remeshing tool output found in the solver log: {parsed['remesh_markers']}")
    if prepare["seed"]["mesh_directory_digest"] != design["reference"]["mesh_digest"]:
        reasons.append("seed mesh digest mismatch")
    base = raw.get("base_design_variables")
    if base is None:
        reasons.append("solver result lacks base_design_variables")
    solves = parsed["solves"]
    axis = constants.get("flap_axis_point_m")
    if len(solves) != 2 * len(raw.get("legs", [])):
        reasons.append(f"{len(solves)} primal solves in the log for {len(raw.get('legs', []))} legs "
                       "(expected high_lift + stall_probe per leg)")
    case_reasons = list(reasons)
    for number, (spec, raw_leg) in enumerate(zip(case["legs"], raw.get("legs", []))):
        leg_solves = solves[2 * number: 2 * number + 2]
        leg_solves += [None] * (2 - len(leg_solves))
        quality = qualify_leg(design, spec, raw_leg, leg_solves, base, axis) if base else \
            {"status": "rejected", "reasons": ["no base"], "flags": [], "dv_mapping": {}}
        responses = {name: flat(value) for name, value in (raw_leg.get("responses") or {}).items()}
        summary["legs"].append({
            "label": spec["label"], "direction": spec["direction"], "h": spec["h"],
            "increments": spec["increments"], "status": quality["status"], "reasons": quality["reasons"],
            "flags": quality["flags"], "dv_mapping": quality["dv_mapping"], "responses": responses,
            "values": raw_leg.get("values"), "surface": raw_leg.get("surface"),
            "analysis_error": raw_leg.get("analysis_error"),
            "solves": [None if s is None else {k: s[k] for k in ("index", "iterations", "residual_converged",
                                                                  "minimal_residual", "functions", "mesh_check",
                                                                  "last_initial_residuals", "last_continuity")}
                       for s in leg_solves]})
        reasons += [f"{spec['label']}: {r}" for r in quality["reasons"]]
    if len(raw.get("legs", [])) < len(case["legs"]):
        reasons.append(f"only {len(raw.get('legs', []))} of {len(case['legs'])} legs evaluated")
    if case["kind"] == "adjoint":
        adjoint = parse_adjoint_log(text)
        summary["adjoint_solve"] = adjoint
        totals = raw.get("totals")
        if not adjoint["ok"]:
            reasons.append(f"adjoint linear solves did not all converge: reasons {adjoint['reasons']}")
        if not totals or raw.get("totals_driver_scaling") is not False:
            reasons.append("physical (driver_scaling=False) totals missing")
        else:
            missing = [r["name"] for r in design["responses"] if r["name"] not in totals]
            if missing:
                reasons.append(f"totals lack responses {missing[:4]}")
            summary["totals"] = totals
        summary["metadata"] = raw.get("metadata")
    else:
        summary["metadata"] = raw.get("metadata") if case["kind"] == "base" else None
    summary["constants"] = constants
    if code != 0 and not reasons:
        reasons.append(f"solver exited {code}")
        case_reasons.append(f"solver exited {code}")
    if case_reasons:
        for leg in summary["legs"]:
            leg["status"] = "rejected"
            leg["reasons"] = leg["reasons"] + [f"case-level: {r}" for r in case_reasons]
    summary["reasons"] = reasons
    summary["status"] = "rejected" if reasons else "complete"
    write_json(workdir / f"results/{cid}.json", summary)
    return EXIT_DIAGNOSTIC if reasons else EXIT_OK


# --------------------------------------------------- result loading (gates)

def study_root_of(workdir):
    """Study root of a T06 isolated workdir (<root>/study/work/<case>-a<N>), verified."""
    workdir = Path(workdir).resolve()
    root = workdir.parents[2] if len(workdir.parents) >= 3 else None
    if root is None or workdir.parent.name != "work" or workdir.parents[1].name != "study" \
            or not (root / "study/cases").is_dir():
        raise ValueError(f"{workdir} is not a T06 study workdir")
    return root


def collect_inputs(design, cid, workdir="."):
    """Copy hash-verified results of every earlier derivative case into ``inputs/`` (gate prepare, host)."""
    workdir = Path(workdir)
    root = study_root_of(workdir)
    plan = [c["id"] for c in case_plan(design)]
    if cid not in plan:
        raise KeyError(cid)
    index = {"schema_version": SCHEMA_VERSION, "gate": cid, "collected_at": utc_now(), "cases": {}}
    problems = []
    for other in plan[:plan.index(cid)]:
        status_path = root / "study/cases" / other / "status.json"
        if not status_path.is_file():
            index["cases"][other] = {"status": "not_started"}
            continue
        record = read_json(status_path)
        entry = {"status": record.get("status"), "files": []}
        target = workdir / "inputs/study/cases" / other / "status.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(status_path, target)
        attempts = record.get("attempts") or []
        if record.get("status") in ("complete", "rejected") and attempts:
            for item in attempts[-1].get("evidence", []):
                source = root / item["path"]
                if not source.is_file() or sha256_file(source) != item["sha256"]:
                    problems.append(f"{other}: evidence {item['path']} missing or modified")
                    continue
                destination = workdir / "inputs" / item["path"]
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, destination)
                entry["files"].append(item)
        index["cases"][other] = entry
    index["problems"] = problems
    write_json(workdir / f"results/{cid}_inputs.json", index)
    if problems:
        raise ValueError("; ".join(problems))
    return index


def load_results(root, design):
    """{case_id: {'status', 'summary', 'evidence_ok'}} from T06 status records under ``root`` (study, inputs or collection)."""
    root = Path(root)
    out = {}
    for case in case_plan(design):
        cid = case["id"]
        status_path = root / "study/cases" / cid / "status.json"
        if not status_path.is_file():
            out[cid] = {"status": "not_started", "summary": None, "evidence_ok": None}
            continue
        record = read_json(status_path)
        entry = {"status": record.get("status"), "summary": None, "evidence_ok": None}
        attempts = record.get("attempts") or []
        if attempts:
            for item in attempts[-1].get("evidence", []):
                if item["path"].endswith(f"results/{cid}.json"):
                    path = root / item["path"]
                    entry["evidence_ok"] = path.is_file() and sha256_file(path) == item["sha256"]
                    if entry["evidence_ok"]:
                        entry["summary"] = read_json(path)
        out[cid] = entry
    return out


# ------------------------------------------------------------------ analysis

def leg_value(results, cid, leg_index, name):
    entry = results.get(cid) or {}
    summary = entry.get("summary")
    if entry.get("status") not in ("complete", "rejected") or not summary:
        return None
    legs = summary.get("legs") or []
    if leg_index >= len(legs) or legs[leg_index].get("status") != "ok":
        return None
    return (legs[leg_index].get("responses") or {}).get(name)


def adjoint_totals(results):
    entry = results.get("adjoint") or {}
    summary = entry.get("summary") or {}
    if entry.get("status") != "complete":
        return None
    return summary.get("totals")


def adjoint_directional(totals, name, components):
    """Per-component g . d of a response from physical totals {of: {wrt: [[...]]}} (patchV: AOA column only)."""
    if not totals or name not in totals:
        return None
    rows = None
    for group, vector in components.items():
        matrix = totals[name].get(group)
        if matrix is None:
            if any(vector[i] for i in DV_ACTIVE[group]):
                return None
            continue
        matrix = [flat(row) for row in matrix]
        active = DV_ACTIVE[group]
        if any(len(row) != len(active) for row in matrix):
            raise ValueError(f"totals {name}/{group} has unexpected width")
        if rows is None:
            rows = [0.0] * len(matrix)
        for r, row in enumerate(matrix):
            rows[r] += sum(value * vector[i] for value, i in zip(row, active))
    return rows


def noise_estimates(design, results):
    """Per-response u_R: max(prior, measured range of the residual-converged noise set); deterministic floors."""
    top = len(design["directions"][0]["steps"])
    first = design["directions"][0]["id"]
    noise_cases = [f"noise-{first}-h{top}p", f"noise-{first}-h{top}m"]
    out = {}
    for response in design["responses"]:
        name = response["name"]
        base = leg_value(results, "base", 0, name)
        if response["kind"] != "cfd":
            out[name] = {"kind": "deterministic", "relative_floor": DETERMINISTIC_RELATIVE_FLOOR,
                         "u": None if base is None else [DETERMINISTIC_RELATIVE_FLOOR * max(1.0, abs(v)) for v in base]}
            continue
        samples = [("base", base)] + [(cid, leg_value(results, cid, 1, name)) for cid in noise_cases]
        values = [v[0] for _, v in samples if v]
        measured = (max(values) - min(values)) if len(values) >= 2 else None
        prior = response.get("noise_prior")
        candidates = [v for v in (prior, measured) if v is not None]
        u = max(candidates) if candidates else None
        out[name] = {"kind": "cfd", "prior": prior, "samples": {cid: (v[0] if v else None) for cid, v in samples},
                     "measured_range": measured, "u": None if u is None else [u],
                     "source": "prior" if (prior is not None and (measured is None or prior >= measured)) else
                     ("measured" if measured is not None else "unavailable"),
                     "branch_suspect": bool(prior and measured and measured > 10 * prior)}
    return out


def identical_start_checks(design, results):
    top = len(design["directions"][0]["steps"])
    first = design["directions"][0]["id"].replace("_", "-")
    pairs = [("adjoint", 0, "base", 0)] + [(f"noise-{design['directions'][0]['id']}-h{top}{s}", 0,
                                            f"{first}-h{top}{s}", 0) for s in ("p", "m")]
    limit = design["noise"]["identical_start_limit"]
    out = []
    for a, la, b, lb in pairs:
        va, vb = leg_value(results, a, la, "high_lift.aero_post.CL"), leg_value(results, b, lb, "high_lift.aero_post.CL")
        delta = None if not (va and vb) else abs(va[0] - vb[0])
        out.append({"a": a, "b": b, "abs_cl_difference": delta, "limit": limit,
                    "status": "unavailable" if delta is None else ("pass" if delta <= limit else "fail")})
    return out


def taylor_test(points, base_value, slope, u, deterministic):
    """points: [(h_signed, R)]; r(h) = |R - R0 - h g.d|; fit log r vs log |h| over resolved points."""
    floor = 3 * SQRT2 * u
    rows = []
    for h, value in points:
        r = abs(value - base_value - h * slope)
        rows.append({"h": h, "remainder": r, "resolved": r >= floor})
    resolved = [row for row in rows if row["resolved"] and row["remainder"] > 0]
    sizes = sorted({abs(row["h"]) for row in resolved})
    result = {"floor": floor, "points": rows, "order": None}
    if len(sizes) >= 2:
        xs = [math.log(abs(row["h"])) for row in resolved]
        ys = [math.log(row["remainder"]) for row in resolved]
        mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
        sxx = sum((x - mx) ** 2 for x in xs)
        order = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sxx
        result["order"] = order
        result["status"] = "second_order" if 1.5 <= order <= 2.5 else "out_of_band"
    elif not resolved:
        result["status"] = "linear_exact" if deterministic else "noise_dominated"
    else:
        result["status"] = "unresolved"
    result["passed"] = result["status"] == "second_order" or (deterministic and result["status"] == "linear_exact")
    return result


def classify_component(levels, slope, base_value, u, k, ceiling, target, deterministic):
    """Policy classification of one response component in one direction.

    levels: [{'h': h, 'plus': R+ or None, 'minus': R- or None}] smallest first.
    """
    out = {"adjoint_slope": slope, "u_R": u, "levels": []}
    estimates = []
    for item in levels:
        h = item["h"]
        if item["plus"] is None or item["minus"] is None:
            estimates.append(None)
            out["levels"].append({"h": h, "status": "missing"})
            continue
        estimates.append((item["plus"] - item["minus"]) / (2 * h))
    for index, item in enumerate(levels):
        if estimates[index] is None:
            continue
        h, d = item["h"], estimates[index]
        u_noise = SQRT2 * u / (2 * h)
        half = estimates[index - 1] if index > 0 else None
        e_trunc = (4.0 / 3.0) * abs(d - half) if half is not None else None
        u_d = math.sqrt(u_noise ** 2 + (e_trunc or 0.0) ** 2)
        signal = abs(slope) * 2 * h
        meaningful = signal >= 10 * SQRT2 * u if not deterministic else (
            abs(slope) > 10 * SQRT2 * u / (2 * h) or abs(d) > 10 * SQRT2 * u / (2 * h))
        diff = abs(slope - d)
        level = {"h": h, "fd": d, "u_noise": u_noise, "e_trunc": e_trunc, "u_D": u_d, "meaningful": meaningful,
                 "abs_difference": diff, "truncation_available": e_trunc is not None,
                 "noise_to_signal": (SQRT2 * u / abs(item["plus"] - item["minus"]))
                 if item["plus"] != item["minus"] else None}
        if meaningful:
            scale = max(abs(d), 1e-300)
            e_rel = diff / scale
            level["e_rel"] = e_rel
            level["above_target"] = e_rel > target
            if slope * d < 0 and abs(d) > k * u_d:
                level["status"] = "fail"
                level["sign_mismatch"] = True
            elif e_rel - k * u_d / scale > ceiling:
                level["status"] = "fail"
            elif e_rel + k * u_d / scale <= ceiling and e_trunc is not None:
                level["status"] = "verified"
            elif e_rel + k * u_d / scale <= ceiling:
                level["status"] = "supports"
            else:
                level["status"] = "inconclusive"
        else:
            if deterministic and abs(slope) <= 10 * SQRT2 * u / (2 * h) and abs(d) <= 10 * SQRT2 * u / (2 * h) \
                    and diff <= k * u_d:
                level["status"] = "consistent_zero"
            else:
                level["status"] = "consistent_unresolved" if diff <= k * u_d else "fail"
        out["levels"].append(level)
    points = []
    for item in levels:
        if item["plus"] is not None:
            points.append((item["h"], item["plus"]))
        if item["minus"] is not None:
            points.append((-item["h"], item["minus"]))
    out["taylor"] = taylor_test(points, base_value, slope, u, deterministic) if base_value is not None and points \
        else {"status": "unavailable", "passed": False}
    statuses = [lv["status"] for lv in out["levels"] if lv["status"] != "missing"]
    with_trunc = [lv for lv in out["levels"] if lv.get("truncation_available")]
    clear = any(lv["status"] == "fail" for lv in with_trunc) or (statuses and all(s == "fail" for s in statuses)) \
        or any(lv.get("sign_mismatch") for lv in out["levels"])
    if not statuses:
        status = "missing"
    elif clear or "fail" in statuses:
        status = "fail"
    elif all(s == "consistent_zero" for s in statuses):
        status = "consistent_zero"
    elif any(lv["status"] == "verified" for lv in with_trunc) and out["taylor"].get("passed"):
        status = "verified"
    elif all(s in ("consistent_unresolved", "consistent_zero") for s in statuses):
        status = "consistent_unresolved"
    else:
        status = "inconclusive"
    available = [lv for lv in out["levels"] if lv["status"] != "missing"]
    out["status"] = status
    out["clear_disagreement"] = bool(clear)
    out["within_uncertainty"] = bool(available) and all(lv["abs_difference"] <= k * lv["u_D"] for lv in available)
    out["max_abs_difference"] = max((lv["abs_difference"] for lv in available), default=None)
    return out


def constraint_activity(response, base_value, adjoint_rows, metadata):
    """Per component: 'active' | 'inactive' | 'inactive_indicator' | 'objective' | 'unknown'."""
    if response["role"] == "objective":
        return ["objective"] * len(base_value)
    bound = response.get("bound")
    meta = ((metadata or {}).get("constraints") or {}).get(response["name"])
    lower = upper = None
    scaler = 1.0
    if isinstance(bound, dict):
        lower, upper, scaler = bound.get("lower"), bound.get("upper"), bound.get("scaler", 1.0)
    elif meta and "error" not in meta:
        s = meta.get("scaler")
        a = meta.get("adder") or 0.0
        s_list = s if isinstance(s, list) else [1.0 if s is None else s] * len(base_value)
        a_list = a if isinstance(a, list) else [a] * len(base_value)

        def physical(values):
            if values is None:
                return None
            values = values if isinstance(values, list) else [values] * len(base_value)
            return [None if v is None or abs(v) >= 1e29 else v / sv - av for v, sv, av in zip(values, s_list, a_list)]
        lows, ups = physical(meta.get("lower")), physical(meta.get("upper"))
        out = []
        for i, value in enumerate(base_value):
            slacks = [abs(s_list[i]) * (value - lows[i]) if lows and lows[i] is not None else None,
                      abs(s_list[i]) * (ups[i] - value) if ups and ups[i] is not None else None]
            slacks = [x for x in slacks if x is not None]
            out.append(_activity(min(slacks) if slacks else None, adjoint_rows, i))
        return out
    else:
        return ["unknown"] * len(base_value)
    out = []
    for i, value in enumerate(base_value):
        slacks = []
        if lower is not None:
            slacks.append(abs(scaler) * (value - lower))
        if upper is not None:
            slacks.append(abs(scaler) * (upper - value))
        out.append(_activity(min(slacks) if slacks else None, adjoint_rows, i))
    return out


def _activity(slack, adjoint_rows, index):
    if slack is None:
        return "unknown"
    if slack > 0.05:
        return "inactive"
    if adjoint_rows is not None and index < len(adjoint_rows) and adjoint_rows[index] is not None \
            and all(v == 0.0 for v in adjoint_rows[index]) and abs(slack) == 0.0:
        return "inactive_indicator"
    return "active"


def full_gradient_rows(totals, name):
    """All physical gradient entries of each response component (for the zero-row indicator test)."""
    if not totals or name not in totals:
        return None
    rows = None
    for group in DV_SIZES:
        matrix = totals[name].get(group)
        if matrix is None:
            continue
        matrix = [flat(row) for row in matrix]
        if rows is None:
            rows = [[] for _ in matrix]
        for r, row in enumerate(matrix):
            rows[r].extend(row)
    return rows


def requirement_met(requirement, status, activity, within_uncertainty=False):
    """T07 proposal for T09 (documented in the design); statuses themselves follow the policy unchanged."""
    if requirement == "monitored":
        return True
    if requirement == "verified":
        return status == "verified"
    if requirement == "verified_or_exact_zero":
        return status in ("verified", "consistent_zero")
    if requirement == "verified_or_inactive_consistent":
        if status == "verified":
            return True
        inactive = activity in ("inactive", "inactive_indicator")
        return inactive and (status in ("consistent_unresolved", "consistent_zero")
                             or (status == "inconclusive" and within_uncertainty))
    return False


def assess_direction(design, direction, results, noise=None, totals=None):
    """FD vs adjoint for every response component of one direction."""
    acceptance = design["acceptance"]
    k, ceiling, target = acceptance["coverage_factor_k"], acceptance["relative_error_ceiling"], \
        acceptance["relative_error_target"]
    noise = noise if noise is not None else noise_estimates(design, results)
    totals = totals if totals is not None else adjoint_totals(results)
    base_summary = (results.get("base") or {}).get("summary") or {}
    metadata = (((results.get("adjoint") or {}).get("summary") or {}).get("metadata")) or base_summary.get("metadata")
    prefix = direction["id"].replace("_", "-")
    cases = {(lv, s): f"{prefix}-h{lv}{s}" for lv in range(1, len(direction["steps"]) + 1) for s in "pm"}
    evaluated = [cid for cid in cases.values() if (results.get(cid) or {}).get("status") in ("complete", "rejected")]
    accepted = [cid for cid in cases.values() if leg_value(results, cid, 0, "high_lift.aero_post.CL") is not None]
    out = {"direction": direction["id"], "label": direction["label"], "h_unit": direction["h_unit"],
           "steps": direction["steps"], "cases": sorted(cases.values()), "evaluated": len(evaluated),
           "accepted": len(accepted), "responses": {}, "clear_disagreement": [], "requirements_unmet": []}
    if totals is None:
        out["status"] = "no_adjoint"
        return out
    for response in design["responses"]:
        name = response["name"]
        deterministic = response["kind"] != "cfd"
        slopes = adjoint_directional(totals, name, direction["components"])
        base = leg_value(results, "base", 0, name)
        u_list = (noise.get(name) or {}).get("u")
        entry = {"kind": response["kind"], "requirement": response["requirement"], "components": []}
        if slopes is None or base is None or u_list is None:
            entry["status"] = "unavailable"
            entry["reason"] = "adjoint, base value or noise estimate unavailable"
            out["responses"][response["id"]] = entry
            if response["requirement"] != "monitored":
                out["requirements_unmet"].append(response["id"])
            continue
        activity = constraint_activity(response, base, full_gradient_rows(totals, name), metadata)
        component_status = []
        for i, slope in enumerate(slopes):
            levels = []
            for lv, h in enumerate(direction["steps"], start=1):
                plus = leg_value(results, cases[(lv, "p")], 0, name)
                minus = leg_value(results, cases[(lv, "m")], 0, name)
                levels.append({"h": h, "plus": None if plus is None else plus[i],
                               "minus": None if minus is None else minus[i]})
            u = u_list[i] if i < len(u_list) else u_list[-1]
            result = classify_component(levels, slope, base[i], u, k, ceiling, target, deterministic)
            result["activity"] = activity[i] if i < len(activity) else "unknown"
            result["requirement_met"] = requirement_met(response["requirement"], result["status"], result["activity"],
                                                        result["within_uncertainty"])
            entry["components"].append(result)
            component_status.append(result["status"])
            if result["clear_disagreement"]:
                out["clear_disagreement"].append({"response": response["id"], "component": i,
                                                  "stop_rule": response["stop_on_clear_disagreement"]})
        order = ("fail", "missing", "inconclusive", "consistent_unresolved", "verified", "consistent_zero")
        entry["status"] = next((s for s in order if s in component_status), "unavailable")
        entry["requirement_met"] = all(c["requirement_met"] for c in entry["components"])
        if not entry["requirement_met"]:
            out["requirements_unmet"].append(response["id"])
        out["responses"][response["id"]] = entry
    unmet = out["requirements_unmet"]
    failed = [rid for rid, entry in out["responses"].items()
              if entry.get("status") == "fail" and entry.get("requirement") != "monitored"]
    out["failed_responses"] = failed
    out["status"] = "fail" if failed else ("pass" if not unmet else "inconclusive")
    return out


def seed_consistency(results):
    """Every solver case must start from the base case's seed (fields and mesh digests)."""
    reference = ((results.get("base") or {}).get("summary") or {}).get("seed") or {}
    key = (reference.get("fields_digest"), reference.get("mesh_directory_digest"))
    mismatched, checked = [], 0
    for cid, entry in results.items():
        summary = entry.get("summary") or {}
        if summary.get("kind") in ("base", "adjoint", "evaluation", "noise") and summary.get("seed"):
            checked += 1
            seed = summary["seed"]
            if (seed.get("fields_digest"), seed.get("mesh_directory_digest")) != key or None in key:
                mismatched.append(cid)
    return {"reference": {"fields_digest": key[0], "mesh_directory_digest": key[1]}, "checked": checked,
            "mismatched": sorted(mismatched)}


def assess_study(design, results):
    seeds = seed_consistency(results)
    if seeds["mismatched"]:
        results = {cid: ({**entry, "status": "seed_mismatch"} if cid in seeds["mismatched"] else entry)
                   for cid, entry in results.items()}
    noise = noise_estimates(design, results)
    totals = adjoint_totals(results)
    report = {"schema_version": SCHEMA_VERSION, "design": {"name": design["name"], "version": design["version"]},
              "generated_at": utc_now(), "cases": {cid: entry["status"] for cid, entry in results.items()},
              "seed_consistency": seeds, "noise": noise,
              "identical_start": identical_start_checks(design, results),
              "adjoint_available": totals is not None, "directions": {}}
    base = leg_value(results, "base", 0, "high_lift.aero_post.CL")
    report["base_cl"] = None if base is None else {
        "value": base[0], "minus_t01_strict": base[0] - design["reference"]["t01_strict_cl"],
        "minus_october5_validated": base[0] - design["reference"]["validated_cl"]}
    if totals is not None:
        oct5 = OCT5_CL_GRADIENT
        rows = {group: flat(totals.get("high_lift.aero_post.CL", {}).get(group)) for group in DV_SIZES}
        num = den = 0.0
        for group, values in oct5.items():
            got = rows.get(group)
            if got and len(got) == len(values):
                num += sum((a - b) ** 2 for a, b in zip(got, values))
                den += sum(b ** 2 for b in values)
        report["cl_gradient_vs_october5"] = {
            "relative_l2_difference": math.sqrt(num / den) if den else None,
            "meaning": "consistency diagnostic only (two adjoint runs); not independent verification"}
    for direction in design["directions"]:
        report["directions"][direction["id"]] = assess_direction(design, direction, results, noise, totals)
    return report


def gate_decision(design, assessment, direction_id, results):
    direction = assessment["directions"][direction_id]
    reasons = []
    for item in direction.get("clear_disagreement", []):
        if item["stop_rule"]:
            reasons.append(f"clear disagreement: {item['response']}[{item['component']}]")
    if direction.get("evaluated", 0) and direction.get("accepted", 0) == 0:
        reasons.append("every evaluation of this phase was rejected (systematic failure)")
    if direction.get("status") == "no_adjoint":
        reasons.append("no adjoint totals")
    return {"stop": bool(reasons), "reasons": reasons}


def gate(design, cid, workdir="."):
    workdir = Path(workdir)
    case = case_by_id(design, cid)
    results = load_results(workdir / "inputs", design)
    assessment = assess_study(design, results)
    decision = gate_decision(design, assessment, case["assess"], results)
    report = {"schema_version": SCHEMA_VERSION, "gate": cid, "phase": case["phase"], "direction": case["assess"],
              "decision": decision, "continue": not decision["stop"],
              "note": "Execution gate of the study only; T09 owns the independent scientific decision.",
              "assessment": assessment}
    write_json(workdir / f"results/{cid}.json", report)
    return EXIT_DIAGNOSTIC if decision["stop"] else EXIT_OK


# ------------------------------------------------------------------ commands

def plan_table(design):
    rows = []
    for direction in design["directions"]:
        for item in direction["signal_plan"]:
            rows.append({"direction": direction["id"], "h": item["h"], "unit": direction["h_unit"],
                         "planned_cl_slope": direction["planned_cl_slope"],
                         "predicted_central_difference": item["predicted_cl_central_difference"],
                         "noise_to_signal": item["noise_to_signal"], "meaningful": item["meaningful"]})
    return rows


def _check_or_write(path, text, check):
    path = Path(path)
    if check:
        current = path.read_text() if path.is_file() else None
        if current != text:
            print(f"{path} is out of date; regenerate it", file=sys.stderr)
            return 1
        print(f"{path} is up to date")
        return 0
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    print(f"wrote {path}")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("build-design", "build-manifest"):
        cmd = sub.add_parser(name)
        cmd.add_argument("--check", action="store_true")
    for name in ("plan", "mapping", "prepare-case", "run-case", "collect-inputs", "gate", "analyze"):
        cmd = sub.add_parser(name)
        cmd.add_argument("--design", default=DESIGN_PATH)
        if name in ("prepare-case", "run-case", "collect-inputs", "gate"):
            cmd.add_argument("--case", required=True)
            cmd.add_argument("--workdir", default=".")
        if name == "analyze":
            cmd.add_argument("--collected", required=True, type=Path)
            cmd.add_argument("--output", type=Path)
        if name == "mapping":
            cmd.add_argument("--ffd", type=Path)
    args = parser.parse_args(argv)
    if args.command == "build-design":
        design = default_design()
        problems = validate_design(design)
        if problems:
            print("; ".join(problems), file=sys.stderr)
            return EXIT_USAGE
        return _check_or_write(ROOT / DESIGN_PATH, dumps(design), args.check)
    if args.command == "build-manifest":
        manifest = build_manifest(load_design())
        return _check_or_write(ROOT / MANIFEST_PATH, json.dumps(manifest, indent=2) + "\n", args.check)
    workdir = Path(getattr(args, "workdir", "."))
    design_path = Path(args.design)
    if not design_path.is_absolute():
        design_path = (workdir / design_path) if (workdir / design_path).is_file() else ROOT / design_path
    design = load_design(design_path)
    if args.command == "plan":
        print(json.dumps(plan_table(design), indent=2))
        return EXIT_OK
    if args.command == "mapping":
        ffd = args.ffd or ROOT / design["reference"]["case_files"]["FFD/twoElementFFD.xyz"]["source"]
        print(dumps(offline_mapping_report(Path(ffd).read_text(), design)), end="")
        return EXIT_OK
    if args.command == "prepare-case":
        record = prepare_case(design, args.case, workdir)
        print(json.dumps({"case": args.case, "ok": record["ok"], "problems": record["problems"]}))
        return EXIT_OK if record["ok"] else EXIT_FAILED
    if args.command == "run-case":
        return run_case(design, args.case, workdir)
    if args.command == "collect-inputs":
        try:
            index = collect_inputs(design, args.case, workdir)
        except (ValueError, KeyError) as exc:
            print(f"collect-inputs refused: {exc}", file=sys.stderr)
            return EXIT_FAILED
        print(json.dumps({"gate": args.case, "cases": len(index["cases"])}))
        return EXIT_OK
    if args.command == "gate":
        return gate(design, args.case, workdir)
    if args.command == "analyze":
        results = load_results(args.collected, design)
        report = assess_study(design, results)
        report["collected"] = str(args.collected)
        report["note"] = ("Generated by the T07 tool. T09 must recompute independently from the raw collected "
                          "evidence before writing the scientific gate.")
        text = dumps(report)
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(text)
        else:
            print(text, end="")
        return EXIT_OK
    return EXIT_USAGE


if __name__ == "__main__":
    sys.exit(main())
