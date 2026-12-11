#!/usr/bin/env python3
"""DAFoam/MPhys maximum-lift optimization for a two-element airfoil."""

import argparse
import json
import math
import os
import signal
from pathlib import Path

import numpy as np
from mpi4py import MPI
import openmdao.api as om
from pyspline import Curve
from mphys.core import Multipoint
from mphys import MPhysVariables
from mphys.scenarios import ScenarioAerodynamic
from dafoam.mphys import DAFoamBuilder
from dafoam.mphys.mphys_dafoam import DAFoamFunctions, DAFoamSolver
from pygeo.mphys import OM_DVGEOCOMP
from pygeo.constraints.baseConstraint import GeometricConstraint
from pygeo.constraints.areaConstraint import TriangulatedSurfaceConstraint

from post import dafoam_context, flow_model, geograd_sensitivity, rename_guard
from dafoam import pyDAFoam
from post.cumulative_curvature import (
    build_profile_layout,
    complex_step_coordinate_jacobian,
    curvature_variation_ratios,
    curvature_variations,
)
from post.ffd_fairness import second_difference_matrices
from post.primal_stopping import (
    history_print_options,
    GUARD_PREFIX,
    POLICY_PREFIX,
    NullCapture,
    PrimalStoppingBoundary,
    StdoutTee,
    DEFAULT_STATE_PROVENANCE,
    control_end_time,
    load_seed_state,
    scenario_owner_from_stack,
    seed_state_angle_deg,
    state_provenance,
    stopping_settings,
)


# DAFoam v5.1 declares every NumPy argument in pyDASolvers.pyx with
# ``mode="c"``.  OpenMDAO stores variables from two sequential MPhys scenarios
# in interleaved distributed vectors, so their local views have stride 16
# instead of the C-contiguous stride 8 expected by Cython.  Apply the adapter at
# the complete Cython boundary so primal inputs/states, function evaluations,
# and reverse-AD products are all protected. For strided output buffers, the
# Cython call writes a temporary and the result is copied back into OpenMDAO.
class _ContiguousCythonBoundary:
    def __init__(self, wrapped, label):
        self._wrapped = wrapped
        self._label = label
        self._reported = set()

    def __getattr__(self, name):
        attribute = getattr(self._wrapped, name)
        if not callable(attribute):
            return attribute

        def call(*args, **kwargs):
            positional = list(args)
            copy_back = []
            for index, value in enumerate(positional):
                if isinstance(value, np.ndarray) and not value.flags.c_contiguous:
                    temporary = np.ascontiguousarray(value)
                    positional[index] = temporary
                    if value.flags.writeable:
                        copy_back.append((value, temporary))
                    key = (name, index, value.shape, value.strides)
                    if MPI.COMM_WORLD.rank == 0 and key not in self._reported:
                        print(
                            f"DAFoam {self._label}.{name} argument {index} is strided "
                            f"(shape={value.shape}, strides={value.strides}); using a "
                            "C-contiguous transfer buffer."
                        )
                        self._reported.add(key)

            keyword_values = dict(kwargs)
            for key_name, value in keyword_values.items():
                if isinstance(value, np.ndarray) and not value.flags.c_contiguous:
                    temporary = np.ascontiguousarray(value)
                    keyword_values[key_name] = temporary
                    if value.flags.writeable:
                        copy_back.append((value, temporary))

            result = attribute(*positional, **keyword_values)
            for destination, temporary in copy_back:
                np.copyto(destination, temporary)
            return result

        return call


parser = argparse.ArgumentParser()
parser.add_argument("-optimizer", choices=("Uno", "IPOPT", "SLSQP"), default="Uno")
parser.add_argument(
    "-task",
    choices=(
        "setup_only",
        "geometry_only",
        "run_driver",
        "run_model",
        "run_primary",
        "compute_totals",
        "compute_validation_adjoint",
        "check_totals",
        "benchmark_iteration",
        "solver_input_check",
        "derivative_point",
        "derivative_totals",
        "function_values",
    ),
    default="run_driver",
)
args = parser.parse_args()

# The image's pyGeo overwrites the main-surface GeoGrad sensitivity with the flap-surface one when both
# prisms share this DVGeo; sum both surfaces instead (post/geograd_sensitivity.py, November 11, 2026
# chain check: slot KS mainShape rows match central FD only with this correction).
geograd_sensitivity.install(TriangulatedSurfaceConstraint)
# Both scenarios share one DAFoam solver, whose Jacobian products keep the last assigned flow angle;
# restore each scenario's inputs before its reverse products (post/dafoam_context.py).
dafoam_context.install(DAFoamFunctions, DAFoamSolver)
# Each scenario's DAFoamSolver numbers its solution renames from 1 in the shared case directory; the
# second scenario's adjoint would fail on "0.0001 already exists" (post/rename_guard.py, Dec 5, 2026 pilot).
rename_guard.install(pyDAFoam.PYDAFOAM)

geometry_metadata = json.loads(Path("cad/geometry.json").read_text())
OPT_STAGE = os.environ.get("OPT_STAGE", "joint").strip().lower()
if OPT_STAGE not in {"joint", "shape", "position"}:
    raise ValueError(f"OPT_STAGE must be joint, shape, or position; got {OPT_STAGE!r}")

U0 = 50.0
P0 = 101325.0
T0 = 288.15
NU_TILDA0 = 4.5e-5
# Rebased geometries retain the operating point that produced them. An
# explicit BASELINE_AOA still takes precedence for one-off studies.
AOA0 = float(os.environ.get("BASELINE_AOA", geometry_metadata.get("operating_aoa_deg", 2.0)))
C_REF = 1.0
SPAN = 0.1
A_REF = C_REF * SPAN
RHO0 = P0 / (287.0 * T0)
# Flow model (post/flow_model.py): incompressible DASimpleFoam by default,
# FLOW_MODEL=compressible restores DARhoSimpleFoam. Both use the same Reynolds
# number (nu = mu/RHO0). DAFoam's force and wall-shear integrals contain the
# density only in the compressible model (DATurbulenceModel::rho() is one and p
# is kinematic in incompressible mode), so SOLVER_DENSITY carries it into the
# coefficient scales and the Pa-valued separation reference.
FLOW_MODEL = flow_model.selected(os.environ)
FLOW_COEFFICIENTS = flow_model.coefficients(FLOW_MODEL)
COMPRESSIBLE = FLOW_MODEL == "compressible"
SOLVER_DENSITY = FLOW_COEFFICIENTS["density_factor"]
FORCE_COEFFICIENT_SCALE = 1.0 / (0.5 * SOLVER_DENSITY * U0**2 * A_REF)
if MPI.COMM_WORLD.rank == 0:
    _flow_problems = flow_model.verify(".", FLOW_MODEL)
else:
    _flow_problems = None
_flow_problems = MPI.COMM_WORLD.bcast(_flow_problems, root=0)
if _flow_problems:
    raise flow_model.FlowModelError(
        f"Case does not match FLOW_MODEL={FLOW_MODEL}: " + "; ".join(_flow_problems)
        + ". Run `python3 post/flow_model.py prepare` (static files); fields of another model must be "
        "regenerated from 0.orig or restored from a checkpoint of this model."
    )
FLOW_PROVENANCE = flow_model.provenance(".", FLOW_MODEL) if MPI.COMM_WORLD.rank == 0 else None
# The previous 6/4 mm limits were fully active on almost every FFD degree of
# freedom while thickness, volume, clearance, and mesh constraints retained
# margin. They were therefore artificial lift limits. The larger envelopes
# permit meaningful camber/thickness evolution (5.6% of main chord and 7.8%
# of flap chord) while the physical/geometric constraints remain authoritative.
MAIN_SHAPE_BOUND = float(os.environ.get("MAIN_SHAPE_BOUND", 0.045))
FLAP_SHAPE_BOUND = float(os.environ.get("FLAP_SHAPE_BOUND", 0.025))
# Characteristic-step scaling for UNO's initial 0.1 trust region. The old
# values allowed roughly 1 degree of incidence motion but only 1 mm of FFD
# motion, so each checkpoint was dominated by AOA and flap position. These
# defaults correspond to characteristic moves of about 0.5 deg, 1 mm, 5 mm
# on the main element, and 3 mm on the flap before direction normalization.
AOA_DV_SCALER = float(os.environ.get("AOA_DV_SCALER", 0.20))
FLAP_ROTATION_DV_SCALER = float(os.environ.get("FLAP_ROTATION_DV_SCALER", 0.20))
FLAP_TRANSLATION_DV_SCALER = float(os.environ.get("FLAP_TRANSLATION_DV_SCALER", 100.0))
MAIN_SHAPE_DV_SCALER = float(os.environ.get("MAIN_SHAPE_DV_SCALER", 20.0))
FLAP_SHAPE_DV_SCALER = float(os.environ.get("FLAP_SHAPE_DV_SCALER", 30.0))
FFD_SECOND_DIFFERENCE_FRACTION = float(
    os.environ.get("FFD_SECOND_DIFFERENCE_FRACTION", 0.5)
)
PROFILE_MAX_CURVATURE_VARIATION_RATIO = float(
    os.environ.get("PROFILE_MAX_CURVATURE_VARIATION_RATIO", 3.5)
)
PROFILE_FAIRNESS_EDGE_EXCLUSION = float(
    os.environ.get("PROFILE_FAIRNESS_EDGE_EXCLUSION", 0.05)
)
PROFILE_FAIRNESS_SMOOTHING_POINTS = int(
    os.environ.get("PROFILE_FAIRNESS_SMOOTHING_POINTS", 7)
)
PROFILE_FAIRNESS_ABS_SMOOTHING = float(
    os.environ.get("PROFILE_FAIRNESS_ABS_SMOOTHING", 1.0e-6)
)
PROFILE_FAIRNESS_REFERENCE_DIR = Path(
    os.environ.get("PROFILE_FAIRNESS_REFERENCE_DIR", "cad")
)
MAIN_FFD_STREAMWISE = 8
FLAP_FFD_STREAMWISE = 6
AOA_LOWER = float(os.environ.get("AOA_LOWER", 0.0))
AOA_UPPER = float(os.environ.get("AOA_UPPER", 22.0))
FLAP_DEFLECTION_MIN = float(os.environ.get("FLAP_DEFLECTION_MIN", 0.0))
FLAP_DEFLECTION_MAX = float(os.environ.get("FLAP_DEFLECTION_MAX", 50.0))
# Per-remesh trust windows are temporary step limits, not final design
# envelopes.  The outer workflow expands them after good fresh-mesh model
# agreement and shrinks them when a deformed-mesh lift gain does not reproduce.
LOCAL_AOA_TRUST_DEG = float(os.environ.get("LOCAL_AOA_TRUST_DEG", "inf"))
LOCAL_FLAP_ROTATION_TRUST_DEG = float(
    os.environ.get("LOCAL_FLAP_ROTATION_TRUST_DEG", "inf")
)
LOCAL_FLAP_TRANSLATION_TRUST_M = float(
    os.environ.get("LOCAL_FLAP_TRANSLATION_TRUST_M", "inf")
)
MESH_SKEWNESS_MAX = float(os.environ.get("MESH_SKEWNESS_MAX", 7.5))
MESH_NONORTHO_MAX = float(os.environ.get("MESH_NONORTHO_MAX", 74.0))
# The skewness KS is not differentiable at the deformed snappy mesh (faces with exactly zero skewness;
# November 11, 2026 chain check: one-sided slopes differ as t->0). It is monitored, not optimized:
# validation gates the strict-state value against MESH_SKEWNESS_MAX instead.
ENABLE_SKEWNESS_CONSTRAINT = os.environ.get("ENABLE_SKEWNESS_CONSTRAINT", "0") == "1"
# Residual stopping target. Production stays at 1e-7; a tighter value (e.g. 1e-8) is for derivative
# diagnostics only (T09 user decision, November 11, 2026) and is recorded with every result.
PRIMAL_MIN_RES_TOL = float(os.environ.get("PRIMAL_MIN_RES_TOL", "1.0e-7"))
ADJ_GMRES_REL_TOL = float(os.environ.get("ADJ_GMRES_REL_TOL", "1.0e-6"))
if not 1.0e-14 <= ADJ_GMRES_REL_TOL <= 1.0e-3:
    raise ValueError(f"ADJ_GMRES_REL_TOL must lie in [1e-14, 1e-3]; got {ADJ_GMRES_REL_TOL}")
if not 1.0e-10 <= PRIMAL_MIN_RES_TOL <= 1.0e-5:
    raise ValueError(f"PRIMAL_MIN_RES_TOL must lie in [1e-10, 1e-5]; got {PRIMAL_MIN_RES_TOL}")
ENABLE_SEPARATION_CONSTRAINT = os.environ.get("ENABLE_SEPARATION_CONSTRAINT", "1") == "1"
# ``run_primary`` deliberately constructs only the objective scenario.  This
# provides an unambiguous on-disk high-lift state after the regular validation
# model has evaluated both high_lift and stall_probe through a shared solver.
ENABLE_STALL_SLOPE_CONSTRAINT = (
    os.environ.get("ENABLE_STALL_SLOPE_CONSTRAINT", "1") == "1"
    and args.task != "run_primary"
)
STALL_PROBE_DELTA_DEG = float(os.environ.get("STALL_PROBE_DELTA_DEG", "1.0"))
# Physical reference wall shear in Pa; DAFoam receives it in solver units
# (Pa in the compressible model, m^2/s^2 = Pa/RHO0 in the incompressible one).
SEPARATION_TAU_REF = float(os.environ.get("SEPARATION_TAU_REF", 1.0))
SEPARATION_TAU_REF_SOLVER = SEPARATION_TAU_REF * FLOW_COEFFICIENTS["tau_to_solver"]
SEPARATION_SOFTPLUS_BETA = float(os.environ.get("SEPARATION_SOFTPLUS_BETA", 10.0))
SEPARATION_MEASURE_MODE = os.environ.get(
    "SEPARATION_MEASURE_MODE", "separatedAreaFraction"
).strip()
MAIN_SEPARATION_LIMIT = float(os.environ.get("MAIN_SEPARATION_LIMIT", 0.30))
FLAP_SEPARATION_LIMIT = float(os.environ.get("FLAP_SEPARATION_LIMIT", 0.30))
OPT_MAIN_SEPARATION_LIMIT = float(
    os.environ.get("OPT_MAIN_SEPARATION_LIMIT", MAIN_SEPARATION_LIMIT)
)
OPT_FLAP_SEPARATION_LIMIT = float(
    os.environ.get("OPT_FLAP_SEPARATION_LIMIT", FLAP_SEPARATION_LIMIT)
)
# Optional low-friction responses (Cf-margin study, December 2026): the same
# native function in measureMode=cfMargin. Disabled by default; the historical
# mainSeparation/flapSeparation witnesses are unchanged. Threshold and width
# have no default on purpose: they are part of the definition under study.
ENABLE_CF_MARGIN_RESPONSE = os.environ.get("ENABLE_CF_MARGIN_RESPONSE", "0") == "1"
CF_MARGIN_OPTIONS = None
if ENABLE_CF_MARGIN_RESPONSE:
    CF_MARGIN_OPTIONS = {
        "threshold": float(os.environ["CF_MARGIN_THRESHOLD"]),
        "width": float(os.environ["CF_MARGIN_WIDTH"]),
        "direction_mode": os.environ.get("CF_MARGIN_DIRECTION", "geometricTangent").strip(),
        "chordwise_mask": os.environ.get("CF_MARGIN_CHORDWISE_MASK", "none").strip(),
        # Solver units: U0^2/2 for the kinematic incompressible stress,
        # rho U0^2/2 for the compressible one. U0 is fixed in this study; a
        # varying speed would have to differentiate this normalisation.
        "reference_pressure_solver": 0.5 * SOLVER_DENSITY * U0**2,
    }
    if not (
        np.isfinite(CF_MARGIN_OPTIONS["threshold"])
        and np.isfinite(CF_MARGIN_OPTIONS["width"])
        and CF_MARGIN_OPTIONS["threshold"] >= 0.0
        and CF_MARGIN_OPTIONS["width"] > 0.0
    ):
        raise ValueError("CF_MARGIN_THRESHOLD must be finite and >= 0, CF_MARGIN_WIDTH finite and > 0")
    if CF_MARGIN_OPTIONS["direction_mode"] not in {"parallelToFlow", "geometricTangent"}:
        raise ValueError("CF_MARGIN_DIRECTION must be parallelToFlow or geometricTangent")
    if CF_MARGIN_OPTIONS["chordwise_mask"] not in {"none", "smoothWindow"}:
        raise ValueError("CF_MARGIN_CHORDWISE_MASK must be none or smoothWindow")
    if CF_MARGIN_OPTIONS["chordwise_mask"] == "smoothWindow":
        CF_MARGIN_OPTIONS["window_start"] = float(os.environ["CF_MARGIN_WINDOW_START"])
        CF_MARGIN_OPTIONS["window_width"] = float(os.environ["CF_MARGIN_WINDOW_WIDTH"])
        if "CF_MARGIN_WINDOW_END" in os.environ:
            CF_MARGIN_OPTIONS["window_end"] = float(os.environ["CF_MARGIN_WINDOW_END"])
        if not (
            np.isfinite(CF_MARGIN_OPTIONS["window_start"])
            and np.isfinite(CF_MARGIN_OPTIONS["window_width"])
            and CF_MARGIN_OPTIONS["window_width"] > 0.0
            and np.isfinite(CF_MARGIN_OPTIONS.get("window_end", 0.0))
        ):
            raise ValueError("CF_MARGIN_WINDOW_START/END must be finite and CF_MARGIN_WINDOW_WIDTH > 0")
# Low-friction constraint for stall-limited lift optimization: the two Cf-margin
# responses bounded by caps calibrated on a baseline polar. Caps have no default.
ENABLE_CF_MARGIN_CONSTRAINT = os.environ.get("ENABLE_CF_MARGIN_CONSTRAINT", "0") == "1"
CF_MARGIN_CAPS = None
if ENABLE_CF_MARGIN_CONSTRAINT:
    if not ENABLE_CF_MARGIN_RESPONSE:
        raise ValueError("ENABLE_CF_MARGIN_CONSTRAINT=1 requires ENABLE_CF_MARGIN_RESPONSE=1")
    CF_MARGIN_CAPS = {
        "main": float(os.environ["CF_MARGIN_MAIN_CAP"]),
        "flap": float(os.environ["CF_MARGIN_FLAP_CAP"]),
    }
    if not all(np.isfinite(value) and 0.0 < value < 1.0 for value in CF_MARGIN_CAPS.values()):
        raise ValueError("CF_MARGIN_MAIN_CAP and CF_MARGIN_FLAP_CAP must lie in (0, 1)")
# The historical reversed-shear witnesses can stay as recorded functions without
# being optimizer constraints (no adjoint right-hand side spent on them).
ENABLE_SEPARATION_OPT_CONSTRAINT = (
    ENABLE_SEPARATION_CONSTRAINT
    and os.environ.get("ENABLE_SEPARATION_OPT_CONSTRAINT", "1") == "1"
)
THICKNESS_RATIO_MIN = float(os.environ.get("THICKNESS_RATIO_MIN", 0.60))
THICKNESS_RATIO_MAX = float(os.environ.get("THICKNESS_RATIO_MAX", 1.80))
VOLUME_RATIO_MIN = float(os.environ.get("VOLUME_RATIO_MIN", 0.70))
VOLUME_RATIO_MAX = float(os.environ.get("VOLUME_RATIO_MAX", 1.60))
MIN_SLOT_CLEARANCE = 0.008
GEOGRAD_RHO = 250.0
# Calibrated with the baseline CAD at exactly MIN_SLOT_CLEARANCE. Smaller
# separations increase the GeoGrad KS metric.
GEOGRAD_SLOT_KS_MAX = 2.8406e-2

if SEPARATION_TAU_REF <= 0.0 or SEPARATION_SOFTPLUS_BETA <= 0.0:
    raise ValueError("SEPARATION_TAU_REF and SEPARATION_SOFTPLUS_BETA must be positive")
if MAIN_SEPARATION_LIMIT <= 0.0 or FLAP_SEPARATION_LIMIT <= 0.0:
    raise ValueError("MAIN_SEPARATION_LIMIT and FLAP_SEPARATION_LIMIT must be positive")
if not (
    0.0 < OPT_MAIN_SEPARATION_LIMIT <= MAIN_SEPARATION_LIMIT
    and 0.0 < OPT_FLAP_SEPARATION_LIMIT <= FLAP_SEPARATION_LIMIT
):
    raise ValueError(
        "Optimizer separation limits must be positive and no larger than physical validation limits"
    )
if STALL_PROBE_DELTA_DEG <= 0.0:
    raise ValueError("STALL_PROBE_DELTA_DEG must be positive")
if SEPARATION_MEASURE_MODE not in {"reverseIntensity", "separatedAreaFraction"}:
    raise ValueError(
        "SEPARATION_MEASURE_MODE must be reverseIntensity or separatedAreaFraction"
    )
if min(
    AOA_DV_SCALER,
    FLAP_ROTATION_DV_SCALER,
    FLAP_TRANSLATION_DV_SCALER,
    MAIN_SHAPE_DV_SCALER,
    FLAP_SHAPE_DV_SCALER,
) <= 0.0:
    raise ValueError("All design-variable scalers must be positive")
if not 0.0 < FFD_SECOND_DIFFERENCE_FRACTION <= 1.0:
    raise ValueError("FFD_SECOND_DIFFERENCE_FRACTION must be in (0, 1]")
if PROFILE_MAX_CURVATURE_VARIATION_RATIO <= 1.0:
    raise ValueError("PROFILE_MAX_CURVATURE_VARIATION_RATIO must be greater than one")
if not 0.0 <= PROFILE_FAIRNESS_EDGE_EXCLUSION < 0.5:
    raise ValueError("PROFILE_FAIRNESS_EDGE_EXCLUSION must be in [0, 0.5)")
if (
    PROFILE_FAIRNESS_SMOOTHING_POINTS < 1
    or PROFILE_FAIRNESS_SMOOTHING_POINTS % 2 == 0
):
    raise ValueError("PROFILE_FAIRNESS_SMOOTHING_POINTS must be a positive odd integer")
if PROFILE_FAIRNESS_ABS_SMOOTHING <= 0.0:
    raise ValueError("PROFILE_FAIRNESS_ABS_SMOOTHING must be positive")
if min(
    LOCAL_AOA_TRUST_DEG,
    LOCAL_FLAP_ROTATION_TRUST_DEG,
    LOCAL_FLAP_TRANSLATION_TRUST_M,
) <= 0.0:
    raise ValueError("All local remesh trust windows must be positive")

# Rebased/remeshed cycles reset pyGeo's local thickness and volume ratios to
# one. Track the cumulative ratio to the original analytic profiles in CAD
# metadata and convert global physical limits into cycle-local bounds.
shape_reference = geometry_metadata.get("shape_reference", {})


def cumulative_ratio(name, size):
    value = np.ravel(np.asarray(shape_reference.get(name, np.ones(size)), dtype=float))
    if value.size == 1:
        value = np.full(size, float(value[0]))
    if value.size != size or np.any(value <= 0.0) or not np.all(np.isfinite(value)):
        raise ValueError(f"Invalid cumulative shape-reference ratio {name}: expected {size} values")
    return value


MAIN_THICKNESS_CUMULATIVE = cumulative_ratio("main_thickness_ratio", 50)
FLAP_THICKNESS_CUMULATIVE = cumulative_ratio("flap_thickness_ratio", 36)
MAIN_VOLUME_CUMULATIVE = cumulative_ratio("main_volume_ratio", 1)
FLAP_VOLUME_CUMULATIVE = cumulative_ratio("flap_volume_ratio", 1)


def local_ratio_bounds(cumulative, global_lower, global_upper):
    return global_lower / cumulative, global_upper / cumulative

BASELINE_FLAP_ANGLE_DEG = float(geometry_metadata["flap"]["angle_deg"])
BASELINE_FLAP_ORIGIN = np.asarray(geometry_metadata["flap"]["origin_m"], dtype=float)
REFERENCE_FLAP_ANGLE_DEG = float(
    geometry_metadata["flap"].get("reference_angle_deg", -15.0)
)
REFERENCE_FLAP_ORIGIN = np.asarray(
    geometry_metadata["flap"].get("reference_origin_m", [0.76, -0.040]), dtype=float
)

# Positive flapRotation rotates the flap downward. Convert the absolute
# physical deflection envelope into local increments after every CAD rebase:
# actual_angle = baseline_angle - flapRotation and deflection = -actual_angle.
if FLAP_DEFLECTION_MIN >= FLAP_DEFLECTION_MAX:
    raise ValueError("FLAP_DEFLECTION_MIN must be smaller than FLAP_DEFLECTION_MAX")
FLAP_ROTATION_LOWER = BASELINE_FLAP_ANGLE_DEG + FLAP_DEFLECTION_MIN
FLAP_ROTATION_UPPER = BASELINE_FLAP_ANGLE_DEG + FLAP_DEFLECTION_MAX
accumulated_translation = BASELINE_FLAP_ORIGIN - REFERENCE_FLAP_ORIGIN
FLAP_TRANSLATION_LOWER = np.array([-0.015, -0.015]) - accumulated_translation
FLAP_TRANSLATION_UPPER = np.array([0.015, 0.005]) - accumulated_translation
AOA_DESIGN_LOWER = max(AOA_LOWER, AOA0 - LOCAL_AOA_TRUST_DEG)
AOA_DESIGN_UPPER = min(AOA_UPPER, AOA0 + LOCAL_AOA_TRUST_DEG)
FLAP_ROTATION_DESIGN_LOWER = max(
    FLAP_ROTATION_LOWER, -LOCAL_FLAP_ROTATION_TRUST_DEG
)
FLAP_ROTATION_DESIGN_UPPER = min(
    FLAP_ROTATION_UPPER, LOCAL_FLAP_ROTATION_TRUST_DEG
)
FLAP_TRANSLATION_DESIGN_LOWER = np.maximum(
    FLAP_TRANSLATION_LOWER, -LOCAL_FLAP_TRANSLATION_TRUST_M
)
FLAP_TRANSLATION_DESIGN_UPPER = np.minimum(
    FLAP_TRANSLATION_UPPER, LOCAL_FLAP_TRANSLATION_TRUST_M
)
if not (
    AOA_DESIGN_LOWER < AOA_DESIGN_UPPER
    and FLAP_ROTATION_DESIGN_LOWER < FLAP_ROTATION_DESIGN_UPPER
    and np.all(FLAP_TRANSLATION_DESIGN_LOWER < FLAP_TRANSLATION_DESIGN_UPPER)
):
    raise ValueError("The local trust window has no overlap with the global design envelope")

# Native CL statistics may stop all primal tasks, including warm optimizer
# evaluations, independently of residual/continuity/adjoint diagnostics.
# PRIMAL_MODE retains its initialization meaning; PRIMAL_STOP_POLICY chooses
# stopping. The legacy policy restores the former cold/strict behavior.
PRIMAL_STOP_OPTIONS, PRIMAL_STOPPING_POLICY = stopping_settings(
    args.task, os.environ, control_end_time("system/controlDict")
)
PRIMAL_HISTORY_OPTIONS = history_print_options(os.environ)
PRIMAL_STOPPING_POLICY["history_print_interval"] = PRIMAL_HISTORY_OPTIONS.get("printInterval", 0)
COLD_START_PRIMAL = PRIMAL_STOPPING_POLICY["cold_start"]
# The transition rule compares each solve with the context of the state the
# solver holds. The seed is known only when logs/primal_seed_certificate.json
# matches the root 0/ fields and constant/polyMesh byte for byte (a restored,
# accepted primary state); mapFields, remeshing or no certificate leave it
# uncertified, so the first solve must end on residual. The seed field angle is
# recorded for information only (findings section 21: never infer it).
SEED_ANGLE_DEG, PRIMAL_STOPPING_POLICY["seed_angle_source"] = seed_state_angle_deg("0")
PRIMAL_STOPPING_POLICY["seed_angle_deg"] = SEED_ANGLE_DEG
SEED_STATE = MPI.COMM_WORLD.bcast(
    load_seed_state(".") if MPI.COMM_WORLD.rank == 0 else None, root=0
)
PRIMAL_STOPPING_POLICY["seed_state"] = {
    key: SEED_STATE[key]
    for key in ("source", "reasons", "certificate_path", "certificate_sha256")
}
PRIMAL_STOP_RECORDS = []
WRITE_NATIVE_FFD_SNAPSHOTS = os.environ.get(
    "WRITE_DEFORMED_FFDS", "1" if args.task == "run_driver" else "0"
) == "1"
if MPI.COMM_WORLD.rank == 0:
    Path("logs").mkdir(exist_ok=True)
    Path("logs/primal_stopping_policy.json").write_text(
        json.dumps(PRIMAL_STOPPING_POLICY, indent=2, allow_nan=False) + "\n"
    )
    print(POLICY_PREFIX + json.dumps(PRIMAL_STOPPING_POLICY, allow_nan=False), flush=True)
    Path(flow_model.RECORD).write_text(json.dumps(FLOW_PROVENANCE, indent=2, allow_nan=False) + "\n")
    print(
        f"Flow model: {FLOW_MODEL} ({FLOW_COEFFICIENTS['solver']}), force scale "
        f"{FORCE_COEFFICIENT_SCALE:.6g}, separation tauRef {SEPARATION_TAU_REF_SOLVER:.6g} solver units",
        flush=True,
    )
    # Context of the state this process leaves behind (bound to the archived
    # fields by `primal_stopping.py bind-seed-certificate` in the workflow).
    Path(DEFAULT_STATE_PROVENANCE).write_text(
        json.dumps(state_provenance(args.task, None, 0), indent=2) + "\n"
    )


def report_primal_state(state, solves):
    temporary = Path(DEFAULT_STATE_PROVENANCE + ".tmp")
    temporary.write_text(
        json.dumps(state_provenance(args.task, state, solves), indent=2, allow_nan=False) + "\n"
    )
    os.replace(temporary, DEFAULT_STATE_PROVENANCE)


def report_primal_stop(record):
    PRIMAL_STOP_RECORDS.append(record)
    line = json.dumps(record, allow_nan=False)
    with Path("logs/primal_stops.jsonl").open("a") as stream:
        stream.write(line + "\n")
    print(GUARD_PREFIX + line, flush=True)

# UNO's KKT residuals are normalized, but discrete CFD/mesh constraints near
# their active bounds are noisy above the previous 1e-4 dual target.  The
# revised tolerances stop at roughly 1% stationarity and 1e-4 feasibility;
# the independent feasible-lift monitor below remains the primary safeguard
# against spending hours on an objective plateau.
UNO_PRIMAL_TOL = float(os.environ.get("UNO_PRIMAL_TOL", 1.0e-4))
UNO_DUAL_TOL = float(os.environ.get("UNO_DUAL_TOL", 1.0e-2))
UNO_LOOSE_PRIMAL_TOL = float(os.environ.get("UNO_LOOSE_PRIMAL_TOL", 5.0e-4))
UNO_LOOSE_DUAL_TOL = float(os.environ.get("UNO_LOOSE_DUAL_TOL", 3.0e-2))
OPT_MAX_ITERATIONS = int(os.environ.get("OPT_MAX_ITERATIONS", "60"))
if not (
    0.0 < UNO_PRIMAL_TOL <= UNO_LOOSE_PRIMAL_TOL
    and 0.0 < UNO_DUAL_TOL <= UNO_LOOSE_DUAL_TOL
):
    raise ValueError("UNO strict tolerances must be positive and no larger than loose tolerances")


da_options = {
    "designSurfaces": ["main", "flap"],
    "solverName": FLOW_COEFFICIENTS["solver"],
    "primalMinResTol": PRIMAL_MIN_RES_TOL,
    "primalMinResTolDiff": 1.0e2,
    # The dedicated MPI regression task reaches the complete OpenMDAO-to-C++
    # input path and mesh check, but deliberately skips the expensive primal.
    "prepareCaseOnly": args.task == "solver_input_check",
    **PRIMAL_STOP_OPTIONS,
    **PRIMAL_HISTORY_OPTIONS,
    "primalBC": {
        "U0": {"variable": "U", "patches": ["inout"], "value": [U0, 0.0, 0.0]},
        "p0": {"variable": "p", "patches": ["inout"], "value": [FLOW_COEFFICIENTS["p_reference"]]},
        **(
            {"T0": {"variable": "T", "patches": ["inout"], "value": [T0]}}
            if COMPRESSIBLE
            else {}
        ),
        "nuTilda0": {"variable": "nuTilda", "patches": ["inout"], "value": [NU_TILDA0]},
        "useWallFunction": True,
    },
    "function": {
        "CL": {
            "type": "force",
            "source": "patchToFace",
            "patches": ["main", "flap"],
            "directionMode": "normalToFlow",
            "patchVelocityInputName": "patchV",
            "scale": FORCE_COEFFICIENT_SCALE,
        },
        "CD": {
            "type": "force",
            "source": "patchToFace",
            "patches": ["main", "flap"],
            "directionMode": "parallelToFlow",
            "patchVelocityInputName": "patchV",
            "scale": FORCE_COEFFICIENT_SCALE,
        },
        "skewness": {
            "type": "meshQualityKS",
            "source": "allCells",
            "coeffKS": 20.0,
            "metric": "faceSkewness",
            "scale": 1.0,
        },
        "nonOrtho": {
            "type": "meshQualityKS",
            "source": "allCells",
            "coeffKS": 1.0,
            "metric": "nonOrthoAngle",
            "scale": 1.0,
        },
    },
    "adjStateOrdering": "cell",
    "adjEqnOption": {
        "gmresMaxIters": 2000,
        "gmresRestart": 2000,
        "gmresTolDiff": 1.0e3,
        "gmresRelTol": ADJ_GMRES_REL_TOL,
        "pcFillLevel": 1,
        "jacMatReOrdering": "natural",
    },
    "normalizeStates": {
        "U": U0,
        "p": FLOW_COEFFICIENTS["p_normalization"],
        **({"T": T0} if COMPRESSIBLE else {}),
        "nuTilda": NU_TILDA0 * 10.0,
        "phi": 1.0,
    },
    "checkMeshThreshold": {
        "maxAspectRatio": 5000.0,
        "maxNonOrth": 75.0,
        "maxSkewness": 8.0,
    },
    # DAFoam writes Plot3D and Tecplot lattices for every design point that
    # reaches total derivatives. A separate history watcher captures the
    # additional completed trial evaluations that do not reach an adjoint.
    "writeDeformedFFDs": WRITE_NATIVE_FFD_SNAPSHOTS,
    "inputInfo": {
        "aero_vol_coords": {"type": "volCoord", "components": ["solver", "function"]},
        "patchV": {
            "type": "patchVelocity",
            "patches": ["inout"],
            "flowAxis": "x",
            "normalAxis": "y",
            "components": ["solver", "function"],
        },
    },
}

if ENABLE_SEPARATION_CONSTRAINT:
    # This is a smooth approximation of suction-side area with reverse wall
    # shear. It is bounded in [0, 1], unlike the previous stress-intensity
    # response, so the broad catastrophic-stall limit remains interpretable
    # after remeshing.
    common_separation_options = {
        "type": "wallShearStressSoftplus",
        "source": "patchToFace",
        "directionMode": "parallelToFlow",
        "patchVelocityInputName": "patchV",
        "surfaceMode": "suction",
        "sideSharpness": 20.0,
        "tauRef": SEPARATION_TAU_REF_SOLVER,
        "coeffSoftplus": SEPARATION_SOFTPLUS_BETA,
        "measureMode": SEPARATION_MEASURE_MODE,
        "scale": 1.0,
    }
    da_options["function"]["mainSeparation"] = {
        **common_separation_options,
        "patches": ["main"],
    }
    da_options["function"]["flapSeparation"] = {
        **common_separation_options,
        "patches": ["flap"],
    }

if ENABLE_CF_MARGIN_RESPONSE:
    common_cf_margin_options = {
        "type": "wallShearStressSoftplus",
        "source": "patchToFace",
        "directionMode": CF_MARGIN_OPTIONS["direction_mode"],
        "patchVelocityInputName": "patchV",
        "surfaceMode": "suction",
        "sideSharpness": 20.0,
        "measureMode": "cfMargin",
        "CfThreshold": CF_MARGIN_OPTIONS["threshold"],
        "CfWidth": CF_MARGIN_OPTIONS["width"],
        "CfReferencePressure": CF_MARGIN_OPTIONS["reference_pressure_solver"],
        "chordwiseMask": CF_MARGIN_OPTIONS["chordwise_mask"],
        "scale": 1.0,
    }
    if CF_MARGIN_OPTIONS["chordwise_mask"] == "smoothWindow":
        common_cf_margin_options["chordWindowStart"] = CF_MARGIN_OPTIONS["window_start"]
        common_cf_margin_options["chordWindowWidth"] = CF_MARGIN_OPTIONS["window_width"]
        if "window_end" in CF_MARGIN_OPTIONS:
            common_cf_margin_options["chordWindowEnd"] = CF_MARGIN_OPTIONS["window_end"]
    da_options["function"]["mainCfMargin"] = {**common_cf_margin_options, "patches": ["main"]}
    da_options["function"]["flapCfMargin"] = {**common_cf_margin_options, "patches": ["flap"]}

# IDWarp's warp derivative omits the rotation term: with useRotations=True it disagrees with finite
# differences of the warp by 150-1400% and moves the mesh up to ~10x the surface motion (November 11, 2026
# chain check); with False it is exact. Default off after the no-CFD audit (44 trust-window designs pass
# checkMesh and the mesh-quality limits; findings section 26). IDWARP_USE_ROTATIONS=1 restores the old warp.
IDWARP_USE_ROTATIONS = os.environ.get("IDWARP_USE_ROTATIONS", "0") == "1"
mesh_options = {
    "gridFile": os.getcwd(),
    "fileType": "OpenFOAM",
    "useRotations": IDWARP_USE_ROTATIONS,
    "symmetryPlanes": [
        [[0.0, 0.0, 0.0], [0.0, 0.0, 1.0]],
        [[0.0, 0.0, SPAN], [0.0, 0.0, 1.0]],
    ],
}


def flap_point(x_local, y_local=0.0):
    theta = math.radians(BASELINE_FLAP_ANGLE_DEG)
    x = BASELINE_FLAP_ORIGIN[0] + x_local * math.cos(theta) - y_local * math.sin(theta)
    y = BASELINE_FLAP_ORIGIN[1] + x_local * math.sin(theta) + y_local * math.cos(theta)
    return x, y


def triangulated_prism(profile_file):
    """Return a watertight point-point triangle surface for GeoGrad."""
    profile = np.loadtxt(profile_file, skiprows=1)
    if np.linalg.norm(profile[0] - profile[-1]) < 1.0e-10:
        profile = profile[:-1]

    triangles = []
    for idx in range(len(profile)):
        next_idx = (idx + 1) % len(profile)
        p0 = np.r_[profile[idx], 0.0]
        p1 = np.r_[profile[next_idx], 0.0]
        q0 = np.r_[profile[idx], SPAN]
        q1 = np.r_[profile[next_idx], SPAN]
        triangles.extend(((p0, p1, q1), (p0, q1, q0)))

    # Cap both symmetry planes so GeoGrad sees two watertight objects. The
    # analytic airfoil profiles are star-shaped about their point centroid.
    center_2d = np.mean(profile, axis=0)
    center_front = np.r_[center_2d, 0.0]
    center_back = np.r_[center_2d, SPAN]
    for idx in range(len(profile)):
        next_idx = (idx + 1) % len(profile)
        p0 = np.r_[profile[idx], 0.0]
        p1 = np.r_[profile[next_idx], 0.0]
        q0 = np.r_[profile[idx], SPAN]
        q1 = np.r_[profile[next_idx], SPAN]
        triangles.extend(((center_front, p1, p0), (center_back, q0, q1)))

    triangles = np.asarray(triangles)
    return [triangles[:, 0, :], triangles[:, 1, :], triangles[:, 2, :]]


def shape_functions(geometry, volume):
    """Create paired front/back 2-D FFD motions for one element."""
    pts = geometry.nom_getDVGeo().getLocalIndex(volume)
    direction_y = np.array([0.0, 1.0, 0.0])
    functions = []
    for i in range(1, pts.shape[0] - 1):
        for j in range(pts.shape[1]):
            functions.append({pts[i, j, 0]: direction_y, pts[i, j, 1]: direction_y})
    # Preserve closed LE/TE points while allowing local radius/thickness changes.
    for i in (0, pts.shape[0] - 1):
        functions.append(
            {
                pts[i, 0, 0]: direction_y,
                pts[i, 0, 1]: direction_y,
                pts[i, 1, 0]: -direction_y,
                pts[i, 1, 1]: -direction_y,
            }
        )
    return functions


class FFDSecondDifferenceComp(om.ExplicitComponent):
    """Differentiable control-lattice fairness for both sides of one element."""

    def initialize(self):
        self.options.declare("n_streamwise", types=int)

    def setup(self):
        n_streamwise = self.options["n_streamwise"]
        lower, upper = second_difference_matrices(n_streamwise)
        self._lower_matrix = lower
        self._upper_matrix = upper
        n_design = lower.shape[1]
        n_difference = lower.shape[0]
        # Shape variables are physical metres, but the existing pyGeo/MPhys
        # interface intentionally leaves them unitless in OpenMDAO metadata.
        self.add_input("shape", val=np.zeros(n_design))
        self.add_output("lower_second_difference", val=np.zeros(n_difference))
        self.add_output("upper_second_difference", val=np.zeros(n_difference))
        self.declare_partials(
            "lower_second_difference", "shape", val=lower
        )
        self.declare_partials(
            "upper_second_difference", "shape", val=upper
        )

    def compute(self, inputs, outputs):
        outputs["lower_second_difference"] = self._lower_matrix @ inputs["shape"]
        outputs["upper_second_difference"] = self._upper_matrix @ inputs["shape"]


class CumulativeCurvatureVariationConstraint(GeometricConstraint):
    """Smooth cumulative profile-fairness ratios with exact DVGeo chaining."""

    def __init__(self, name, profile_points, reference_points, dvgeo):
        super().__init__(
            name=name,
            nCon=2,
            lower=None,
            upper=PROFILE_MAX_CURVATURE_VARIATION_RATIO,
            scale=1.0 / PROFILE_MAX_CURVATURE_VARIATION_RATIO,
            DVGeo=dvgeo,
            addToPyOpt=False,
        )
        self.layout = build_profile_layout(
            profile_points,
            edge_exclusion=PROFILE_FAIRNESS_EDGE_EXCLUSION,
            smoothing_points=PROFILE_FAIRNESS_SMOOTHING_POINTS,
        )
        reference_layout = build_profile_layout(
            reference_points,
            edge_exclusion=PROFILE_FAIRNESS_EDGE_EXCLUSION,
            smoothing_points=PROFILE_FAIRNESS_SMOOTHING_POINTS,
        )
        self.reference_variations = np.real(
            curvature_variations(
                reference_points,
                reference_layout,
                PROFILE_FAIRNESS_SMOOTHING_POINTS,
                PROFILE_FAIRNESS_ABS_SMOOTHING,
            )
        )
        self.coords = np.column_stack(
            (
                np.asarray(profile_points, dtype=float),
                np.full(len(profile_points), 0.5 * SPAN),
            )
        )
        self.DVGeo.addPointSet(self.coords, self.name)

    def _ratios(self, points_2d):
        return curvature_variation_ratios(
            points_2d,
            self.layout,
            self.reference_variations,
            PROFILE_FAIRNESS_SMOOTHING_POINTS,
            PROFILE_FAIRNESS_ABS_SMOOTHING,
        )

    def evalFunctions(self, funcs, config):
        self.coords = self.DVGeo.update(self.name, config=config)
        funcs[self.name] = np.real_if_close(self._ratios(self.coords[:, :2]))

    def evalFunctionsSens(self, funcsSens, config):
        if self.DVGeo.getNDV() <= 0:
            return
        jacobian_2d = complex_step_coordinate_jacobian(
            self._ratios, self.coords[:, :2]
        )
        jacobian_3d = np.zeros((2, self.coords.shape[0], 3))
        jacobian_3d[:, :, :2] = jacobian_2d
        funcsSens[self.name] = self.DVGeo.totalSensitivity(
            jacobian_3d, self.name, config=config
        )

    def writeTecplot(self, handle):
        handle.write(f"Zone T={self.name}\n")
        for point in self.coords:
            handle.write(f"{point[0]:.16e} {point[1]:.16e} {point[2]:.16e}\n")


def read_profile_points(path):
    points = np.loadtxt(path, skiprows=1)
    points = np.asarray(points, dtype=float)
    if points.ndim != 2 or points.shape[0] < 20 or points.shape[1] < 2:
        raise ValueError(f"Invalid curvature profile: {path}")
    return points[:, :2]


class Top(Multipoint):
    def setup(self):
        builder = DAFoamBuilder(da_options, mesh_options, scenario="aerodynamic")
        builder.initialize(self.comm)
        self.aero_builder = builder
        builder.DASolver.solver = _ContiguousCythonBoundary(
            builder.DASolver.solver, "solver"
        )
        builder.DASolver.solverAD = _ContiguousCythonBoundary(
            builder.DASolver.solverAD, "solverAD"
        )
        if PRIMAL_STOPPING_POLICY["cl_enabled"]:
            reporter = report_primal_stop if self.comm.rank == 0 else None
            # Only rank 0 prints solver statistics; it tees descriptor 1 and
            # broadcasts the parsed criterion so every rank decides alike.
            capture = StdoutTee if self.comm.rank == 0 else NullCapture
            for attribute in ("solver", "solverAD"):
                setattr(builder.DASolver, attribute, PrimalStoppingBoundary(
                    getattr(builder.DASolver, attribute), PRIMAL_STOPPING_POLICY,
                    reporter, comm=self.comm, capture=capture,
                    seed_state=SEED_STATE["state"],
                    owner_resolver=scenario_owner_from_stack,
                    state_reporter=(report_primal_state
                                    if self.comm.rank == 0 and attribute == "solver" else None),
                ))
        self.add_subsystem("dvs", om.IndepVarComp(), promotes=["*"])
        self.add_subsystem("mesh", builder.get_mesh_coordinate_subsystem())
        self.add_subsystem("geometry", OM_DVGEOCOMP(file="FFD/twoElementFFD.xyz", type="ffd"))
        self.add_subsystem(
            "main_fairness",
            FFDSecondDifferenceComp(n_streamwise=MAIN_FFD_STREAMWISE),
        )
        self.add_subsystem(
            "flap_fairness",
            FFDSecondDifferenceComp(n_streamwise=FLAP_FFD_STREAMWISE),
        )
        self.mphys_add_scenario("high_lift", ScenarioAerodynamic(aero_builder=builder))
        if ENABLE_STALL_SLOPE_CONSTRAINT:
            # This component must execute before the probe scenario. OpenMDAO
            # otherwise evaluates stall_probe with its zero-valued initial
            # patch velocity on the first model pass.
            self.add_subsystem(
                "probe_flow",
                om.ExecComp(
                    "patchV_probe = patchV_primary + offset",
                    patchV_probe=np.zeros(2),
                    patchV_primary=np.zeros(2),
                    offset=np.array([0.0, -STALL_PROBE_DELTA_DEG]),
                ),
            )
            self.mphys_add_scenario("stall_probe", ScenarioAerodynamic(aero_builder=builder))
            self.add_subsystem(
                "stall_margin",
                om.ExecComp("value = cl_primary - cl_probe"),
            )
        self.connect("mesh.x_aero0", "geometry.x_aero0_geometry_input")
        aero_targets = ["high_lift.x_aero"]
        if ENABLE_STALL_SLOPE_CONSTRAINT:
            aero_targets.append("stall_probe.x_aero")
        self.connect("geometry.x_aero0_geometry_output", aero_targets)

    def configure(self):
        surface_points = self.mesh.mphys_get_surface_mesh()
        self.geometry.nom_add_discipline_coords(
            MPhysVariables.Aerodynamics.Surface.Geometry, surface_points
        )

        all_triangles = self.mesh.mphys_get_triangulated_surface()
        self.geometry.nom_setConstraintSurface(all_triangles)

        # GeoGrad operates on separate, watertight surfaces. Embedding both
        # point sets in DVGeometry makes its analytic sensitivities include
        # flap rigid motion and both elements' FFD shape variables.
        self.geometry.nom_setConstraintSurface(
            triangulated_prism("cad/main.dat"),
            name="mainGeoGrad",
            addToDVGeo=True,
            surfFormat="point-point",
        )
        self.geometry.nom_setConstraintSurface(
            triangulated_prism("cad/flap.dat"),
            name="flapGeoGrad",
            addToDVGeo=True,
            surfFormat="point-point",
        )
        self.geometry.nom_addTriangulatedSurfaceConstraint(
            "slotGeoGrad",
            surface_1_name="mainGeoGrad",
            surface_2_name="flapGeoGrad",
            rho=GEOGRAD_RHO,
            heuristic_dist=1.0,
            max_perim=1.0,
        )

        flap_axis_x, flap_axis_y = flap_point(0.015)
        flap_axis = Curve(
            x=[flap_axis_x, flap_axis_x],
            y=[flap_axis_y, flap_axis_y],
            z=[0.0, SPAN],
            k=2,
        )
        self.geometry.nom_addRefAxis(
            name="flapAxis", curve=flap_axis, axis="z", volumes=[1], raySize=5
        )

        def rotate_flap(value, geo):
            for idx in range(2):
                geo.rot_z["flapAxis"].coef[idx] = -value[0]

        def translate_flap(value, geo):
            coefficients = geo.extractCoef("flapAxis")
            coefficients[:, 0] += value[0]
            coefficients[:, 1] += value[1]
            geo.restoreCoef(coefficients, "flapAxis")

        self.geometry.nom_addGlobalDV("flapRotation", value=[0.0], func=rotate_flap)
        self.geometry.nom_addGlobalDV("flapTranslation", value=np.zeros(2), func=translate_flap)

        main_shapes = shape_functions(self.geometry, 0)
        flap_shapes = shape_functions(self.geometry, 1)
        expected_main_shapes = 2 * (MAIN_FFD_STREAMWISE - 2) + 2
        expected_flap_shapes = 2 * (FLAP_FFD_STREAMWISE - 2) + 2
        if len(main_shapes) != expected_main_shapes or len(flap_shapes) != expected_flap_shapes:
            raise RuntimeError(
                "FFD fairness topology does not match shape-function topology: "
                f"main {len(main_shapes)}/{expected_main_shapes}, "
                f"flap {len(flap_shapes)}/{expected_flap_shapes}"
            )
        self.geometry.nom_addShapeFunctionDV("mainShape", shapes=main_shapes)
        self.geometry.nom_addShapeFunctionDV("flapShape", shapes=flap_shapes)
        if OPT_STAGE in {"joint", "shape"}:
            reference_profiles = {
                "main": PROFILE_FAIRNESS_REFERENCE_DIR / "main.dat",
                "flap": PROFILE_FAIRNESS_REFERENCE_DIR / "flap.dat",
            }
            for path in reference_profiles.values():
                if not path.is_file():
                    raise FileNotFoundError(
                        f"Cumulative curvature reference profile is missing: {path}"
                    )
            curvature_constraints = self.geometry.nom_getDVCon().constraints
            curvature_constraints.setdefault("cumulativeCurvatureVariation", {})
            for element in ("main", "flap"):
                name = f"{element}CumulativeFairness"
                curvature_constraints["cumulativeCurvatureVariation"][name] = (
                    CumulativeCurvatureVariationConstraint(
                        name=name,
                        profile_points=read_profile_points(f"cad/{element}.dat"),
                        reference_points=read_profile_points(reference_profiles[element]),
                        dvgeo=self.geometry.nom_getDVGeo(),
                    )
                )
                # Vector order is suction side, then pressure side.
                self.geometry.add_output(
                    name, distributed=False, val=np.ones(2), shape=2
                )
        if WRITE_NATIVE_FFD_SNAPSHOTS:
            self.high_lift.coupling.solver.add_dvgeo(self.geometry.nom_getDVGeo())

        eps = 1.0e-5
        main_le = [[0.02, 0.0, eps], [0.02, 0.0, SPAN - eps]]
        main_te = [[0.78, 0.0, eps], [0.78, 0.0, SPAN - eps]]
        self.geometry.nom_addThicknessConstraints2D(
            "mainThickness", main_le, main_te, nSpan=2, nChord=25
        )
        self.geometry.nom_addVolumeConstraint("mainVolume", main_le, main_te, nSpan=2, nChord=25)

        flap_le_xy = flap_point(0.015)
        flap_te_xy = flap_point(0.305)
        flap_le = [[*flap_le_xy, eps], [*flap_le_xy, SPAN - eps]]
        flap_te = [[*flap_te_xy, eps], [*flap_te_xy, SPAN - eps]]
        self.geometry.nom_addThicknessConstraints2D(
            "flapThickness", flap_le, flap_te, nSpan=2, nChord=18
        )
        self.geometry.nom_addVolumeConstraint("flapVolume", flap_le, flap_te, nSpan=2, nChord=18)

        self.dvs.add_output("patchV", val=np.array([U0, AOA0]))
        self.dvs.add_output("flapRotation", val=np.array([0.0]))
        self.dvs.add_output("flapTranslation", val=np.zeros(2))
        self.dvs.add_output("mainShape", val=np.zeros(len(main_shapes)))
        self.dvs.add_output("flapShape", val=np.zeros(len(flap_shapes)))

        self.connect("patchV", "high_lift.patchV")
        if ENABLE_STALL_SLOPE_CONSTRAINT:
            self.connect("patchV", "probe_flow.patchV_primary")
            self.connect("probe_flow.patchV_probe", "stall_probe.patchV")
            self.connect("high_lift.aero_post.CL", "stall_margin.cl_primary")
            self.connect("stall_probe.aero_post.CL", "stall_margin.cl_probe")
        self.connect("flapRotation", "geometry.flapRotation")
        self.connect("flapTranslation", "geometry.flapTranslation")
        self.connect("mainShape", "geometry.mainShape")
        self.connect("flapShape", "geometry.flapShape")
        self.connect("mainShape", "main_fairness.shape")
        self.connect("flapShape", "flap_fairness.shape")

        if OPT_STAGE in {"joint", "position"}:
            self.add_design_var(
                "patchV",
                indices=[1],
                lower=AOA_DESIGN_LOWER,
                upper=AOA_DESIGN_UPPER,
                scaler=AOA_DV_SCALER,
            )
            self.add_design_var(
                "flapRotation",
                lower=FLAP_ROTATION_DESIGN_LOWER,
                upper=FLAP_ROTATION_DESIGN_UPPER,
                scaler=FLAP_ROTATION_DV_SCALER,
            )
            self.add_design_var(
                "flapTranslation",
                lower=FLAP_TRANSLATION_DESIGN_LOWER,
                upper=FLAP_TRANSLATION_DESIGN_UPPER,
                scaler=FLAP_TRANSLATION_DV_SCALER,
            )
        if OPT_STAGE in {"joint", "shape"}:
            self.add_design_var(
                "mainShape",
                lower=-MAIN_SHAPE_BOUND,
                upper=MAIN_SHAPE_BOUND,
                scaler=MAIN_SHAPE_DV_SCALER,
            )
            self.add_design_var(
                "flapShape",
                lower=-FLAP_SHAPE_BOUND,
                upper=FLAP_SHAPE_BOUND,
                scaler=FLAP_SHAPE_DV_SCALER,
            )
            main_fairness_limit = FFD_SECOND_DIFFERENCE_FRACTION * MAIN_SHAPE_BOUND
            flap_fairness_limit = FFD_SECOND_DIFFERENCE_FRACTION * FLAP_SHAPE_BOUND
            for surface in ("lower", "upper"):
                self.add_constraint(
                    f"main_fairness.{surface}_second_difference",
                    lower=-main_fairness_limit,
                    upper=main_fairness_limit,
                    scaler=1.0 / main_fairness_limit,
                )
                self.add_constraint(
                    f"flap_fairness.{surface}_second_difference",
                    lower=-flap_fairness_limit,
                    upper=flap_fairness_limit,
                    scaler=1.0 / flap_fairness_limit,
                )
            for element in ("main", "flap"):
                self.add_constraint(
                    f"geometry.{element}CumulativeFairness",
                    upper=PROFILE_MAX_CURVATURE_VARIATION_RATIO,
                    scaler=1.0 / PROFILE_MAX_CURVATURE_VARIATION_RATIO,
                )

        # OpenMDAO/pyOptSparse minimizes; a negative scaler maximizes CL directly.
        self.add_objective("high_lift.aero_post.CL", scaler=-1.0)
        if ENABLE_STALL_SLOPE_CONSTRAINT:
            # A non-negative backward secant keeps the operating point on the
            # rising side of the lift curve without prescribing a manually
            # tuned distance from stall.
            self.add_constraint("stall_margin.value", lower=0.0, scaler=10.0)
        if ENABLE_SKEWNESS_CONSTRAINT:
            self.add_constraint("high_lift.aero_post.skewness", upper=MESH_SKEWNESS_MAX)
        self.add_constraint(
            "high_lift.aero_post.nonOrtho", upper=MESH_NONORTHO_MAX, scaler=0.02
        )
        if ENABLE_CF_MARGIN_CONSTRAINT:
            # Smoothed low-friction area fraction of each element, kept below
            # the value calibrated on the baseline polar.
            self.add_constraint(
                "high_lift.aero_post.mainCfMargin",
                upper=CF_MARGIN_CAPS["main"],
                scaler=1.0 / CF_MARGIN_CAPS["main"],
            )
            self.add_constraint(
                "high_lift.aero_post.flapCfMargin",
                upper=CF_MARGIN_CAPS["flap"],
                scaler=1.0 / CF_MARGIN_CAPS["flap"],
            )
        if ENABLE_SEPARATION_OPT_CONSTRAINT:
            # Broad catastrophic-separation guard. Fresh-mesh strict primal
            # and adjoint restartability remain authoritative.
            self.add_constraint(
                "high_lift.aero_post.mainSeparation",
                upper=OPT_MAIN_SEPARATION_LIMIT,
                scaler=1.0 / MAIN_SEPARATION_LIMIT,
            )
            self.add_constraint(
                "high_lift.aero_post.flapSeparation",
                upper=OPT_FLAP_SEPARATION_LIMIT,
                scaler=1.0 / FLAP_SEPARATION_LIMIT,
            )
        main_thickness_bounds = local_ratio_bounds(
            MAIN_THICKNESS_CUMULATIVE, THICKNESS_RATIO_MIN, THICKNESS_RATIO_MAX
        )
        main_volume_bounds = local_ratio_bounds(
            MAIN_VOLUME_CUMULATIVE, VOLUME_RATIO_MIN, VOLUME_RATIO_MAX
        )
        flap_thickness_bounds = local_ratio_bounds(
            FLAP_THICKNESS_CUMULATIVE, THICKNESS_RATIO_MIN, THICKNESS_RATIO_MAX
        )
        flap_volume_bounds = local_ratio_bounds(
            FLAP_VOLUME_CUMULATIVE, VOLUME_RATIO_MIN, VOLUME_RATIO_MAX
        )
        self.add_constraint(
            "geometry.mainThickness",
            lower=main_thickness_bounds[0],
            upper=main_thickness_bounds[1],
        )
        self.add_constraint(
            "geometry.mainVolume", lower=main_volume_bounds[0], upper=main_volume_bounds[1]
        )
        self.add_constraint(
            "geometry.flapThickness",
            lower=flap_thickness_bounds[0],
            upper=flap_thickness_bounds[1],
        )
        self.add_constraint(
            "geometry.flapVolume", lower=flap_volume_bounds[0], upper=flap_volume_bounds[1]
        )
        self.add_constraint("geometry.slotGeoGrad_KS", upper=GEOGRAD_SLOT_KS_MAX, scaler=40.0)
        self.add_constraint("geometry.slotGeoGrad_perim", upper=0.0, scaler=10.0)


problem = om.Problem(model=Top())
problem.driver = om.pyOptSparseDriver()
problem.driver.options["optimizer"] = args.optimizer
problem.driver.options["debug_print"] = ["nl_cons", "objs", "desvars"]
problem.driver.options["print_opt_prob"] = True
problem.driver.hist_file = os.environ.get("OPT_HISTORY_FILE", "OptView.hst")
# OpenMDAO converts this signal to pyOptSparse fail=2, which UNO reports as a
# clean user termination.  The lift monitor signals every MPI rank together.
problem.driver.options["user_terminate_signal"] = signal.SIGUSR1

if args.optimizer == "Uno":
    problem.driver.opt_settings = {
        # Retain the filtersqp preset's native trust-region/filter
        # globalization. The previous LS/merit overrides produced long Armijo
        # backtracking sequences and feasibility resets on noisy CFD trials.
        "preset": "filtersqp",
        "hessian_model": "LBFGS",
        "max_iterations": OPT_MAX_ITERATIONS,
        "primal_tolerance": UNO_PRIMAL_TOL,
        "loose_primal_tolerance": UNO_LOOSE_PRIMAL_TOL,
        "dual_tolerance": UNO_DUAL_TOL,
        "loose_dual_tolerance": UNO_LOOSE_DUAL_TOL,
        "quasi_newton_memory_size": 50,
        "logger": "INFO",
        "logger_stream": os.environ.get("OPT_LOG_FILE", "opt_Uno.txt"),
    }
    if OPT_STAGE in {"position", "joint"}:
        # Position-stage trial failures in the completed workflow contracted
        # the default radius from 10 to 0.039 before the first usable step.
        # Start at the observed reliable scale and avoid repeated full CFD
        # failures while retaining FilterSQP's trust-region globalization.
        problem.driver.opt_settings["TR_radius"] = 1.0e-1 if OPT_STAGE == "joint" else 5.0e-2
elif args.optimizer == "IPOPT":
    problem.driver.opt_settings = {
        "tol": 1.0e-5,
        "constr_viol_tol": 1.0e-5,
        "acceptable_tol": 5.0e-4,
        "max_iter": 120,
        "print_level": 5,
        "output_file": "opt_IPOPT.txt",
        "mu_strategy": "adaptive",
        "limited_memory_max_history": 20,
        "nlp_scaling_method": "none",
        "alpha_for_y": "full",
        "recalc_y": "yes",
    }
else:
    problem.driver.opt_settings = {"ACC": 1.0e-5, "MAXIT": 120, "IFILE": "opt_SLSQP.txt"}

problem.setup(mode="rev")
# N2 traverses distributed model metadata and must be called collectively.
# It is disabled by default because it is not needed by the solver/optimizer.
if os.environ.get("WRITE_N2", "0") == "1":
    om.n2(problem, show_browser=False, outfile="mphys.html")

if args.task == "setup_only":
    if MPI.COMM_WORLD.rank == 0:
        print("DAFoam/MPhys model setup completed successfully.")
elif args.task == "function_values":
    # Evaluate every DAFoam function on the fields and mesh read from disk,
    # in the original and in the ADR library. No primal solution, no adjoint:
    # used to compare binaries and the offline reconstruction on frozen states.
    frozen_solver = problem.model.aero_builder.get_solver()
    frozen_patch_velocity = np.array([U0, AOA0], dtype=float)
    for frozen_library in (frozen_solver.solver, frozen_solver.solverAD):
        frozen_library.setSolverInput("patchV", "patchVelocity", 2, frozen_patch_velocity, np.zeros(2))
        # DAFoam resets boundary conditions (primalBC, wall-function nut) at
        # initialisation: make boundary values and intermediate variables
        # consistent with the states read from disk, as the adjoint does.
        frozen_library.updateStateBoundaryConditions()
    frozen_values = {
        name: {
            "original": float(frozen_solver.solver.calcFunction(name)),
            "ADR": float(frozen_solver.solverAD.calcFunction(name)),
        }
        for name in da_options["function"]
    }
    if MPI.COMM_WORLD.rank == 0:
        frozen_report = {
            "task": "function_values",
            "no_primal": True,
            "aoa_deg": AOA0,
            "U0": U0,
            "mpi_ranks": MPI.COMM_WORLD.size,
            "flow_model": FLOW_PROVENANCE,
            "functions": {name: dict(options) for name, options in da_options["function"].items()},
            "values": frozen_values,
            "cf_margin_options": CF_MARGIN_OPTIONS,
        }
        Path("logs").mkdir(exist_ok=True)
        Path(os.environ.get("FUNCTION_VALUES_OUTPUT", "logs/function_values.json")).write_text(
            json.dumps(frozen_report, indent=2) + "\n"
        )
        print(json.dumps(frozen_values, indent=2))
elif args.task == "geometry_only":
    # Evaluate the FFD and GeoGrad constraint without a primal CFD solution.
    problem.final_setup()
    for subsystem_name in ("dvs", "mesh", "geometry"):
        problem.model._transfer("nonlinear", "fwd", subsystem_name)
        getattr(problem.model, subsystem_name).run_solve_nonlinear()
    if MPI.COMM_WORLD.rank == 0:
        result = {
            "slotGeoGrad_KS": float(np.ravel(problem.get_val("geometry.slotGeoGrad_KS"))[0]),
            "slotGeoGrad_KS_upper": GEOGRAD_SLOT_KS_MAX,
            "slotGeoGrad_perim": float(np.ravel(problem.get_val("geometry.slotGeoGrad_perim"))[0]),
        }
        if OPT_STAGE in {"joint", "shape"}:
            result["main_cumulative_fairness"] = np.ravel(
                problem.get_val("geometry.mainCumulativeFairness")
            ).tolist()
            result["flap_cumulative_fairness"] = np.ravel(
                problem.get_val("geometry.flapCumulativeFairness")
            ).tolist()
            result["cumulative_fairness_upper"] = (
                PROFILE_MAX_CURVATURE_VARIATION_RATIO
            )
        print(json.dumps(result, indent=2))
elif args.task == "run_driver":
    pid_dir = Path(os.environ.get("OPTIMIZER_PID_DIR", "logs/optimizer_pids"))
    pid_dir.mkdir(parents=True, exist_ok=True)
    pid_file = pid_dir / f"rank_{MPI.COMM_WORLD.rank:04d}.pid"
    pid_file.write_text(f"{os.getpid()}\n", encoding="utf-8")
    MPI.COMM_WORLD.Barrier()
    if MPI.COMM_WORLD.rank == 0:
        settings = {
            "flow_model": FLOW_PROVENANCE,
            "primal_stopping": PRIMAL_STOPPING_POLICY,
            "uno_primal_tolerance": UNO_PRIMAL_TOL,
            "uno_dual_tolerance": UNO_DUAL_TOL,
            "uno_loose_primal_tolerance": UNO_LOOSE_PRIMAL_TOL,
            "uno_loose_dual_tolerance": UNO_LOOSE_DUAL_TOL,
            "max_iterations": OPT_MAX_ITERATIONS,
            "user_terminate_signal": "SIGUSR1",
            "physical_main_separation_limit": MAIN_SEPARATION_LIMIT,
            "physical_flap_separation_limit": FLAP_SEPARATION_LIMIT,
            "optimizer_main_separation_limit": OPT_MAIN_SEPARATION_LIMIT,
            "optimizer_flap_separation_limit": OPT_FLAP_SEPARATION_LIMIT,
            "separation_measure_mode": SEPARATION_MEASURE_MODE,
            "stall_slope_constraint": ENABLE_STALL_SLOPE_CONSTRAINT,
            "separation_optimizer_constraint": ENABLE_SEPARATION_OPT_CONSTRAINT,
            "cf_margin_constraint": ENABLE_CF_MARGIN_CONSTRAINT,
            "cf_margin_caps": CF_MARGIN_CAPS,
            "cf_margin_options": CF_MARGIN_OPTIONS,
            "skewness_constraint": ENABLE_SKEWNESS_CONSTRAINT,
            "idwarp_use_rotations": IDWARP_USE_ROTATIONS,
            "stall_probe_delta_deg": STALL_PROBE_DELTA_DEG,
            "design_variable_scalers": {
                "aoa": AOA_DV_SCALER,
                "flap_rotation": FLAP_ROTATION_DV_SCALER,
                "flap_translation": FLAP_TRANSLATION_DV_SCALER,
                "main_shape": MAIN_SHAPE_DV_SCALER,
                "flap_shape": FLAP_SHAPE_DV_SCALER,
            },
            "ffd_fairness": {
                "second_difference_fraction": FFD_SECOND_DIFFERENCE_FRACTION,
                "main_limit_m": FFD_SECOND_DIFFERENCE_FRACTION * MAIN_SHAPE_BOUND,
                "flap_limit_m": FFD_SECOND_DIFFERENCE_FRACTION * FLAP_SHAPE_BOUND,
            },
            "cumulative_curvature_fairness": {
                "constraint_names": [
                    "geometry.mainCumulativeFairness",
                    "geometry.flapCumulativeFairness",
                ],
                "component_order": ["suction", "pressure"],
                "maximum_ratio": PROFILE_MAX_CURVATURE_VARIATION_RATIO,
                "reference_directory": str(PROFILE_FAIRNESS_REFERENCE_DIR),
                "edge_exclusion": PROFILE_FAIRNESS_EDGE_EXCLUSION,
                "smoothing_points": PROFILE_FAIRNESS_SMOOTHING_POINTS,
                "absolute_smoothing": PROFILE_FAIRNESS_ABS_SMOOTHING,
            },
            "local_trust_window": {
                "aoa_deg": LOCAL_AOA_TRUST_DEG,
                "flap_rotation_deg": LOCAL_FLAP_ROTATION_TRUST_DEG,
                "flap_translation_m": LOCAL_FLAP_TRANSLATION_TRUST_M,
                "main_shape_m": MAIN_SHAPE_BOUND,
                "flap_shape_m": FLAP_SHAPE_BOUND,
            },
        }
        Path("logs").mkdir(exist_ok=True)
        Path("logs/optimizer_settings.json").write_text(
            json.dumps(settings, indent=2) + "\n", encoding="utf-8"
        )
    try:
        problem.run_driver()
    finally:
        pid_file.unlink(missing_ok=True)
elif args.task in {"run_model", "run_primary"}:
    problem.run_model()
    if MPI.COMM_WORLD.rank == 0:
        result = {
            "CL": float(np.ravel(problem.get_val("high_lift.aero_post.CL"))[0]),
            "CD": float(np.ravel(problem.get_val("high_lift.aero_post.CD"))[0]),
            "aoa_deg": float(problem.get_val("patchV")[1]),
            "optimization_stage": OPT_STAGE,
            "primal_mode": "cold" if COLD_START_PRIMAL else "strict",
            "primal_stopping": PRIMAL_STOPPING_POLICY,
            "primal_stops": PRIMAL_STOP_RECORDS,
            "field_scenario": "high_lift",
            "flow_model": FLOW_PROVENANCE,
            "stall_probe_enabled": ENABLE_STALL_SLOPE_CONSTRAINT,
            "mesh_skewness": float(np.ravel(problem.get_val("high_lift.aero_post.skewness"))[0]),
            "mesh_skewness_limit": MESH_SKEWNESS_MAX,
            "mesh_skewness_constraint": ENABLE_SKEWNESS_CONSTRAINT,
            "mesh_nonortho": float(np.ravel(problem.get_val("high_lift.aero_post.nonOrtho"))[0]),
            "mesh_nonortho_limit": MESH_NONORTHO_MAX,
        }
        if ENABLE_STALL_SLOPE_CONSTRAINT:
            result.update(
                {
                    "stall_probe_aoa_deg": float(
                        np.ravel(problem.get_val("probe_flow.patchV_probe"))[1]
                    ),
                    "stall_probe_CL": float(
                        np.ravel(problem.get_val("stall_probe.aero_post.CL"))[0]
                    ),
                    "lift_slope_margin": float(
                        np.ravel(problem.get_val("stall_margin.value"))[0]
                    ),
                    "lift_slope_margin_limit": 0.0,
                    "stall_probe_delta_deg": STALL_PROBE_DELTA_DEG,
                }
            )
        if ENABLE_SEPARATION_CONSTRAINT:
            result.update(
                {
                    "main_separation": float(
                        np.ravel(problem.get_val("high_lift.aero_post.mainSeparation"))[0]
                    ),
                    "flap_separation": float(
                        np.ravel(problem.get_val("high_lift.aero_post.flapSeparation"))[0]
                    ),
                    "main_separation_limit": MAIN_SEPARATION_LIMIT,
                    "flap_separation_limit": FLAP_SEPARATION_LIMIT,
                    "optimizer_main_separation_limit": OPT_MAIN_SEPARATION_LIMIT,
                    "optimizer_flap_separation_limit": OPT_FLAP_SEPARATION_LIMIT,
                    "separation_tau_ref_pa": SEPARATION_TAU_REF,
                    "separation_tau_ref_solver": SEPARATION_TAU_REF_SOLVER,
                    "separation_softplus_beta": SEPARATION_SOFTPLUS_BETA,
                    "separation_measure_mode": SEPARATION_MEASURE_MODE,
                }
            )
        if ENABLE_CF_MARGIN_RESPONSE:
            result.update(
                {
                    "main_cf_margin": float(
                        np.ravel(problem.get_val("high_lift.aero_post.mainCfMargin"))[0]
                    ),
                    "flap_cf_margin": float(
                        np.ravel(problem.get_val("high_lift.aero_post.flapCfMargin"))[0]
                    ),
                    "cf_margin_options": CF_MARGIN_OPTIONS,
                }
            )
        Path("logs").mkdir(exist_ok=True)
        result_path = (
            Path("logs/primary_state.json")
            if args.task == "run_primary"
            else Path("logs/baseline.json")
        )
        result_path.write_text(json.dumps(result, indent=2) + "\n")
        print(json.dumps(result, indent=2))
elif args.task == "solver_input_check":
    problem.run_model()
    if MPI.COMM_WORLD.rank == 0:
        print("Both DAFoam scenarios accepted contiguous solver inputs.")
elif args.task == "compute_totals":
    problem.run_model()
    totals = problem.compute_totals()
    if MPI.COMM_WORLD.rank == 0:
        print(totals)
elif args.task == "compute_validation_adjoint":
    # Robust remesh validation needs to prove that the new branch supports
    # the aerodynamic objective adjoint. Recomputing the complete 119-row
    # optimizer Jacobian here duplicates work performed at the next cycle and
    # makes validation scale with every diagnostic constraint.
    problem.run_model()
    totals = problem.compute_totals(of=["high_lift.aero_post.CL"])
    if MPI.COMM_WORLD.rank == 0:
        print(totals)
elif args.task in {"derivative_point", "derivative_totals"}:
    # Fixed-connectivity derivative experiments (adaptive-topology T07). The
    # restored seed mesh is only deformed by pyGeo + IDWarp (never remeshed).
    # Each leg sets physical design variables (checkpoint base + increment) and
    # evaluates both scenarios with residual-only stopping; the totals task adds
    # the complete optimizer Jacobian in physical units (driver_scaling=False).
    from post.topology import derivatives as derivative_tools

    derivative_tools.require_residual_only(PRIMAL_STOPPING_POLICY)
    derivative_point = derivative_tools.load_point(os.environ["DERIVATIVE_POINT_FILE"])
    derivative_base = {
        "patchV": [U0, AOA0],
        "flapRotation": [0.0],
        "flapTranslation": [0.0, 0.0],
        "mainShape": [0.0] * (2 * (MAIN_FFD_STREAMWISE - 2) + 2),
        "flapShape": [0.0] * (2 * (FLAP_FFD_STREAMWISE - 2) + 2),
    }
    derivative_report = {
        "schema_version": 1,
        "task": args.task,
        "point": derivative_point,
        "base_design_variables": derivative_base,
        "policy": PRIMAL_STOPPING_POLICY,
        "constants": {
            "U0": U0,
            "AOA0": AOA0,
            "flow_model": FLOW_MODEL,
            "flow_solver": FLOW_COEFFICIENTS["solver"],
            "mpi_ranks": MPI.COMM_WORLD.size,
            "opt_stage": OPT_STAGE,
            "checkMeshThreshold": da_options["checkMeshThreshold"],
            "idwarp_use_rotations": IDWARP_USE_ROTATIONS,
            "skewness_constraint": ENABLE_SKEWNESS_CONSTRAINT,
            "primalMinResTol": da_options["primalMinResTol"],
            "gmresRelTol": da_options["adjEqnOption"]["gmresRelTol"],
            "stall_probe_enabled": ENABLE_STALL_SLOPE_CONSTRAINT,
            "MESH_SKEWNESS_MAX": MESH_SKEWNESS_MAX,
            "MESH_NONORTHO_MAX": MESH_NONORTHO_MAX,
            "GEOGRAD_SLOT_KS_MAX": GEOGRAD_SLOT_KS_MAX,
            "flap_axis_point_m": list(flap_point(0.015)),
            "profile_fairness_reference_dir": str(PROFILE_FAIRNESS_REFERENCE_DIR),
            "cf_margin_options": CF_MARGIN_OPTIONS,
        },
        "legs": [],
    }
    for derivative_leg in derivative_point["legs"]:
        for name, value in derivative_tools.leg_values(
            derivative_base, derivative_leg.get("increments", {})
        ).items():
            problem.set_val(name, np.asarray(value, dtype=float))
        derivative_record = {"label": derivative_leg["label"], "analysis_error": None}
        try:
            problem.run_model()
        except om.AnalysisError as error:
            derivative_record["analysis_error"] = str(error) or "AnalysisError"
        derivative_record.update(
            derivative_tools.collect_point(
                problem,
                extra_values=(
                    ("high_lift.aero_post.mainCfMargin", "high_lift.aero_post.flapCfMargin")
                    if ENABLE_CF_MARGIN_RESPONSE
                    else ()
                ),
            )
        )
        derivative_report["legs"].append(derivative_record)
        if derivative_record["analysis_error"]:
            break  # never start a later leg from a failed state
    if args.task == "derivative_totals" and not any(
        leg["analysis_error"] for leg in derivative_report["legs"]
    ):
        # Study-only: DERIVATIVE_TOTALS_OF restricts the adjoint right-hand sides to the listed
        # outputs (bounded pilots); without it the complete optimizer Jacobian is computed.
        derivative_only_of = [
            name.strip() for name in os.environ.get("DERIVATIVE_TOTALS_OF", "").split(",") if name.strip()
        ]
        if derivative_only_of:
            derivative_report["totals"] = derivative_tools.plain_totals(
                problem.compute_totals(of=derivative_only_of, return_format="dict", driver_scaling=False)
            )
            derivative_report["totals_only_of"] = derivative_only_of
        else:
            derivative_report["totals"] = derivative_tools.plain_totals(
                problem.compute_totals(return_format="dict", driver_scaling=False)
            )
        derivative_report["totals_driver_scaling"] = False
        # Study-only: adjoints of outputs that are not driver responses (e.g. high_lift.aero_post.CD,
        # to tell a CL-specific force-partial error from a general one), same design variables.
        derivative_extra_of = [
            name.strip() for name in os.environ.get("DERIVATIVE_EXTRA_OF", "").split(",") if name.strip()
        ]
        if derivative_extra_of:
            derivative_report["totals"].update(
                derivative_tools.plain_totals(
                    problem.compute_totals(of=derivative_extra_of, return_format="dict", driver_scaling=False)
                )
            )
            derivative_report["totals_extra_of"] = derivative_extra_of
    derivative_report["metadata"] = derivative_tools.driver_metadata(problem)
    if MPI.COMM_WORLD.rank == 0:
        derivative_tools.write_json(os.environ["DERIVATIVE_OUTPUT"], derivative_report)
elif args.task == "benchmark_iteration":
    # Time the same primal plus complete response Jacobian required by an
    # optimizer evaluation. This captures CFD, coloring, adjoints, IDWarp,
    # pyGeo, and GeoGrad at the requested MPI size.
    MPI.COMM_WORLD.Barrier()
    benchmark_start = MPI.Wtime()
    problem.run_model()
    MPI.COMM_WORLD.Barrier()
    primal_elapsed = MPI.Wtime() - benchmark_start
    problem.compute_totals()
    MPI.COMM_WORLD.Barrier()
    total_elapsed = MPI.Wtime() - benchmark_start
    if MPI.COMM_WORLD.rank == 0:
        output = Path(os.environ.get("BENCHMARK_OUTPUT", "logs/mpi_benchmark.json"))
        output.parent.mkdir(parents=True, exist_ok=True)
        result = {
            "mpi_ranks": MPI.COMM_WORLD.size,
            "primal_seconds": primal_elapsed,
            "derivatives_seconds": total_elapsed - primal_elapsed,
            "total_seconds": total_elapsed,
            "cells": 15467,
            "optimization_stage": OPT_STAGE,
            "flow_model": FLOW_MODEL,
        }
        output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(result, indent=2))
elif args.task == "check_totals":
    problem.run_model()
    problem.check_totals(compact_print=False, step=1.0e-3, form="central", step_calc="abs")
