#!/usr/bin/env python3
"""No-CFD derivative-chain diagnostic (scope change of November 11, 2026, after the T09 NO-GO).

Runs inside the solver image in a *copy* of a prepared case (October 5 seed mesh and fields), under
MPI or serially. It imports the production model through ``runpy`` (``runScript.py -task setup_only``),
so runScript.py and the image are unchanged, and it never runs a primal or adjoint solve. Stages:

A  geometry: every DVCon response (thickness, volume, slot GeoGrad KS/perimeter, cumulative fairness,
   linear constraints) against central finite differences for every geometric design variable, with
   pyGeo's TriangulatedSurfaceConstraint sensitivities as shipped and with an accumulating correction
   applied only inside this process.
B  surface + warp: DVGeo aero-surface forward/reverse products against FD; IDWarp forward/reverse
   warp derivatives against FD of the warp itself (isolated) and through DVGeo (chained).
C  mesh-quality functions: DAFoam's own primal ``calcFunction`` (nonOrtho, skewness) on warped meshes
   against its reverse-AD partial dF/dXv, and the full chain (partial -> IDWarp -> DVGeo) against the
   full-chain FD. The function definition excludes processor faces by default, so values depend on
   the decomposition; run with 1 and with 16 ranks.
D  scenario context: DAFoam keeps the last flow-angle input (patchV) between Jacobian products and both
   scenarios share one solver; CL/CD values and the CL partials are evaluated under the high-lift and
   the probe angle at the seed state.
W  IDWarp variants: forward warp derivative against FD of the warp for the production options and for
   evalMode="exact" / useRotations=False (set on the USMesh object only, restored afterwards), farfield
   motion, the nonOrtho chain, and deformed meshes gathered in global point order (``*_meshes.npz``)
   so serial and parallel warps and processor-shared points can be compared.

Writes one JSON document (rank 0) to --output. Standard numpy/mpi4py plus the image's packages.
"""
import argparse
import json
import math
import os
import platform
import runpy
import sys
import time
import traceback

import numpy as np
from mpi4py import MPI

COMM = MPI.COMM_WORLD
RANK = COMM.rank
SCHEMA_VERSION = 1

GEOMETRY_STEPS = {
    "mainShape": [1.0e-3, 1.0e-4, 1.0e-5, 1.0e-6],
    "flapShape": [1.0e-3, 1.0e-4, 1.0e-5, 1.0e-6],
    "flapTranslation": [1.0e-3, 1.0e-4, 1.0e-5, 1.0e-6],
    "flapRotation": [1.0e-1, 1.0e-2, 1.0e-3, 1.0e-4],
}
# (design variable, component, chained DV steps, linearized-direction steps); DV units (m or deg).
DIRECTIONS = [
    ("mainShape", 10, [3.0e-3, 1.5e-3, 7.5e-4, 1.0e-4, 1.0e-5, 1.0e-6], [1.0e-4, 1.0e-5, 1.0e-6, 1.0e-7]),
    ("flapRotation", 0, [0.5, 0.1, 1.0e-2, 1.0e-3, 1.0e-4], [1.0e-2, 1.0e-3, 1.0e-4, 1.0e-5]),
    ("flapTranslation", 1, [5.0e-4, 1.0e-4, 1.0e-5, 1.0e-6], [1.0e-4, 1.0e-5, 1.0e-6, 1.0e-7]),
]
MESH_FUNCTIONS = ("nonOrtho", "skewness")
ZERO = 1.0e-12


def log(message):
    if RANK == 0:
        print(f"[chain-check {time.strftime('%H:%M:%S')}] {message}", flush=True)


def gsum(value):
    return COMM.allreduce(float(value), op=MPI.SUM)


def gdot(a, b):
    return gsum(np.dot(np.ravel(a), np.ravel(b)))


def gnorm(a):
    return math.sqrt(max(gdot(a, a), 0.0))


def rel(a, b):
    """Symmetric relative difference of two scalars (0 when both are ~0)."""
    scale = max(abs(a), abs(b))
    return 0.0 if scale < ZERO else abs(a - b) / scale


def plain(value):
    """JSON-safe conversion (non-finite -> None)."""
    if isinstance(value, dict):
        return {str(k): plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [plain(v) for v in value]
    if isinstance(value, np.ndarray):
        return plain(value.tolist())
    if isinstance(value, (np.floating, float)):
        value = float(value)
        return value if math.isfinite(value) else None
    if isinstance(value, (np.integer,)):
        return int(value)
    return value


# ----------------------------------------------------------------------------- model

def build_model():
    # runScript imports ``post.*`` relative to the case root, which `python runScript.py` puts first on
    # sys.path; runpy does not, and this file lives in post/topology.
    root = os.getcwd()
    sys.path[:] = [root] + [p for p in sys.path if os.path.abspath(p or ".") != os.path.abspath(os.path.dirname(__file__))]
    sys.argv = ["runScript.py", "-task", "setup_only"]
    namespace = runpy.run_path("runScript.py", run_name="chain_check_model")
    problem = namespace["problem"]
    problem.final_setup()
    # Same evaluation as runScript's geometry_only task: no primal CFD solution.
    for name in ("dvs", "mesh", "geometry"):
        problem.model._transfer("nonlinear", "fwd", name)
        getattr(problem.model, name).run_solve_nonlinear()
    from dafoam.mphys.mphys_dafoam import DAFoamWarper
    from mphys import MPhysVariables

    warpers = list(problem.model.system_iter(recurse=True, typ=DAFoamWarper))
    if not warpers:
        raise RuntimeError("no DAFoamWarper found in the model")
    solver = warpers[0].DASolver
    geometry = problem.model.geometry
    dvgeo = geometry.nom_getDVGeo()
    dvcon = geometry.nom_getDVCon()
    point_set = MPhysVariables.Aerodynamics.Surface.Geometry.COORDINATES_OUTPUT
    if point_set not in dvgeo.points:
        raise RuntimeError(f"aero point set {point_set!r} not in DVGeo ({sorted(dvgeo.points)})")
    patch_v = np.array(problem.get_val("patchV"), dtype=float).ravel().copy()
    return namespace, problem, solver, dvgeo, dvcon, point_set, patch_v


def x0_values(dvgeo):
    return {k: np.array(v, dtype=float).ravel().copy() for k, v in dvgeo.getValues().items()}


def set_dvs(dvgeo, x0, name=None, index=None, delta=0.0):
    x = {k: v.copy() for k, v in x0.items()}
    if name is not None:
        x[name][index] += delta
    dvgeo.setDesignVars(x)


# ----------------------------------------------------------------------------- stage A

def con_values(dvcon):
    funcs = {}
    dvcon.evalFunctions(funcs, includeLinear=True)
    return {k: np.atleast_1d(np.asarray(v, dtype=float)).ravel().copy() for k, v in funcs.items() if k != "fail"}


def con_sens(dvcon):
    sens = {}
    dvcon.evalFunctionsSens(sens, includeLinear=True)
    out = {}
    for con, by_dv in sens.items():
        out[con] = {}
        for dv, mat in by_dv.items():
            if hasattr(mat, "toarray"):
                mat = mat.toarray()
            out[con][dv] = np.atleast_2d(np.asarray(mat, dtype=float)).copy()
    return out


def accumulating_geograd_sens(original):
    """pyGeo TriangulatedSurfaceConstraint.evalFunctionsSens with the second surface *added*.

    The shipped method assigns the surface-2 contribution over the surface-1 contribution when both
    surfaces have a DVGeo (areaConstraint.py, second ``tmpTotalKS[key] = ...``). Evaluate each surface
    alone with the shipped code and sum per design variable.
    """

    def patched(self, funcsSens, config):
        if self.DVGeo1 is None or self.DVGeo2 is None:
            return original(self, funcsSens, config)
        dvgeo1, dvgeo2 = self.DVGeo1, self.DVGeo2
        parts = []
        try:
            for keep_first in (True, False):
                self.DVGeo1, self.DVGeo2 = (dvgeo1, None) if keep_first else (None, dvgeo2)
                part = {}
                original(self, part, config)
                parts.append(part)
        finally:
            self.DVGeo1, self.DVGeo2 = dvgeo1, dvgeo2
        for fname in (self.name + "_KS", self.name + "_perim"):
            total = {}
            for part in parts:
                for key, value in part[fname].items():
                    total[key] = total[key] + value if key in total else np.array(value, copy=True)
            funcsSens[fname] = total

    return patched


def stage_geometry(dvgeo, dvcon, x0):
    from pygeo.constraints.areaConstraint import TriangulatedSurfaceConstraint

    set_dvs(dvgeo, x0)
    base = con_values(dvcon)
    sens_shipped = con_sens(dvcon)
    original = TriangulatedSurfaceConstraint.evalFunctionsSens
    TriangulatedSurfaceConstraint.evalFunctionsSens = accumulating_geograd_sens(original)
    try:
        set_dvs(dvgeo, x0)
        con_values(dvcon)
        sens_patched = con_sens(dvcon)
    finally:
        TriangulatedSurfaceConstraint.evalFunctionsSens = original

    fd = {}
    for name in sorted(x0):
        steps = GEOMETRY_STEPS.get(name)
        if steps is None:
            continue
        fd[name] = []
        for index in range(len(x0[name])):
            per_step = []
            for h in steps:
                set_dvs(dvgeo, x0, name, index, +h)
                plus = con_values(dvcon)
                set_dvs(dvgeo, x0, name, index, -h)
                minus = con_values(dvcon)
                per_step.append({con: (plus[con] - minus[con]) / (2.0 * h) for con in base})
            fd[name].append(per_step)
        log(f"stage A: FD done for {name} ({len(x0[name])} components)")
    set_dvs(dvgeo, x0)
    con_values(dvcon)

    rows = []
    for con in sorted(base):
        for name in sorted(fd):
            for index in range(len(x0[name])):
                for row in range(base[con].size):
                    def column(sens):
                        mat = sens.get(con, {}).get(name)
                        if mat is None:
                            return None
                        return float(mat[row, index]) if mat.shape[0] > row else None
                    shipped = column(sens_shipped)
                    patched = column(sens_patched)
                    fds = [float(step[con][row]) for step in fd[name][index]]
                    rows.append({"con": con, "row": row, "dv": name, "index": index,
                                 "shipped": shipped, "patched": patched, "fd": fds})
    return {"base": base, "steps": {k: GEOMETRY_STEPS[k] for k in fd}, "rows": rows}


# ----------------------------------------------------------------------------- stages B/C/D helpers

def make_warp(solver):
    def warp(xs):
        solver.setSurfaceCoordinates(np.ascontiguousarray(xs.reshape(-1, 3)), solver.designSurfacesGroup)
        solver.mesh.warpMesh()
        return np.array(solver.mesh.getSolverGrid(), dtype=float).copy()
    return warp


def surface(dvgeo, point_set):
    return np.array(dvgeo.update(point_set), dtype=float).reshape(-1, 3).copy()


def set_context(solver, xv, patch_v):
    solver.set_solver_input({"aero_vol_coords": np.ascontiguousarray(xv), "patchV": np.ascontiguousarray(patch_v)})


def function_value(solver, xv, fname):
    solver.setVolCoords(np.ascontiguousarray(xv))
    return float(solver.solver.calcFunction(fname))


def function_partial(solver, input_name, input_type, values, fname):
    product = np.zeros_like(values)
    solver.solverAD.calcJacTVecProduct(input_name, input_type, np.ascontiguousarray(values), fname, "function",
                                       np.array([1.0]), product)
    return product


def reverse_to_dv(solver, dvgeo, point_set, xv_seed, name, index):
    """(dXv/dx)^T seed through IDWarp reverse and DVGeo reverse, as DAFoamWarper/OM_DVGEOCOMP do."""
    solver.mesh.warpDeriv(np.ascontiguousarray(xv_seed))
    dxs = np.array(solver.mesh.getdXs(), dtype=float)
    dxs = solver.mapVector(dxs, solver.allWallsGroup, solver.designSurfacesGroup)
    sens = dvgeo.totalSensitivity(np.asarray(dxs, dtype=float).reshape(-1, 3), point_set, comm=COMM)
    return float(np.ravel(sens[name])[index]), np.asarray(dxs, dtype=float).reshape(-1, 3)


# ----------------------------------------------------------------------------- stages B and C

def stage_chain(solver, dvgeo, point_set, x0, patch_v):
    warp = make_warp(solver)
    rng = np.random.default_rng(20261111 + RANK)
    set_dvs(dvgeo, x0)
    xs0 = surface(dvgeo, point_set)
    xs_dafoam = np.array(solver.getSurfaceCoordinates(solver.designSurfacesGroup), dtype=float).reshape(-1, 3)
    xv_of = np.zeros(3 * solver.solver.getNLocalPoints())
    solver.solver.getOFMeshPoints(xv_of)
    xv0 = warp(xs0)
    set_context(solver, xv0, patch_v)
    provenance = {
        "surface_points_global": int(gsum(xs0.shape[0])),
        "volume_points_global": int(gsum(xv0.size // 3)),
        "dvgeo_vs_dafoam_surface_max_abs": COMM.allreduce(float(np.max(np.abs(xs0 - xs_dafoam), initial=0.0)), op=MPI.MAX),
        "warped_base_vs_openfoam_points_max_abs": COMM.allreduce(float(np.max(np.abs(xv0 - xv_of), initial=0.0)), op=MPI.MAX),
    }
    base_values = {f: function_value(solver, xv0, f) for f in MESH_FUNCTIONS}
    partials = {}
    for fname in MESH_FUNCTIONS:
        set_context(solver, xv0, patch_v)
        partials[fname] = function_partial(solver, "aero_vol_coords", "volCoord", xv0, fname)
    w_surface = rng.standard_normal(xs0.shape)
    w_volume = rng.standard_normal(xv0.shape)

    results = {}
    for name, index, chain_steps, lin_steps in DIRECTIONS:
        key = f"{name}[{index}]"
        log(f"stage B/C: {key}")
        seed = {k: np.zeros_like(v) for k, v in x0.items()}
        seed[name][index] = 1.0
        set_dvs(dvgeo, x0)
        surface(dvgeo, point_set)
        xs_lin = np.array(dvgeo.totalSensitivityProd(seed, point_set), dtype=float).reshape(-1, 3)
        rev_surface = dvgeo.totalSensitivity(w_surface, point_set, comm=COMM)
        warp(xs0)  # IDWarp state at the base surface before derivative calls
        xs_lin_walls = np.asarray(solver.mapVector(xs_lin, solver.designSurfacesGroup, solver.allWallsGroup),
                                  dtype=float).reshape(-1, 3)
        xv_lin = np.array(solver.mesh.warpDerivFwd(np.ascontiguousarray(xs_lin_walls)), dtype=float)
        warp(xs0)
        rev_volume_dv, rev_volume_dxs = reverse_to_dv(solver, dvgeo, point_set, w_volume, name, index)
        entry = {
            "dvgeo": {"rev_dot": float(np.ravel(rev_surface[name])[index]), "fwd_dot": gdot(w_surface, xs_lin),
                      "fwd_norm": gnorm(xs_lin)},
            "idwarp": {"fwd_norm": gnorm(xv_lin), "rev_dot_dxs": gdot(rev_volume_dxs, xs_lin),
                       "fwd_dot": gdot(w_volume, xv_lin), "rev_to_dv": rev_volume_dv},
            "chain_fd": [], "isolated_fd": [], "functions": {},
        }
        # Isolated IDWarp: perturb the surface along the linear DVGeo direction (no DVGeo nonlinearity).
        for t in lin_steps:
            plus = warp(xs0 + t * xs_lin)
            minus = warp(xs0 - t * xs_lin)
            dxv = (plus - minus) / (2.0 * t)
            entry["isolated_fd"].append({"t": t, "rel_err_vs_fwd": gnorm(dxv - xv_lin) / max(gnorm(xv_lin), ZERO),
                                         "w_dot": gdot(w_volume, dxv)})
        # Chained FD through DVGeo and IDWarp; keep the meshes for the function checks.
        chain_meshes = []
        for h in chain_steps:
            set_dvs(dvgeo, x0, name, index, +h)
            xs_p = surface(dvgeo, point_set)
            xv_p = warp(xs_p)
            set_dvs(dvgeo, x0, name, index, -h)
            xs_m = surface(dvgeo, point_set)
            xv_m = warp(xs_m)
            dxs = (xs_p - xs_m) / (2.0 * h)
            dxv = (xv_p - xv_m) / (2.0 * h)
            entry["chain_fd"].append({
                "h": h,
                "surface_rel_err_vs_fwd": gnorm(dxs - xs_lin) / max(gnorm(xs_lin), ZERO),
                "surface_w_dot": gdot(w_surface, dxs),
                "volume_rel_err_vs_fwd": gnorm(dxv - xv_lin) / max(gnorm(xv_lin), ZERO),
                "volume_w_dot": gdot(w_volume, dxv),
            })
            chain_meshes.append((h, xv_p, xv_m))
        set_dvs(dvgeo, x0)
        surface(dvgeo, point_set)
        for fname in MESH_FUNCTIONS:
            g = partials[fname]
            warp(xs0)
            rev_dv, _ = reverse_to_dv(solver, dvgeo, point_set, g, name, index)
            fentry = {"base": base_values[fname], "partial_dot_fwd": gdot(g, xv_lin), "reverse_chain": rev_dv,
                      "partial_fd": [], "chain_fd": []}
            for t in lin_steps:
                fp = function_value(solver, xv0 + t * xv_lin, fname)
                fm = function_value(solver, xv0 - t * xv_lin, fname)
                fentry["partial_fd"].append({"t": t, "fd": (fp - fm) / (2.0 * t), "f_plus": fp, "f_minus": fm})
            for h, xv_p, xv_m in chain_meshes:
                fp = function_value(solver, xv_p, fname)
                fm = function_value(solver, xv_m, fname)
                fentry["chain_fd"].append({"h": h, "fd": (fp - fm) / (2.0 * h), "f_plus": fp, "f_minus": fm})
            function_value(solver, xv0, fname)
            entry["functions"][fname] = fentry
        results[key] = entry
    warp(xs0)
    set_context(solver, xv0, patch_v)
    return {"provenance": provenance, "base_values": base_values, "directions": results}, xv0


# ----------------------------------------------------------------------------- stage D

def stage_context(solver, dvgeo, point_set, x0, patch_v, probe_delta_deg, xv0):
    states = np.array(solver.getStates(), dtype=float).copy()
    contexts = {"high_lift": patch_v.copy(), "stall_probe": patch_v.copy()}
    contexts["stall_probe"][1] -= probe_delta_deg
    warp = make_warp(solver)
    seed = {k: np.zeros_like(v) for k, v in x0.items()}
    seed["mainShape"][10] = 1.0
    set_dvs(dvgeo, x0)
    xs0 = surface(dvgeo, point_set)
    xs_lin = np.array(dvgeo.totalSensitivityProd(seed, point_set), dtype=float).reshape(-1, 3)
    warp(xs0)
    xs_lin_walls = np.asarray(solver.mapVector(xs_lin, solver.designSurfacesGroup, solver.allWallsGroup),
                              dtype=float).reshape(-1, 3)
    xv_lin = np.array(solver.mesh.warpDerivFwd(np.ascontiguousarray(xs_lin_walls)), dtype=float)
    out = {"probe_delta_deg": probe_delta_deg, "contexts": {}}
    grads = {}
    for label, pv in contexts.items():
        set_context(solver, xv0, pv)
        solver.setStates(np.ascontiguousarray(states))
        values = {f: float(solver.solver.calcFunction(f)) for f in ("CL", "CD")}
        g_w = function_partial(solver, "aero_states", "stateVar", states, "CL")
        set_context(solver, xv0, pv)
        g_x = function_partial(solver, "aero_vol_coords", "volCoord", xv0, "CL")
        grads[label] = (g_w, g_x)
        out["contexts"][label] = {"patchV": pv, "values": values, "dCL_dW_norm": gnorm(g_w),
                                  "dCL_dXv_norm": gnorm(g_x), "dCL_dXv_dot_main10": gdot(g_x, xv_lin)}
    (gw_h, gx_h), (gw_p, gx_p) = grads["high_lift"], grads["stall_probe"]
    delta = math.radians(probe_delta_deg)
    hl = out["contexts"]["high_lift"]["values"]
    out["comparison"] = {
        "dCL_dW_rel_diff": gnorm(gw_h - gw_p) / max(gnorm(gw_h), ZERO),
        "dCL_dXv_rel_diff": gnorm(gx_h - gx_p) / max(gnorm(gx_h), ZERO),
        "probe_context_CL_prediction": math.cos(delta) * hl["CL"] + math.sin(delta) * hl["CD"],
        "note": "CL under the probe angle should equal cos(d)CL + sin(d)CD of the high-lift context if only "
                "the force direction changes",
    }
    set_context(solver, xv0, patch_v)
    solver.setStates(np.ascontiguousarray(states))
    return out


# ----------------------------------------------------------------------------- stage W

IDWARP_VARIANTS = [
    ("production", {}),
    ("exact", {"evalMode": "exact"}),
    ("no_rotations", {"useRotations": False}),
    ("exact_no_rotations", {"evalMode": "exact", "useRotations": False}),
]
GATHER = [("mainShape", 10, 1.0e-3), ("flapRotation", 0, 0.1), ("flapTranslation", 1, 1.0e-4)]
FARFIELD_RADIUS_M = 7.0


def point_addressing(nlocal):
    """Global OpenFOAM point index of each local point (identity in serial)."""
    if COMM.size == 1:
        return np.arange(nlocal)
    import gzip
    import re
    base = os.path.join(f"processor{RANK}", "constant", "polyMesh", "pointProcAddressing")
    path = base + ".gz" if os.path.isfile(base + ".gz") else base
    opener = gzip.open if path.endswith(".gz") else open
    with opener(path, "rt") as stream:
        text = stream.read()
    text = re.sub(r"//[^\n]*", "", text[text.index("}", text.index("FoamFile")) + 1:])
    count = int(re.search(r"^\s*(\d+)\s*\(", text, re.M).group(1))
    values = np.array([int(v) for v in re.findall(r"-?\d+", text[text.index("(") + 1:text.rindex(")")])])
    if values.size != count or count != nlocal:
        raise RuntimeError(f"pointProcAddressing on rank {RANK}: {values.size}/{count} entries, {nlocal} points")
    return values


def gather_global(xv, addressing):
    """Assemble a global (N, 3) point array on rank 0; report the spread among shared points."""
    parts = COMM.gather((addressing, xv.reshape(-1, 3)), root=0)
    if RANK != 0:
        return None, None
    n = max(int(a.max()) for a, _ in parts) + 1
    out = np.full((n, 3), np.nan)
    spread = 0.0
    for addr, pts in parts:
        seen = ~np.isnan(out[addr, 0])
        if np.any(seen):
            spread = max(spread, float(np.max(np.abs(out[addr][seen] - pts[seen]))))
        out[addr] = pts
    return out, spread


def stage_idwarp(solver, dvgeo, point_set, x0, output, variants=None):
    warp = make_warp(solver)
    mesh = solver.mesh
    defaults = {k: mesh.getOption(k) for k in ("evalMode", "useRotations", "errTol")}
    set_dvs(dvgeo, x0)
    xs0 = surface(dvgeo, point_set)
    addressing = point_addressing(len(warp(xs0)) // 3)
    result = {"defaults": defaults, "variants": {}}
    saved = {}
    try:
        for label, options in IDWARP_VARIANTS:
            if variants is not None and label not in variants:
                continue
            for key, value in defaults.items():
                mesh.setOption(key, value)
            for key, value in options.items():
                mesh.setOption(key, value)
            xv0 = warp(xs0)
            xv0_global, spread0 = gather_global(xv0, addressing)
            variant = {"options": options, "base_shared_point_spread": spread0, "directions": {}}
            if RANK == 0:
                saved[f"{label}__base"] = xv0_global
            radius = np.hypot(xv0.reshape(-1, 3)[:, 0], xv0.reshape(-1, 3)[:, 1])
            far = np.repeat(radius > FARFIELD_RADIUS_M, 3)
            for name, index, _chain, lin_steps in DIRECTIONS:
                seed = {k: np.zeros_like(v) for k, v in x0.items()}
                seed[name][index] = 1.0
                set_dvs(dvgeo, x0)
                surface(dvgeo, point_set)
                xs_lin = np.array(dvgeo.totalSensitivityProd(seed, point_set), dtype=float).reshape(-1, 3)
                walls = np.asarray(solver.mapVector(xs_lin, solver.designSurfacesGroup, solver.allWallsGroup),
                                   dtype=float).reshape(-1, 3)
                warp(xs0)
                xv_lin = np.array(mesh.warpDerivFwd(np.ascontiguousarray(walls)), dtype=float)
                entry = {"surface_max_abs": COMM.allreduce(float(np.max(np.abs(xs_lin), initial=0.0)), op=MPI.MAX),
                         "fwd_farfield_max_abs": COMM.allreduce(float(np.max(np.abs(xv_lin[far]), initial=0.0)), op=MPI.MAX),
                         "isolated_fd": []}
                for t in lin_steps:
                    dxv = (warp(xs0 + t * xs_lin) - warp(xs0 - t * xs_lin)) / (2.0 * t)
                    entry["isolated_fd"].append({
                        "t": t, "rel_err_vs_fwd": gnorm(dxv - xv_lin) / max(gnorm(xv_lin), ZERO),
                        "fd_farfield_max_abs": COMM.allreduce(float(np.max(np.abs(dxv[far]), initial=0.0)), op=MPI.MAX),
                    })
                warp(xs0)
                solver.setVolCoords(np.ascontiguousarray(xv0))  # nonOrtho is independent of patchV/states
                g = function_partial(solver, "aero_vol_coords", "volCoord", xv0, "nonOrtho")
                rev, _ = reverse_to_dv(solver, dvgeo, point_set, g, name, index)
                small = lin_steps[1]
                dxv_small = (warp(xs0 + small * xs_lin) - warp(xs0 - small * xs_lin)) / (2.0 * small)
                entry["nonOrtho"] = {"reverse_chain": rev, "partial_dot_fd_warp": gdot(g, dxv_small)}
                variant["directions"][f"{name}[{index}]"] = entry
            for name, index, h in GATHER:
                set_dvs(dvgeo, x0, name, index, h)
                xv = warp(surface(dvgeo, point_set))
                xv_global, spread = gather_global(xv, addressing)
                variant["directions"][f"{name}[{index}]"]["gathered_step"] = h
                variant["directions"][f"{name}[{index}]"]["shared_point_spread"] = spread
                if RANK == 0:
                    saved[f"{label}__{name}{index}"] = xv_global
            set_dvs(dvgeo, x0)
            surface(dvgeo, point_set)
            result["variants"][label] = variant
            log(f"stage W: {label} done")
    finally:
        for key, value in defaults.items():
            mesh.setOption(key, value)
        set_dvs(dvgeo, x0)
        solver.setVolCoords(np.ascontiguousarray(warp(surface(dvgeo, point_set))))
    if RANK == 0:
        path = os.path.splitext(output)[0] + "_meshes.npz"
        np.savez_compressed(path, **saved)
        result["meshes"] = os.path.basename(path)
    return result


# ----------------------------------------------------------------------------- stage M (FFD membership)

def read_plot3d(path):
    tokens = open(path).read().split()
    count = int(tokens[0])
    dims = [tuple(int(v) for v in tokens[1 + 3 * b:4 + 3 * b]) for b in range(count)]
    position, blocks = 1 + 3 * count, []
    for ni, nj, nk in dims:
        n = ni * nj * nk
        values = np.array(tokens[position:position + 3 * n], dtype=float)
        position += 3 * n
        blocks.append(values.reshape(3, nk, nj, ni).transpose(3, 2, 1, 0))
    return blocks


def footprint_contains(block, points):
    """Point-in-polygon on the lattice footprint (exact for straight lattice edges)."""
    polygon = np.vstack([block[:, 0, 0, :2], block[::-1, 1, 0, :2]])
    x, y = points[:, 0], points[:, 1]
    inside = np.zeros(len(points), dtype=bool)
    for (x1, y1), (x2, y2) in zip(polygon, np.roll(polygon, -1, axis=0)):
        crosses = (y1 > y) != (y2 > y)
        with np.errstate(divide="ignore", invalid="ignore"):
            x_cross = x1 + (y - y1) * (x2 - x1) / (y2 - y1)
        inside ^= crosses & (x < x_cross)
    return inside


def profile_distance(points, poly):
    a, b = poly[:-1], poly[1:]
    ab = b - a
    out = np.empty(len(points))
    for k, pt in enumerate(points):
        t = np.clip(((pt - a) * ab).sum(1) / (ab * ab).sum(1), 0.0, 1.0)
        out[k] = np.min(np.linalg.norm(a + t[:, None] * ab - pt, axis=1))
    return out


def stage_membership(dvgeo, distributed_point_set):
    blocks = read_plot3d("FFD/twoElementFFD.xyz")
    profiles = [np.loadtxt(f"cad/{name}.dat", skiprows=1) for name in ("main", "flap")]
    result = {"point_sets": {}}
    total_mismatch = total_both = 0
    for name in sorted(dvgeo.points):
        pts = np.asarray(dvgeo.points[name], dtype=float).reshape(-1, 3)
        vol = np.asarray(dvgeo.FFD.embeddedVolumes[name].volID).ravel()
        if pts.shape[0] == 0:
            counts = (0, 0, 0)
        else:
            nearest = np.argmin(np.column_stack([profile_distance(pts[:, :2], p) for p in profiles]), axis=1)
            both = footprint_contains(blocks[0], pts) & footprint_contains(blocks[1], pts)
            counts = (pts.shape[0], int(np.sum(vol != nearest)), int(np.sum(both)))
        if name == distributed_point_set:
            n, mismatch, both_count = (int(gsum(c)) for c in counts)
        else:  # replicated on every rank
            n, mismatch, both_count = COMM.bcast(counts, root=0)
        total_mismatch += mismatch
        total_both += both_count
        result["point_sets"][name] = {"points": n, "volume_differs_from_nearest_element": mismatch,
                                      "inside_both_boxes": both_count}
    result["total_volume_mismatch"] = total_mismatch
    result["total_inside_both_boxes"] = total_both
    return result


# ----------------------------------------------------------------------------- stage R (rotation audit)

def audit_designs(x0, namespace):
    main_b = float(namespace.get("MAIN_SHAPE_BOUND", 0.003))
    flap_b = float(namespace.get("FLAP_SHAPE_BOUND", 0.002))
    rot_b = float(namespace.get("LOCAL_FLAP_ROTATION_TRUST_DEG", 1.5))
    tr_b = float(namespace.get("LOCAL_FLAP_TRANSLATION_TRUST_M", 0.001))
    if not math.isfinite(rot_b):
        rot_b = 1.5
    if not math.isfinite(tr_b):
        tr_b = 0.001

    def shape_modes(name, bound):
        n = len(x0[name])
        alternating = np.array([(-1.0) ** i for i in range(n)])
        # Shape order (runScript.shape_functions): interior (i, lower) and (i, upper) pairs, then LE/TE modes.
        thick = np.array([-1.0 if i % 2 == 0 else 1.0 for i in range(n - 2)] + [1.0, 1.0])
        return {"up": bound * np.ones(n), "down": -bound * np.ones(n), "wavy": bound * alternating,
                "wavy_inverse": -bound * alternating, "thick": bound * thick, "thin": -bound * thick}

    designs = []
    for scale, tag in ((1.0, "trust"), (3.0, "stress")):
        for name, bound in (("mainShape", main_b), ("flapShape", flap_b)):
            for mode, vec in shape_modes(name, bound * scale).items():
                designs.append((tag, f"{name}_{mode}_x{scale:g}", {name: vec}))
    for r in (-rot_b, 0.0, rot_b):
        for tx in (-tr_b, 0.0, tr_b):
            for ty in (-tr_b, 0.0, tr_b):
                if r == tx == ty == 0.0:
                    continue
                designs.append(("trust", f"flap_r{r:+g}_t{tx * 1e3:+g}_{ty * 1e3:+g}mm",
                                {"flapRotation": np.array([r]), "flapTranslation": np.array([tx, ty])}))
    thin = shape_modes("mainShape", main_b)["thin"]
    for r in (-rot_b, rot_b):
        for tx, ty in ((-tr_b, tr_b), (tr_b, tr_b), (-tr_b, -tr_b)):
            designs.append(("trust", f"combined_main_thin_r{r:+g}_t{tx * 1e3:+g}_{ty * 1e3:+g}mm",
                            {"mainShape": thin, "flapRotation": np.array([r]), "flapTranslation": np.array([tx, ty])}))
    for r in (-10.0, -5.0, 5.0, 10.0):
        designs.append(("stress", f"flap_r{r:+g}", {"flapRotation": np.array([r])}))
    for ty in (-3.0e-3, 3.0e-3):
        designs.append(("stress", f"flap_ty{ty * 1e3:+g}mm", {"flapTranslation": np.array([0.0, ty])}))
    return designs


def stage_rotation_audit(solver, dvgeo, point_set, x0, namespace):
    warp = make_warp(solver)
    mesh = solver.mesh
    default = mesh.getOption("useRotations")
    limits = {"nonOrtho": float(namespace.get("MESH_NONORTHO_MAX", 74.0)),
              "skewness": float(namespace.get("MESH_SKEWNESS_MAX", 7.5))}
    criteria = ("pre-registered: rotations-off is acceptable if every trust-window design gives DAFoam checkMesh "
                "meshOK=1, nonOrtho KS <= MESH_NONORTHO_MAX and skewness KS <= MESH_SKEWNESS_MAX; stress designs "
                "and the comparison with rotations on are reported for information")
    set_dvs(dvgeo, x0)
    xs0 = surface(dvgeo, point_set)
    rows = []
    try:
        for tag, label, changes in audit_designs(x0, namespace):
            x = {k: v.copy() for k, v in x0.items()}
            for k, v in changes.items():
                x[k] = x[k] + v
            dvgeo.setDesignVars(x)
            xs = surface(dvgeo, point_set)
            surf_max = COMM.allreduce(float(np.max(np.abs(xs - xs0), initial=0.0)), op=MPI.MAX)
            row = {"set": tag, "design": label, "surface_max_disp_m": surf_max}
            for variant, rotations in (("rotations_on", True), ("rotations_off", False)):
                mesh.setOption("useRotations", rotations)
                xv0 = warp(xs0)
                xv = warp(xs)
                solver.setVolCoords(np.ascontiguousarray(xv))
                ok = int(solver.solver.checkMesh())
                values = {f: float(solver.solver.calcFunction(f)) for f in MESH_FUNCTIONS}
                disp = np.abs(xv - xv0).reshape(-1, 3)
                row[variant] = {"meshOK": ok, **values,
                                "max_disp_m": COMM.allreduce(float(np.max(disp, initial=0.0)), op=MPI.MAX)}
                row[variant]["passes"] = bool(ok == 1 and values["nonOrtho"] <= limits["nonOrtho"]
                                              and values["skewness"] <= limits["skewness"])
            rows.append(row)
            log(f"stage R: {label}: off ok={row['rotations_off']['meshOK']} nonOrtho "
                f"{row['rotations_off']['nonOrtho']:.3f}/{row['rotations_on']['nonOrtho']:.3f}")
    finally:
        mesh.setOption("useRotations", default)
        set_dvs(dvgeo, x0)
        solver.setVolCoords(np.ascontiguousarray(warp(surface(dvgeo, point_set))))
    trust = [r for r in rows if r["set"] == "trust"]
    verdict = all(r["rotations_off"]["passes"] for r in trust)
    return {"criteria": criteria, "limits": limits, "rows": rows,
            "trust_designs": len(trust), "trust_failures_rotations_off": [r["design"] for r in trust if not r["rotations_off"]["passes"]],
            "trust_failures_rotations_on": [r["design"] for r in trust if not r["rotations_on"]["passes"]],
            "max_nonortho_increase_off_minus_on": max(r["rotations_off"]["nonOrtho"] - r["rotations_on"]["nonOrtho"] for r in trust),
            "verdict_rotations_off_acceptable": verdict}


# ----------------------------------------------------------------------------- stage X (context fix)

def stage_context_fix(problem, solver, dvgeo, point_set, x0, patch_v, probe_delta_deg):
    from dafoam.mphys.mphys_dafoam import DAFoamFunctions, DAFoamSolver

    def component(cls):
        for system in problem.model.system_iter(recurse=True, typ=cls):
            if system.pathname.startswith("high_lift."):
                return system
        raise RuntimeError(f"no high_lift {cls.__name__}")

    functions, implicit = component(DAFoamFunctions), component(DAFoamSolver)
    wrapped_f, wrapped_a = DAFoamFunctions.compute_jacvec_product, DAFoamSolver.apply_linear
    original_f = getattr(wrapped_f, "__wrapped__", None)
    original_a = getattr(wrapped_a, "__wrapped__", None)
    if original_f is None or original_a is None:
        raise RuntimeError("runScript did not install the scenario-context wrappers")
    warp = make_warp(solver)
    set_dvs(dvgeo, x0)
    xv0 = warp(surface(dvgeo, point_set))
    states = np.array(solver.getStates(), dtype=float).copy()
    high = patch_v.copy()
    probe = patch_v.copy()
    probe[1] -= probe_delta_deg
    rng = np.random.default_rng(7 + RANK)
    psi = rng.standard_normal(states.shape)

    def context(pv):
        set_context(solver, xv0, pv)
        solver.setStates(np.ascontiguousarray(states))

    def run_functions(method):
        inputs = {"aero_states": states, "aero_vol_coords": xv0, "patchV": high}
        d_inputs = {k: np.zeros_like(v) for k, v in inputs.items()}
        method(functions, inputs, d_inputs, {"CL": np.array([1.0])}, "rev")
        return d_inputs

    def run_apply(method):
        inputs = {"aero_vol_coords": xv0, "patchV": high}
        d_inputs = {k: np.zeros_like(v) for k, v in inputs.items()}
        method(implicit, inputs, {"aero_states": states}, d_inputs, {}, {"aero_states": psi}, "rev")
        return d_inputs

    out = {}
    for label, runner, original, wrapped in (("functions_dCL", run_functions, original_f, wrapped_f),
                                             ("residual_dRdX_psi", run_apply, original_a, wrapped_a)):
        context(high)
        reference = runner(original)
        context(probe)
        leaked = runner(original)
        context(probe)
        fixed = runner(wrapped)
        entry = {}
        for key in reference:
            ref_norm = max(gnorm(reference[key]), ZERO)
            entry[key] = {"leaked_rel_diff": gnorm(leaked[key] - reference[key]) / ref_norm,
                          "fixed_rel_diff": gnorm(fixed[key] - reference[key]) / ref_norm,
                          "reference_norm": ref_norm}
        out[label] = entry
    context(high)
    out["verdict_fixed"] = all(v["fixed_rel_diff"] <= 1.0e-12 for e in out.values() if isinstance(e, dict)
                               for v in e.values())
    return out


# ----------------------------------------------------------------------------- main

def versions():
    out = {"python": platform.python_version()}
    for module in ("numpy", "openmdao", "mphys", "pygeo", "idwarp", "dafoam"):
        try:
            out[module] = getattr(__import__(module), "__version__", "unknown")
        except Exception as exc:  # evidence only
            out[module] = f"unavailable: {type(exc).__name__}"
    return out


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True)
    parser.add_argument("--stages", default="A,B,C,D")
    parser.add_argument("--w-variants", default=",".join(v for v, _ in IDWARP_VARIANTS),
                        help="stage W IDWarp variants to run")
    args = parser.parse_args()
    stages = set(args.stages.split(","))
    report = {"schema_version": SCHEMA_VERSION, "kind": "derivative_chain_check", "ranks": COMM.size,
              "cwd": os.getcwd(), "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
              "versions": versions(), "stages": {}, "errors": {}, "timing_s": {}}
    t0 = time.time()
    namespace, problem, solver, dvgeo, dvcon, point_set, patch_v = build_model()
    report["timing_s"]["setup"] = time.time() - t0
    x0 = x0_values(dvgeo)
    from pygeo.constraints.areaConstraint import TriangulatedSurfaceConstraint
    from dafoam.mphys.mphys_dafoam import DAFoamFunctions
    report["installed_repairs"] = {
        "geograd_accumulating": bool(getattr(TriangulatedSurfaceConstraint.evalFunctionsSens,
                                             "_accumulates_both_surfaces", False)),
        "scenario_context": bool(getattr(DAFoamFunctions.compute_jacvec_product, "_restores_scenario_inputs", False)),
        "idwarp_use_rotations": bool(solver.mesh.getOption("useRotations")),
        "skewness_constraint": bool(namespace.get("ENABLE_SKEWNESS_CONSTRAINT", True)),
    }
    report["model"] = {"point_set": point_set, "patchV": patch_v, "x0": x0,
                       "geograd_rho": namespace.get("GEOGRAD_RHO"),
                       "stall_probe_delta_deg": namespace.get("STALL_PROBE_DELTA_DEG"),
                       "mesh_functions": {f: solver.getOption("function")[f] for f in MESH_FUNCTIONS}}
    log(f"model ready in {report['timing_s']['setup']:.1f} s on {COMM.size} rank(s)")
    xv0 = None
    for stage, runner in (("A", lambda: stage_geometry(dvgeo, dvcon, x0)),
                          ("BC", lambda: stage_chain(solver, dvgeo, point_set, x0, patch_v)),
                          ("D", lambda: stage_context(solver, dvgeo, point_set, x0, patch_v,
                                                      float(namespace.get("STALL_PROBE_DELTA_DEG", 1.0)), xv0)),
                          ("W", lambda: stage_idwarp(solver, dvgeo, point_set, x0, args.output,
                                                     args.w_variants.split(","))),
                          ("M", lambda: stage_membership(dvgeo, point_set)),
                          ("R", lambda: stage_rotation_audit(solver, dvgeo, point_set, x0, namespace)),
                          ("X", lambda: stage_context_fix(problem, solver, dvgeo, point_set, x0, patch_v,
                                                          float(namespace.get("STALL_PROBE_DELTA_DEG", 1.0))))):
        if not (set(stage) & stages) or (stage == "D" and xv0 is None):
            continue
        start = time.time()
        try:
            result = runner()
            if stage == "BC":
                result, xv0 = result
            report["stages"][stage] = result
        except Exception:  # record and continue; every rank runs the same code path
            report["errors"][stage] = traceback.format_exc()[-4000:]
            log(f"stage {stage} failed:\n{report['errors'][stage]}")
        report["timing_s"][stage] = time.time() - start
        log(f"stage {stage} finished in {report['timing_s'][stage]:.1f} s")
    report["finished"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    if RANK == 0:
        os.makedirs(os.path.dirname(os.path.abspath(args.output)), exist_ok=True)
        with open(args.output + ".tmp", "w") as stream:
            json.dump(plain(report), stream, sort_keys=True)
        os.replace(args.output + ".tmp", args.output)
        log(f"wrote {args.output}")
    COMM.Barrier()
    return 1 if report["errors"] else 0


if __name__ == "__main__":
    sys.exit(main())
