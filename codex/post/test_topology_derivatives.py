#!/usr/bin/env python3
"""T07 fixed-connectivity derivative tools.

Covers the frozen design and the generated T06 manifest (<= 48 design evaluations, recorded 8000 diagnostic
cap, budgets, stop conditions), the offline/runtime pyGeo mapping checks, DAFoam log parsing, the policy
classification (meaningful / near-zero / Taylor), and complete fake-solver studies: seed/order invariance,
strided Cython buffers, sign and scaling errors, noise-limited derivatives, gates, restart and collection
through the real T06 study driver. Every solver, Docker, SSH and host call is a double; no CFD runs.
"""
import ast
import copy
import hashlib
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "post"))
from post.topology import derivatives as D  # noqa: E402
from migration.topology import study as S  # noqa: E402

DESIGN = D.load_design()
SOLVER_ENV = dict(DESIGN["solver"]["env"])

# ---------------------------------------------------------------- fake solver
# One source for the in-process runner and the subprocess used through the real driver. It mimics
# runScript.py -task derivative_point/derivative_totals: DAFoam-format log + raw JSON. The model is analytic
# (quadratic + small deterministic path noise that depends on the start state); its pyGeo record is built
# with an independent copy of runScript.shape_functions and complex-number rigid flap motion.
FAKE_SOLVER = r'''
import hashlib, json, math, os, re, sys
from pathlib import Path

GROUPS = [("patchV", [1]), ("flapRotation", [0]), ("flapTranslation", [0, 1]),
          ("mainShape", list(range(14))), ("flapShape", list(range(10)))]
SIZES = {"patchV": 2, "flapRotation": 1, "flapTranslation": 2, "mainShape": 14, "flapShape": 10}
SCALES = [0.25, 0.5, 0.002, 0.001] + [0.003] * 14 + [0.002] * 10
OCT5 = [0.01289891, 0.03219143, 0.65448782, -6.59437183,
        -0.71534038, 0.91041293, 0.17017919, 0.97267058, 0.21909323, 1.12040409, 0.20025232,
        0.67151477, 0.2372021, 0.21007512, 1.16638868, 1.14351065, -1.82030548, -0.08552451,
        0.28137139, 0.35767434, 0.42277238, 1.27501928, 0.69737817, 1.50812795, -0.04269504,
        0.56671107, 1.96074581, 0.8387101]
GEOM = {"geometry.mainThickness": 50, "geometry.flapThickness": 36, "geometry.mainVolume": 1,
        "geometry.flapVolume": 1, "geometry.mainCumulativeFairness": 2, "geometry.flapCumulativeFairness": 2,
        "main_fairness.lower_second_difference": 6, "main_fairness.upper_second_difference": 6,
        "flap_fairness.lower_second_difference": 4, "flap_fairness.upper_second_difference": 4}


def rnd(*key):
    digest = hashlib.sha256(repr(key).encode()).digest()
    return int.from_bytes(digest[:8], "big") / 2.0 ** 63 - 1.0


def active(values):
    out = []
    for group, idx in GROUPS:
        out += [values[group][i] for i in idx]
    return out


def linear_coeffs(name, size):
    if name == "high_lift.aero_post.CL":
        return [OCT5]
    if name == "stall_probe.aero_post.CL":
        return [[0.6 * g + 0.05 * rnd("p", i) for i, g in enumerate(OCT5)]]
    if name.endswith("mainSeparation"):
        return [[(1e-4 if i == 14 else 0.02 * rnd("ms", i)) for i in range(28)]]
    if name.endswith("flapSeparation"):
        return [[0.03 * rnd("fs", i) for i in range(28)]]
    if name.endswith("slotGeoGrad_KS"):
        return [[0.0 if i < 2 else 0.4 * rnd("ks", i) for i in range(28)]]
    if name.endswith("slotGeoGrad_perim"):
        return [[0.0] * 28]
    if name.endswith(("skewness", "nonOrtho")):
        return [[0.0 if i < 1 else 0.5 * rnd(name, i) for i in range(28)]]
    rows = []
    for r in range(size):
        rows.append([0.0 if i < 2 else 2.0 * rnd(name, r, i) for i in range(28)])
    return rows


QUAD = {"high_lift.aero_post.CL": 4e-3, "stall_probe.aero_post.CL": 3e-3, "high_lift.aero_post.mainSeparation": 2e-5,
        "high_lift.aero_post.flapSeparation": 4e-5, "geometry.slotGeoGrad_KS": 2e-3, "geometry.mainCumulativeFairness": 1e-3,
        "geometry.flapCumulativeFairness": 1e-3, "high_lift.aero_post.skewness": 1e-3, "high_lift.aero_post.nonOrtho": 1e-2}
BASE = {"high_lift.aero_post.CL": 3.3946932, "stall_probe.aero_post.CL": 3.3656581, "high_lift.aero_post.mainSeparation": 0.0058,
        "high_lift.aero_post.flapSeparation": 0.0142, "geometry.slotGeoGrad_KS": 0.0281, "geometry.slotGeoGrad_perim": 0.0,
        "high_lift.aero_post.skewness": 1.0086, "high_lift.aero_post.nonOrtho": 39.98}
NOISE = {"high_lift.aero_post.CL": 1.0e-5, "stall_probe.aero_post.CL": 1.0e-5, "high_lift.aero_post.mainSeparation": 3e-7,
         "high_lift.aero_post.flapSeparation": 3e-7}


def evaluate(name, size, x, start, mode):
    a = active(x)
    a0 = [0.0] * 28
    rows = linear_coeffs(name, size)
    quad = QUAD.get(name, 0.0)
    out = []
    for r, row in enumerate(rows):
        value = BASE.get(name, 1.0 if "fairness." not in name else 0.0) + sum(c * v for c, v in zip(row, a))
        value += quad * sum((v / s) ** 2 for v, s in zip(a, SCALES))
        if name in NOISE:
            value += NOISE[name] * rnd("start", start) + 0.5 * NOISE[name] * rnd("path", start, tuple(round(v, 15) for v in a))
        out.append(value)
    return out


def gradient(name, size, mode):
    rows = linear_coeffs(name, size)
    if name == "stall_margin.value":
        raise ValueError
    return [list(r) for r in rows]


def responses(design, x, start, mode):
    names = {r["name"]: r.get("size", 1) for r in design["responses"]}
    cl = evaluate("high_lift.aero_post.CL", 1, x, start, mode)
    clp = evaluate("stall_probe.aero_post.CL", 1, x, ("probe", start), mode)
    out = {}
    for name, size in names.items():
        if name == "stall_margin.value":
            out[name] = [cl[0] - clp[0]]
        elif name == "high_lift.aero_post.CL":
            out[name] = cl
        else:
            out[name] = evaluate(name, size, x, start, mode)
    return out, clp


def split(vector):
    out, k = {}, 0
    for group, idx in GROUPS:
        full = [0.0] * SIZES[group]
        for i in idx:
            full[i] = vector[k]
            k += 1
        out[group] = full
    return out


def totals(design, mode):
    names = {r["name"]: r.get("size", 1) for r in design["responses"]}
    result = {}
    for name, size in names.items():
        if name == "stall_margin.value":
            g = linear_coeffs("high_lift.aero_post.CL", 1)[0]
            gp = linear_coeffs("stall_probe.aero_post.CL", 1)[0]
            rows = [[a - b for a, b in zip(g, gp)]]
        else:
            rows = gradient(name, size, mode)
        if name == "high_lift.aero_post.CL" and mode.get("cl_sign_error"):
            rows = [[-v for v in row] for row in rows]
        groups = {}
        for row in rows:
            parts = split(row)
            for group, idx in GROUPS:
                values = [parts[group][i] for i in idx]
                if mode.get("scaled_totals"):
                    sx = {"patchV": 0.2, "flapRotation": 0.2, "flapTranslation": 100.0, "mainShape": 20.0,
                          "flapShape": 30.0}[group]
                    sr = -1.0 if name == "high_lift.aero_post.CL" else 1.0
                    values = [v * sr / sx for v in values]
                groups.setdefault(group, []).append(values)
        result[name] = groups
    return result


def ffd_record(ffd_text, geometry, increments, mode):
    tokens = ffd_text.split()
    nb = int(tokens[0])
    dims = [tuple(int(tokens[1 + 3 * b + d]) for d in range(3)) for b in range(nb)]
    vals = [float(t) for t in tokens[1 + 3 * nb:]]
    orig, local, offset, g0 = {}, [], 0, 0
    for (ni, nj, nk) in dims:
        n = ni * nj * nk
        idx = [[[0] * nk for _ in range(nj)] for _ in range(ni)]
        for k in range(nk):
            for j in range(nj):
                for i in range(ni):
                    p = i + ni * (j + nj * k)
                    gidx = g0 + p
                    idx[i][j][k] = gidx
                    orig[gidx] = [vals[offset + p], vals[offset + n + p], vals[offset + 2 * n + p]]
        local.append(idx)
        offset += 3 * n
        g0 += n
    shapes = {}
    for group, vol in (("mainShape", 0), ("flapShape", 1)):
        pts, fns = local[vol], []
        for i in range(1, len(pts) - 1):
            for j in range(2):
                fns.append({pts[i][j][0]: [0.0, 1.0, 0.0], pts[i][j][1]: [0.0, 1.0, 0.0]})
        for i in (0, len(pts) - 1):
            fns.append({pts[i][0][0]: [0.0, 1.0, 0.0], pts[i][0][1]: [0.0, 1.0, 0.0],
                        pts[i][1][0]: [0.0, -1.0, 0.0], pts[i][1][1]: [0.0, -1.0, 0.0]})
        if mode.get("swap_shapes") and group == "mainShape":
            fns[10], fns[11] = fns[11], fns[10]
        shapes[group] = fns
    theta = math.radians(geometry["flap"]["angle_deg"])
    ox, oy = geometry["flap"]["origin_m"]
    axis = complex(ox + 0.015 * math.cos(theta), oy + 0.015 * math.sin(theta))
    rot = (increments.get("flapRotation") or [0.0])[0]
    if mode.get("rotation_sign_error"):
        rot = -rot
    tx, ty = increments.get("flapTranslation") or [0.0, 0.0]
    moved = {}
    turn = complex(math.cos(math.radians(-rot)), math.sin(math.radians(-rot)))
    if rot or tx or ty:
        for i in range(len(local[1])):
            for j in range(2):
                for k in range(2):
                    g = local[1][i][j][k]
                    z = complex(orig[g][0], orig[g][1])
                    new = axis + (z - axis) * turn + complex(tx, ty)
                    moved[g] = [new.real - z.real, new.imag - z.imag, 0.0]
    for group in ("mainShape", "flapShape"):
        for index, value in enumerate(increments.get(group) or []):
            if value:
                for g, d in shapes[group][index].items():
                    row = moved.setdefault(g, [0.0, 0.0, 0.0])
                    for a in range(3):
                        row[a] += value * d[a]
    return {"local_index": local, "shapes": {grp: [[[g, d] for g, d in fn.items()] for fn in fns]
                                             for grp, fns in shapes.items()},
            "moved": [[g, *v] for g, v in sorted(moved.items()) if max(abs(c) for c in v) > 1e-14],
            "orig": {str(g): v for g, v in orig.items()}}, [axis.real, axis.imag]


def mesh_block(lines, box="(-8 -6 0) (12 6 0.1)", ok=True):
    lines += ["Checking mesh quality for time = 0", f"    Overall domain bounding box {box}",
              "    Boundary openness (1e-18 1e-18 1e-16) OK.", "    Max aspect ratio = 315.8 OK.",
              "    Min volume = 8.58e-08. Max volume = 0.0063.  Total volume = 23.99.  Cell volumes OK.",
              "    Mesh non-orthogonality Max: 39.51 average: 5.06", "    Max skewness = 1.005 OK.", ""]
    lines.append("Mesh OK." if ok else "Failed 1 mesh checks.")


def solve_block(lines, number, iterations, converged, functions):
    lines += [f"Running Primal Solver {number:03d}", "Starting time loop", "", "Time = 1",
              "p initRes: 0.01 finalRes: 0.001 nIters: 2", "nuTilda initRes: 3e-06 finalRes: 6e-08 nIters: 2", ""]
    last = iterations if converged else iterations
    lines += [f"Time = {last - 20}", "p initRes: 9e-08 finalRes: 1e-09 nIters: 2",
              "Time step continuity errors : sum local = 4e-09", "nuTilda initRes: 1.1e-07 finalRes: 4e-09 nIters: 2", ""]
    lines.append(f"Time = {last}")
    if converged:
        lines.append("Minimal residual 9.95e-08 satisfied the prescribed tolerance 1e-07")
    lines.append("")
    for key, value in functions.items():
        lines.append(f"{key}: {value:.12g} final: {value:.12g}")
    lines += ["End", "", "Printing Primal Residual Statistics."]


def run(workdir, stage, env, log_path):
    workdir = Path(workdir)
    mode = json.loads(env.get("FAKE_MODE", "{}"))
    design = json.loads((workdir / "studies/adaptive_topology/derivatives_design.json").read_text())
    point = json.loads((workdir / env["DERIVATIVE_POINT_FILE"]).read_text())
    case = point["case"]
    geometry = json.loads((workdir / "cad/geometry.json").read_text())
    ffd_text = (workdir / "FFD/twoElementFFD.xyz").read_text()
    end_time = int(re.search(r"endTime\s+(\d+)", (workdir / "system/controlDict").read_text()).group(1))
    aoa0 = float(env["BASELINE_AOA"])
    base = {"patchV": [50.0, aoa0], "flapRotation": [0.0], "flapTranslation": [0.0, 0.0],
            "mainShape": [0.0] * 14, "flapShape": [0.0] * 10}
    seed = hashlib.sha256(b"".join(p.read_bytes() for p in sorted((workdir / "0").iterdir()))).hexdigest()
    start = ("seed", seed)
    lines, legs = [], []
    axis = None
    for number, leg in enumerate(point["legs"]):
        inc = leg.get("increments", {})
        x = {g: [b + d for b, d in zip(base[g], inc.get(g) or [0.0] * len(base[g]))] for g in base}
        x_dv = {g: (list(v) if g != "patchV" else [v[0] - 0.0, v[1]]) for g, v in x.items()}
        rel = {g: [a - b for a, b in zip(x[g], base[g])] for g in base}
        resp, clp = responses(design, rel, start, mode)
        applied = {g: list(v) for g, v in x.items()}
        if mode.get("apply_bug") == case:
            applied["mainShape"][10] += 1e-6
        ffd, axis = ffd_record(ffd_text, geometry, inc, mode)
        conv = case not in mode.get("unconverged", [])
        box = "(-8 -6 0) (12 6 0.2)" if mode.get("bbox_bug") == case else "(-8 -6 0) (12 6 0.1)"
        mesh_ok = mode.get("mesh_fail") != case
        for scen, number2 in ((0, 2 * number + 1), (1, 2 * number + 2)):
            mesh_block(lines, box, mesh_ok)
            fns = ({"CL": resp["high_lift.aero_post.CL"][0], "CD": 0.2997} if scen == 0 else {"CL": clp[0]})
            solve_block(lines, number2, (1300 if scen == 0 else 2800) if conv else end_time, conv, fns)
        legs.append({"label": leg["label"], "analysis_error": None,
                     "design_variables": {"patchV": [applied["patchV"][1]], **{g: applied[g] for g in base if g != "patchV"}},
                     "responses": resp, "values": applied, "ffd": ffd,
                     "surface": {"points": 1032, "max_displacement_m": 1e-4, "max_abs_dz_m": 0.0, "moved_points": 40}})
        start = ("after", case, number)
    raw = {"schema_version": 1, "task": stage, "point": point, "base_design_variables": base,
           "policy": {"name": "residual", "cl_enabled": False, "end_time": end_time},
           "constants": {"checkMeshThreshold": {"maxAspectRatio": 5000.0, "maxNonOrth": 75.0, "maxSkewness": 8.0},
                         "flap_axis_point_m": axis},
           "legs": legs, "metadata": {"constraints": {}, "objectives": {}, "design_vars": {}}}
    if stage == "derivative-totals":
        raw["totals"] = totals(design, mode)
        raw["totals_driver_scaling"] = False
        reason = -3 if mode.get("adjoint_fail") else 2
        for _ in range(6):
            lines += [f"**Completed**! Total iterations: 190. PetscConvergedReason: {reason}. 80 s",
                      "Residual tolerance satisfied, solution finished!"]
    Path(log_path).parent.mkdir(parents=True, exist_ok=True)
    Path(log_path).write_text("\n".join(lines) + "\n")
    if mode.get("crash") == case:
        return 1
    out = workdir / env["DERIVATIVE_OUTPUT"]
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(raw))
    return 0


if __name__ == "__main__":
    import os as _os
    sys.exit(run(Path.cwd(), sys.argv[1], dict(_os.environ), Path.cwd() / "logs/derivative_solver.log"))
'''
FAKE = {}
exec(compile(FAKE_SOLVER, "fake_derivative_solver", "exec"), FAKE)


def fake_runner(mode=None):
    def runner(workdir, stage, env, log_path):
        env = dict(env)
        env["FAKE_MODE"] = json.dumps(mode or {})
        return FAKE["run"](workdir, stage, env, log_path)
    return runner


def write(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def make_seed(directory):
    """A small fake primary state (polyMesh + 0) and its checkpoint record."""
    seed = Path(directory)
    for name, text in (("points", "points-body"), ("faces", "faces-body"), ("owner", "owner-body"),
                       ("neighbour", "neighbour-body"), ("boundary", "boundary-body")):
        write(seed / "polyMesh" / name, f"FoamFile {{ format ascii; }}\n{text}\n")
    fields = {}
    for name in ("U", "p", "T", "nuTilda", "nut", "alphat"):
        path = write(seed / "0" / name, f"{name} seed field\n")
        fields[name] = {"path": f"case_state/0/{name}", "bytes": path.stat().st_size,
                        "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
    record = {"mesh_digest": D.identity.directory_digest(seed / "polyMesh"), "primary_fields": fields,
              "validated_cl": 3.3946931, "aoa_deg": DESIGN["reference"]["aoa_deg"], "mesh_backend": "snappy"}
    return record


def design_variant(record, record_sha="0" * 64):
    design = copy.deepcopy(DESIGN)
    design["reference"]["mesh_digest"] = record["mesh_digest"]
    design["reference"]["record_sha256"] = record_sha
    return design


def populate_repo(repo, design):
    """The files a derivative case needs in its workdir (a minimal snapshot)."""
    repo = Path(repo)
    write(repo / D.DESIGN_PATH, D.dumps(design))
    for spec in design["reference"]["case_files"].values():
        target = repo / spec["source"]
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / spec["source"], target)
    for rel in ("system/controlDict", "handoff/environment.json", "post/topology/__init__.py", "post/topology/identity.py",
                "post/topology/derivatives.py",
                "post/seed_primary_state.py", "post/flow_model.py", "post/validation_recovery.py",
                "post/extract_primal_history.py",
                "post/primal_stopping.py", "studies/adaptive_topology/policy_frozen.json", "migration/hosts.json"):
        target = repo / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / rel, target)
    return repo


def seed_workdir(workdir, seed_dir, record, cid):
    """What seed_primary_state.py does in the first prepare step (verified copy + report)."""
    summary = __import__("seed_primary_state").seed_root_case(seed_dir, workdir, record)
    write(Path(workdir) / f"results/{cid}_seed.json", json.dumps(summary))


class InProcessStudy:
    """Runs derivative cases in-process (prepare -> fake solve -> qualify), writing T06-style status records."""

    def __init__(self, testcase, mode=None, design=None):
        self.tmp = Path(tempfile.mkdtemp(prefix="t07-deriv-"))
        testcase.addCleanup(shutil.rmtree, self.tmp, True)
        self.seed = self.tmp / "seed"
        self.record = make_seed(self.seed)
        self.design = design or design_variant(self.record)
        self.repo = populate_repo(self.tmp / "repo", self.design)
        self.root = self.tmp / "study_root"
        (self.root / "study/cases").mkdir(parents=True)
        self.mode = mode or {}
        self.codes = {}

    def workdir(self, cid):
        work = self.root / "study/work" / f"{cid}-a1"
        if work.exists():
            shutil.rmtree(work)
        shutil.copytree(self.repo, work)
        return work

    def record_status(self, cid, code, outputs):
        case = D.case_by_id(self.design, cid)
        work = self.root / "study/work" / f"{cid}-a1"
        status = "complete" if code == 0 else "rejected" if code == 4 else "failed"
        evidence = [{"path": str((work / o).relative_to(self.root)), "sha256": D.sha256_file(work / o)}
                    for o in outputs if (work / o).is_file()] if status != "failed" else []
        write(self.root / "study/cases" / cid / "status.json", json.dumps({
            "schema_version": 1, "case_id": cid, "phase": case["phase"], "input_hash": "x", "status": status,
            "max_attempts": 1, "attempts": [{"attempt": 1, "status": status, "evidence": evidence,
                                             "workdir": str(work.relative_to(self.root))}]}))
        self.codes[cid] = code

    def run_case(self, cid, mode=None, env=None):
        work = self.workdir(cid)
        seed_workdir(work, self.seed, self.record, cid)
        __import__("primal_stopping").set_control_end_time(work / "system/controlDict", 8000)   # as the T06 driver
        prepared = D.prepare_case(self.design, cid, work)
        assert prepared["ok"], prepared["problems"]
        code = D.run_case(self.design, cid, work, runner=fake_runner(mode if mode is not None else self.mode),
                          environ=env or SOLVER_ENV)
        self.record_status(cid, code, [f"results/{cid}.json", f"results/{cid}_prepare.json", f"results/{cid}_seed.json"])
        return code

    def run_gate(self, cid):
        work = self.workdir(cid)
        D.collect_inputs(self.design, cid, work)
        code = D.gate(self.design, cid, work)
        self.record_status(cid, code, [f"results/{cid}.json", f"results/{cid}_inputs.json"])
        return code

    def run_all(self, order=None, stop_on_gate=True):
        plan = D.case_plan(self.design)
        ids = order or [c["id"] for c in plan]
        kinds = {c["id"]: c["kind"] for c in plan}
        for cid in ids:
            if kinds[cid] == "gate":
                if self.run_gate(cid) == 4 and stop_on_gate:
                    break
            else:
                self.run_case(cid)
        return self.results()

    def results(self):
        return D.load_results(self.root, self.design)


# =================================================================== tests

class DesignAndManifest(unittest.TestCase):
    def test_checked_in_design_is_the_frozen_builder_output(self):
        self.assertEqual((ROOT / D.DESIGN_PATH).read_text(), D.dumps(D.default_design()))
        self.assertEqual(D.validate_design(DESIGN), [])

    def test_manifest_is_generated_from_the_design(self):
        built = D.build_manifest(DESIGN)
        self.assertEqual((ROOT / D.MANIFEST_PATH).read_text(), json.dumps(built, indent=2) + "\n")
        self.assertEqual(built["pinned_files"][D.DESIGN_PATH], D.sha256_file(ROOT / D.DESIGN_PATH))

    def test_bounded_counts_cap_and_budget(self):
        manifest = json.loads((ROOT / D.MANIFEST_PATH).read_text())
        self.assertEqual(D.count_design_evaluations(DESIGN), 47)
        self.assertLessEqual(D.count_design_evaluations(DESIGN), 48)
        self.assertEqual(DESIGN["budget"]["design_evaluations"], 47)
        self.assertEqual(manifest["declared_case_count"], len(manifest["cases"]))
        self.assertEqual(manifest["role"], "derivatives")
        kinds = [c["kind"] for c in D.case_plan(DESIGN)]
        self.assertEqual(kinds.count("adjoint"), 1)
        self.assertEqual(kinds.count("gate"), len(DESIGN["directions"]))
        solver = [c for c in manifest["cases"] if c["solver"]]
        self.assertTrue(all(c["iteration_cap"] == 8000 and c["diagnostic_cap"] is True for c in solver))
        self.assertTrue(all(c["env"]["PRIMAL_STOP_POLICY"] == "residual" for c in solver))
        self.assertTrue(all(c["checkpoint"] == "snappy_control_20261005" for c in solver))
        self.assertTrue(all(c["max_attempts"] == 1 for c in manifest["cases"]))
        self.assertEqual(manifest["per_solve_cap"], {"production": 4000, "diagnostic": 8000})
        total = S.solver_wall_total(manifest)
        self.assertLessEqual(total, manifest["resources"]["solver_budget_seconds"])
        self.assertLessEqual(manifest["resources"]["solver_budget_seconds"] + manifest["resources"]["overhead_seconds"],
                             manifest["resources"]["job_budget_seconds"])
        self.assertEqual(manifest["resources"]["job_budget_seconds"], 6 * 3600)
        stops = {s["case"]: s["status_in"] for s in manifest["stop_conditions"]}
        self.assertEqual(stops["base"], ["rejected", "failed"])
        self.assertEqual(stops["adjoint"], ["rejected", "failed"])
        for direction in DESIGN["directions"]:
            self.assertEqual(stops[f"gate-{direction['phase']}"], ["rejected"])
        self.assertNotIn("snappy", json.dumps([c["argv"] for c in manifest["cases"]]).lower())
        # production default untouched: the manifest declares diagnostic caps, controlDict stays 4000
        self.assertRegex((ROOT / "system/controlDict").read_text(), r"endTime\s+4000;")

    def test_order_smallest_pair_first_and_noise_before_gate(self):
        ids = [c["id"] for c in D.case_plan(DESIGN)]
        self.assertEqual(ids[:10], ["base", "adjoint", "main10-h1m", "main10-h1p", "main10-h2m", "main10-h2p",
                                    "main10-h3m", "main10-h3p", "noise-main10-h3p", "noise-main10-h3m"])
        self.assertEqual(ids[10], "gate-main10")
        main10 = D.direction_by_id(DESIGN, "main10")
        self.assertEqual(main10["steps"], [7.5e-4, 1.5e-3, 3.0e-3])
        self.assertEqual(main10["components"]["mainShape"][10], 1.0)

    @unittest.skipUnless((ROOT / "logs/analysis/snappy_control_20261005/restart_checkpoint.json").is_file(),
                         "checkpoint record is local evidence (logs/ is not versioned)")
    def test_manifest_passes_the_t06_launcher_contract(self):
        manifest = json.loads((ROOT / D.MANIFEST_PATH).read_text())
        registry = json.loads((ROOT / "migration/hosts.json").read_text())
        S.validate_manifest(manifest, ROOT, registry, study_path=D.MANIFEST_PATH)

    def test_manifest_contract_with_a_stand_in_seed_record(self):
        with tempfile.TemporaryDirectory() as tmp:
            record = Path(tmp) / "record.json"
            record.write_text("{}")
            manifest = json.loads((ROOT / D.MANIFEST_PATH).read_text())
            manifest["checkpoints"]["snappy_control_20261005"]["record_sha256"] = D.sha256_file(record)
            registry = json.loads((ROOT / "migration/hosts.json").read_text())
            S.validate_manifest(manifest, ROOT, registry, seed_records={"snappy_control_20261005": record})

    def test_validator_rejects_unsafe_designs(self):
        bad = copy.deepcopy(DESIGN)
        bad["directions"][0]["steps"] = [7.5e-4, 1.5e-3, 2.0e-3]
        self.assertTrue(any("halve" in p for p in D.validate_design(bad)))
        bad = copy.deepcopy(DESIGN)
        bad["directions"].append(copy.deepcopy(bad["directions"][1]))
        bad["directions"][-1]["id"] = "extra"
        bad["budget"]["design_evaluations"] = D.count_design_evaluations(bad)
        self.assertTrue(any("48" in p for p in D.validate_design(bad)))
        bad = copy.deepcopy(DESIGN)
        bad["solver"]["env"]["PRIMAL_STOP_POLICY"] = "residual_or_cl"
        self.assertTrue(any("residual-only" in p for p in D.validate_design(bad)))
        bad = copy.deepcopy(DESIGN)
        bad["mesh_mode"]["fresh_remesh"] = True
        self.assertTrue(any("remesh" in p for p in D.validate_design(bad)))
        bad = copy.deepcopy(DESIGN)
        bad["responses"] = [r for r in bad["responses"] if r["name"] != "stall_margin.value"]
        self.assertTrue(any("stall_margin" in p for p in D.validate_design(bad)))
        bad = copy.deepcopy(DESIGN)
        bad["solver"]["iteration_cap"] = 4000
        self.assertTrue(any("8000" in p for p in D.validate_design(bad)))
        bad = copy.deepcopy(DESIGN)
        bad["directions"] = [d for d in bad["directions"] if d["id"] != "aoa"]
        bad["budget"]["design_evaluations"] = D.count_design_evaluations(bad)
        self.assertTrue(any("patchV" in p for p in D.validate_design(bad)))

    def test_all_dv_groups_and_critical_responses_have_scaled_steps(self):
        groups = set()
        for direction in DESIGN["directions"]:
            for group, vector in direction["components"].items():
                if any(vector):
                    groups.add(group)
            self.assertTrue(all(item["meaningful"] for item in direction["signal_plan"]), direction["id"])
            self.assertIn(direction["h_unit"], ("m", "deg", "dimensionless trust utilisation"))
        self.assertEqual(groups, set(D.DV_SIZES))
        names = {r["name"] for r in DESIGN["responses"]}
        for name in ("high_lift.aero_post.CL", "stall_margin.value", "high_lift.aero_post.mainSeparation",
                     "high_lift.aero_post.flapSeparation", "geometry.slotGeoGrad_KS", "geometry.slotGeoGrad_perim",
                     "geometry.mainThickness", "main_fairness.lower_second_difference"):
            self.assertIn(name, names)

    def test_c1_direction_reproduces_the_validated_step(self):
        c1 = D.direction_by_id(DESIGN, "c1")
        norm = c1["trust_norm_of_c1_step"]
        self.assertAlmostEqual(norm, 0.78125 * 0.000625 / 0.003, places=12)
        self.assertAlmostEqual(D.trust_norm(c1["components"]), 1.0, places=12)
        step = {g: [norm * v for v in vec] for g, vec in c1["components"].items()}
        self.assertAlmostEqual(step["patchV"][1], 0.78125 * 0.0625, places=12)   # 14.871688966358523 - 14.8228608...
        self.assertAlmostEqual(max(abs(v) for v in step["mainShape"]), 0.48828125e-3, places=15)
        self.assertAlmostEqual(max(abs(v) for v in step["flapShape"]), 0.3255208333e-3, places=12)


class Mapping(unittest.TestCase):
    FFD = (ROOT / DESIGN["reference"]["case_files"]["FFD/twoElementFFD.xyz"]["source"]).read_text()

    def test_offline_mapping_matches_the_pygeo_perturbation_record(self):
        report = D.offline_mapping_report(self.FFD, DESIGN)
        self.assertEqual([b["dims"] for b in report["blocks"]], [[8, 2, 2], [6, 2, 2]])
        main10 = report["shape_dvs"]["mainShape"][10]["points"]
        # pyGeo inside the solver image moved FFD ijk (6,0,0) and (6,0,1) for mainShape[10]
        # (perturbations/topology_perturb_main_p3mm/perturbation.json, task 3.1a).
        self.assertEqual([[p["i"], p["j"], p["k"]] for p in main10], [[6, 0, 0], [6, 0, 1]])
        self.assertTrue(all(p["direction"] == [0.0, 1.0, 0.0] for p in main10))
        self.assertAlmostEqual(main10[0]["xyz_m"][0], 0.7107142857143, places=12)
        self.assertLess(main10[0]["xyz_m"][1], 0.0)          # lower face
        record = ROOT / "perturbations/topology_perturb_main_p3mm/perturbation.json"
        if record.is_file():
            self.assertEqual(json.loads(record.read_text())["moved_ffd_control_points_ijk"], [[6, 0, 0], [6, 0, 1]])
        flap5 = report["shape_dvs"]["flapShape"][5]["points"]
        self.assertEqual([[p["i"], p["j"]] for p in flap5], [[3, 1], [3, 1]])
        le = D.shape_function_points("mainShape", 12)
        self.assertEqual(sorted((p["i"], p["j"], p["direction"][1]) for p in le),
                         [(0, 0, 1.0), (0, 0, 1.0), (0, 1, -1.0), (0, 1, -1.0)])

    def test_runtime_record_passes_for_every_direction(self):
        geometry = json.loads((ROOT / DESIGN["reference"]["case_files"]["cad/geometry.json"]["source"]).read_text())
        for direction in DESIGN["directions"]:
            increments = D.increments_for(direction, direction["steps"][-1])
            ffd, axis = FAKE["ffd_record"](self.FFD, geometry, increments, {})
            result = D.verify_ffd_record(ffd, increments, axis)
            self.assertEqual(result["status"], "pass", (direction["id"], result["problems"]))

    def test_runtime_record_detects_mapping_and_sign_errors(self):
        geometry = json.loads((ROOT / DESIGN["reference"]["case_files"]["cad/geometry.json"]["source"]).read_text())
        increments = D.increments_for(D.direction_by_id(DESIGN, "main10"), 3e-3)
        ffd, axis = FAKE["ffd_record"](self.FFD, geometry, increments, {"swap_shapes": True})
        self.assertEqual(D.verify_ffd_record(ffd, increments, axis)["status"], "fail")
        increments = D.increments_for(D.direction_by_id(DESIGN, "flap_rotation"), 0.5)
        ffd, axis = FAKE["ffd_record"](self.FFD, geometry, increments, {"rotation_sign_error": True})
        self.assertEqual(D.verify_ffd_record(ffd, increments, axis)["status"], "fail")
        self.assertEqual(D.verify_ffd_record({"error": "AttributeError: x"}, increments, axis)["status"], "unavailable")


class LogParsing(unittest.TestCase):
    def test_real_primary_log(self):
        text = (ROOT / "handoff/restart/latest_snappy/candidate/primary.log").read_text(errors="replace")
        parsed = D.parse_solver_log(text)
        self.assertEqual(len(parsed["solves"]), 1)
        solve = parsed["solves"][0]
        self.assertTrue(solve["residual_converged"])
        self.assertLess(solve["minimal_residual"], 1e-7)
        self.assertTrue(solve["mesh_check"]["ok"])
        self.assertEqual(solve["mesh_check"]["bounding_box"], [[-8.0, -6.0, 0.0], [12.0, 6.0, 0.1]])
        self.assertIn("CL", solve["functions"])
        self.assertEqual(parsed["remesh_markers"], [])

    def test_capped_and_failed_mesh(self):
        lines = []
        FAKE["mesh_block"](lines, ok=False)
        FAKE["solve_block"](lines, 1, 8000, False, {"CL": 3.3})
        solve = D.parse_solver_log("\n".join(lines))["solves"][0]
        self.assertFalse(solve["residual_converged"])
        self.assertEqual(solve["iterations"], 8000)
        self.assertFalse(solve["mesh_check"]["ok"])
        self.assertEqual(solve["mesh_check"]["failed_checks"], 1)

    def test_adjoint_reasons(self):
        good = "**Completed**! Total iterations: 188. PetscConvergedReason: 2.\nResidual tolerance satisfied, solution finished!\n"
        self.assertTrue(D.parse_adjoint_log(good * 3)["ok"])
        self.assertFalse(D.parse_adjoint_log(good + good.replace(": 2.", ": -3."))["ok"])
        self.assertFalse(D.parse_adjoint_log("")["ok"])


class Classification(unittest.TestCase):
    K, CEIL, TARGET = 2, 0.05, 0.01

    def levels(self, func, steps):
        return [{"h": h, "plus": func(h), "minus": func(-h)} for h in steps]

    def test_exact_quadratic_is_verified_second_order(self):
        steps = [7.5e-4, 1.5e-3, 3.0e-3]
        f = lambda h: 3.3947 + 1.166 * h + 120.0 * h * h  # noqa: E731
        result = D.classify_component(self.levels(f, steps), 1.166, f(0.0), 3e-5, self.K, self.CEIL, self.TARGET, False)
        self.assertEqual(result["status"], "verified")
        self.assertEqual(result["taylor"]["status"], "second_order")
        self.assertAlmostEqual(result["taylor"]["order"], 2.0, places=6)

    def test_gradient_error_fails_and_is_first_order(self):
        steps = [7.5e-4, 1.5e-3, 3.0e-3]
        f = lambda h: 3.3947 + 1.166 * h + 120.0 * h * h  # noqa: E731
        result = D.classify_component(self.levels(f, steps), 1.166 * 1.2, f(0.0), 3e-5, self.K, self.CEIL,
                                      self.TARGET, False)
        self.assertEqual(result["status"], "fail")
        self.assertTrue(result["clear_disagreement"])
        self.assertLess(result["taylor"]["order"], 1.5)

    def test_sign_error_is_a_clear_disagreement(self):
        steps = [7.5e-4, 1.5e-3, 3.0e-3]
        f = lambda h: 3.3947 + 1.166 * h  # noqa: E731
        result = D.classify_component(self.levels(f, steps), -1.166, f(0.0), 3e-5, self.K, self.CEIL, self.TARGET, False)
        self.assertEqual(result["status"], "fail")
        self.assertTrue(any(lv.get("sign_mismatch") for lv in result["levels"]))

    def test_noise_limited_component_is_unresolved_not_verified(self):
        steps = [7.5e-4, 1.5e-3, 3.0e-3]
        noise = {7.5e-4: 2e-5, -7.5e-4: -1e-5, 1.5e-3: -2e-5, -1.5e-3: 1.5e-5, 3e-3: 1e-5, -3e-3: -2e-5}
        f = lambda h: 0.0058 + 1e-3 * h + noise.get(h, 0.0)  # noqa: E731
        result = D.classify_component(self.levels(f, steps), 1e-3, 0.0058, 3e-5, self.K, self.CEIL, self.TARGET, False)
        self.assertEqual(result["status"], "consistent_unresolved")
        self.assertTrue(all(not lv["meaningful"] for lv in result["levels"]))
        self.assertFalse(D.requirement_met("verified", result["status"], "inactive"))
        self.assertTrue(D.requirement_met("verified_or_inactive_consistent", result["status"], "inactive"))
        self.assertFalse(D.requirement_met("verified_or_inactive_consistent", result["status"], "active"))

    def test_adjoint_meaningful_but_fd_flat_is_a_disagreement(self):
        steps = [7.5e-4, 1.5e-3, 3.0e-3]
        f = lambda h: 3.3947  # noqa: E731
        result = D.classify_component(self.levels(f, steps), 1.166, 3.3947, 3e-5, self.K, self.CEIL, self.TARGET, False)
        self.assertEqual(result["status"], "fail")
        self.assertTrue(result["clear_disagreement"])

    def test_small_truncation_but_unresolved_taylor_stays_inconclusive(self):
        steps = [7.5e-4, 1.5e-3, 3.0e-3]
        f = lambda h: 3.3947 + 1.166 * h  # noqa: E731   exactly linear CFD response: remainder below the noise floor
        result = D.classify_component(self.levels(f, steps), 1.166, f(0.0), 3e-5, self.K, self.CEIL, self.TARGET, False)
        self.assertEqual(result["taylor"]["status"], "noise_dominated")
        self.assertEqual(result["status"], "inconclusive")
        det = D.classify_component(self.levels(f, steps), 1.166, f(0.0), 3.4e-10, self.K, self.CEIL, self.TARGET, True)
        self.assertEqual(det["taylor"]["status"], "linear_exact")
        self.assertEqual(det["status"], "verified")

    def test_deterministic_zero_and_missing(self):
        steps = [7.5e-4, 1.5e-3, 3.0e-3]
        zero = D.classify_component(self.levels(lambda h: 1.0, steps), 0.0, 1.0, 1e-10, self.K, self.CEIL, self.TARGET, True)
        self.assertEqual(zero["status"], "consistent_zero")
        levels = self.levels(lambda h: 1.0 + h, steps)
        for level in levels:
            level["plus"] = None
        self.assertEqual(D.classify_component(levels, 1.0, 1.0, 3e-5, self.K, self.CEIL, self.TARGET, False)["status"],
                         "missing")

    def test_physical_totals_undo_driver_scaling(self):
        metadata = {"objectives": {"high_lift.aero_post.CL": {"scaler": -1.0}},
                    "constraints": {"stall_margin.value": {"scaler": 10.0}},
                    "design_vars": {"mainShape": {"scaler": 20.0}, "patchV": {"scaler": 0.2}}}
        physical = {"high_lift.aero_post.CL": {"mainShape": [[1.166, 2.0]], "patchV": [[0.0129]]},
                    "stall_margin.value": {"mainShape": [[0.5, 0.25]], "patchV": [[-0.01]]}}
        scaled = {"high_lift.aero_post.CL": {"mainShape": [[-1.166 / 20, -2.0 / 20]], "patchV": [[-0.0129 / 0.2]]},
                  "stall_margin.value": {"mainShape": [[5.0 / 20, 2.5 / 20]], "patchV": [[-0.1 / 0.2]]}}
        back = D.physical_totals(scaled, metadata)
        for of, row in physical.items():
            for wrt, matrix in row.items():
                for a, b in zip(D.flat(back[of][wrt]), D.flat(matrix)):
                    self.assertAlmostEqual(a, b, places=12)


class StridedBuffers(unittest.TestCase):
    def test_plain_handles_interleaved_scenario_views(self):
        interleaved = np.arange(32, dtype=float)
        high_lift, probe = interleaved[0::2], interleaved[1::2]
        self.assertEqual(high_lift.strides, (16,))
        self.assertEqual(D.plain(high_lift), list(np.ascontiguousarray(high_lift)))
        self.assertEqual(D.plain(probe)[:3], [1.0, 3.0, 5.0])
        block = np.arange(24.0).reshape(4, 6)[:, ::3]
        self.assertEqual(D.plain(block), block.tolist())
        self.assertIsNone(D.plain(np.float64("nan")))
        self.assertEqual(D.plain({("of", "wrt"): np.array([[1.0]])}), {"of|wrt": [[1.0]]})

    def test_collect_point_with_strided_solver_values(self):
        interleaved = np.linspace(0.0, 3.1, 32)

        class Driver:
            def get_design_var_values(self, driver_scaling=True):
                assert driver_scaling is False
                return {"mainShape": interleaved[0:28:2], "patchV": interleaved[1:2]}

            def get_objective_values(self, driver_scaling=True):
                assert driver_scaling is False
                return {"high_lift.aero_post.CL": interleaved[30:31]}

            def get_constraint_values(self, driver_scaling=True):
                assert driver_scaling is False
                return {"geometry.mainThickness": interleaved[::-3]}

        class Problem:
            driver = Driver()
            model = None

            def get_val(self, name, get_remote=True):
                return interleaved[1::4]

        record = D.collect_point(Problem())
        self.assertEqual(record["design_variables"]["mainShape"], interleaved[0:28:2].tolist())
        self.assertEqual(record["responses"]["geometry.mainThickness"], interleaved[::-3].tolist())
        self.assertIn("error", record["ffd"])
        json.dumps(record)

    def test_runscript_cython_boundary_adapter_copies_strided_buffers(self):
        tree = ast.parse((ROOT / "runScript.py").read_text())
        node = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "_ContiguousCythonBoundary")
        namespace = {"np": np, "MPI": type("MPI", (), {"COMM_WORLD": type("C", (), {"rank": 1})})}
        exec(compile(ast.Module(body=[node], type_ignores=[]), "runScript_adapter", "exec"), namespace)

        class CythonLike:
            def updateOFFields(self, states):
                if not states.flags.c_contiguous:
                    raise ValueError("ndarray is not C-contiguous")
                return float(states.sum())

            def calcdRdWT(self, seeds, out):
                if not (seeds.flags.c_contiguous and out.flags.c_contiguous):
                    raise ValueError("ndarray is not C-contiguous")
                out[:] = 2.0 * seeds

        wrapped = namespace["_ContiguousCythonBoundary"](CythonLike(), "solver")
        states = np.arange(20, dtype=float)
        self.assertEqual(wrapped.updateOFFields(states[0::2]), float(states[0::2].sum()))
        buffer = np.zeros(20)
        wrapped.calcdRdWT(states[1::2], buffer[0::2])
        self.assertEqual(buffer[0::2].tolist(), (2.0 * states[1::2]).tolist())
        self.assertEqual(buffer[1::2].tolist(), [0.0] * 10)


def _openmdao():
    try:
        import openmdao.api as om  # noqa: F401
        return om
    except Exception:  # pragma: no cover - optional on a workstation
        return None


@unittest.skipUnless(_openmdao(), "OpenMDAO is not installed on this workstation (the solver image pins 3.45.0)")
class OpenMDAOConventions(unittest.TestCase):
    """The runScript adapters against a real OpenMDAO problem with runScript's DV/scaler/objective-sign structure."""

    def problem(self):
        om = _openmdao()
        p = om.Problem()
        ivc = p.model.add_subsystem("dvs", om.IndepVarComp(), promotes=["*"])
        ivc.add_output("patchV", val=np.array([50.0, 14.8]))
        ivc.add_output("mainShape", val=np.zeros(14))
        p.model.add_subsystem("f", om.ExecComp("CL = 3.39 + 0.0129*v[1] + sum(1.166*s) + 10*s[0]**2",
                                               v=np.zeros(2), s=np.zeros(14)))
        p.model.add_subsystem("g", om.ExecComp("KS = 0.028 + 0.4*s[1] - 0.001*v[1]", v=np.zeros(2), s=np.zeros(14)))
        p.model.connect("patchV", ["f.v", "g.v"])
        p.model.connect("mainShape", ["f.s", "g.s"])
        p.model.add_design_var("patchV", indices=[1], lower=14.0, upper=15.5, scaler=0.2)
        p.model.add_design_var("mainShape", lower=-0.003, upper=0.003, scaler=20.0)
        p.model.add_objective("f.CL", scaler=-1.0)
        p.model.add_constraint("g.KS", upper=2.8406e-2, scaler=40.0)
        p.driver = om.ScipyOptimizeDriver()
        p.setup(mode="rev")
        return p

    def test_unscaled_values_metadata_and_totals(self):
        p = self.problem()
        base = {"patchV": [50.0, 14.8], "mainShape": [0.0] * 14, "flapRotation": [0.0],
                "flapTranslation": [0.0, 0.0], "flapShape": [0.0] * 10}
        for name, value in D.leg_values(base, {"mainShape": [0.001] + [0.0] * 13, "patchV": [0.0, 0.25]}).items():
            if name in ("patchV", "mainShape"):
                p.set_val(name, np.asarray(value))
        p.run_model()
        record = D.collect_point(p)
        self.assertEqual(record["design_variables"]["patchV"], [15.05])            # AOA only (indices [1])
        self.assertEqual(record["values"]["patchV"], [50.0, 15.05])
        self.assertAlmostEqual(record["responses"]["f.CL"][0], 3.39 + 0.0129 * 15.05 + 1.166e-3 + 1e-5, places=12)
        self.assertIn("error", record["ffd"])                                      # no pyGeo here: recorded, not fatal
        meta = D.driver_metadata(p)
        self.assertAlmostEqual(meta["constraints"]["g.KS"]["upper"], 2.8406e-2 * 40.0, places=12)   # scaled bound
        physical = D.plain_totals(p.compute_totals(return_format="dict", driver_scaling=False))
        scaled = D.plain_totals(p.compute_totals(return_format="dict", driver_scaling=True))
        self.assertEqual(set(physical), {"f.CL", "g.KS"})
        self.assertAlmostEqual(physical["f.CL"]["patchV"][0][0], 0.0129, places=12)
        self.assertAlmostEqual(scaled["f.CL"]["patchV"][0][0], -0.0129 / 0.2, places=12)
        back = D.physical_totals(scaled, meta)
        for of in physical:
            for wrt in physical[of]:
                for a, b in zip(D.flat(back[of][wrt]), D.flat(physical[of][wrt])):
                    self.assertAlmostEqual(a, b, places=12)
        response = {"name": "g.KS", "role": "geometric constraint", "bound": "driver metadata"}
        value = record["responses"]["g.KS"]
        activity = D.constraint_activity(response, value, None, meta)
        slack = 40.0 * (2.8406e-2 - value[0])
        self.assertEqual(activity, ["inactive" if slack > 0.05 else "active"])


class FakeSolverStudies(unittest.TestCase):
    def test_correct_adjoint_verifies_every_critical_direction(self):
        study = InProcessStudy(self)
        results = study.run_all()
        self.assertTrue(all(study.codes[c["id"]] == 0 for c in D.case_plan(study.design)), study.codes)
        report = D.assess_study(study.design, results)
        self.assertEqual(report["seed_consistency"]["mismatched"], [])
        self.assertTrue(all(c["status"] == "pass" for c in report["identical_start"]))
        cl_noise = report["noise"]["high_lift.aero_post.CL"]
        self.assertEqual(cl_noise["u"], [max(3e-5, cl_noise["measured_range"])])
        for did, direction in report["directions"].items():
            self.assertEqual(direction["responses"]["cl"]["status"], "verified", did)
            self.assertEqual(direction["status"], "pass", (did, direction["requirements_unmet"]))
            self.assertEqual(direction["clear_disagreement"], [])
            perimeter = direction["responses"]["slot_perimeter"]["components"][0]
            self.assertEqual(perimeter["activity"], "inactive_indicator")
        aoa = report["directions"]["aoa"]["responses"]["geometry_mainthickness"]
        self.assertEqual(aoa["status"], "consistent_zero")
        sep = report["directions"]["main10"]["responses"]["main_separation"]["components"][0]
        self.assertEqual(sep["status"], "consistent_unresolved")      # 1e-4 1/m slope: noise-limited
        self.assertTrue(sep["requirement_met"])                        # inactive constraint
        gate = json.loads((study.root / "study/work/gate-c1-a1/results/gate-c1.json").read_text())
        self.assertTrue(gate["continue"])

    def test_results_do_not_depend_on_case_order(self):
        forward = InProcessStudy(self)
        plan = D.case_plan(forward.design)
        solver_ids = [c["id"] for c in plan if c["kind"] != "gate"]
        forward.run_all(order=solver_ids)
        shuffled = InProcessStudy(self)
        order = solver_ids[:2] + solver_ids[2:][::-1]
        shuffled.run_all(order=order)
        a = D.assess_study(forward.design, forward.results())
        b = D.assess_study(shuffled.design, shuffled.results())
        for did in a["directions"]:
            for rid in ("cl", "stall_margin", "slot_ks"):
                la = [lv.get("fd") for comp in a["directions"][did]["responses"][rid]["components"] for lv in comp["levels"]]
                lb = [lv.get("fd") for comp in b["directions"][did]["responses"][rid]["components"] for lv in comp["levels"]]
                self.assertEqual(la, lb, (did, rid))

    def test_unrestored_seed_is_excluded(self):
        study = InProcessStudy(self)
        plan = [c["id"] for c in D.case_plan(study.design)][:8]
        study.run_all(order=plan)
        work = study.root / "study/work/main10-h1p-a1"
        summary = json.loads((work / "results/main10-h1p.json").read_text())
        summary["seed"]["fields_digest"] = "f" * 64                      # e.g. a warm start from the last case
        (work / "results/main10-h1p.json").write_text(json.dumps(summary))
        study.record_status("main10-h1p", 0, ["results/main10-h1p.json"])
        report = D.assess_study(study.design, study.results())
        self.assertEqual(report["seed_consistency"]["mismatched"], ["main10-h1p"])
        level = report["directions"]["main10"]["responses"]["cl"]["components"][0]["levels"][0]
        self.assertEqual(level["status"], "missing")

    def test_sign_error_stops_after_the_first_phase(self):
        study = InProcessStudy(self, mode={"cl_sign_error": True})
        study.run_all()
        self.assertEqual(study.codes["gate-main10"], 4)
        self.assertNotIn("flap5-h1m", study.codes)
        gate = json.loads((study.root / "study/work/gate-main10-a1/results/gate-main10.json").read_text())
        self.assertIn("clear disagreement: cl[0]", gate["decision"]["reasons"])

    def test_scaled_totals_used_as_physical_are_detected_and_converted(self):
        study = InProcessStudy(self, mode={"scaled_totals": True})
        results = study.run_all(stop_on_gate=False)
        report = D.assess_study(study.design, results)
        self.assertEqual(report["directions"]["main10"]["responses"]["cl"]["status"], "fail")
        self.assertEqual(report["directions"]["flap_ty"]["responses"]["cl"]["status"], "fail")
        totals = results["adjoint"]["summary"]["totals"]
        metadata = {"objectives": {"high_lift.aero_post.CL": {"scaler": -1.0}}, "constraints": {},
                    "design_vars": {"patchV": {"scaler": 0.2}, "flapRotation": {"scaler": 0.2},
                                    "flapTranslation": {"scaler": 100.0}, "mainShape": {"scaler": 20.0},
                                    "flapShape": {"scaler": 30.0}}}
        fixed = D.physical_totals(totals, metadata)
        repaired = D.assess_direction(study.design, D.direction_by_id(study.design, "main10"), results, totals=fixed)
        self.assertEqual(repaired["responses"]["cl"]["status"], "verified")

    def test_qualification_rejects_invalid_solves(self):
        study = InProcessStudy(self)
        study.run_case("base")
        cases = {"main10-h1m": {"unconverged": ["main10-h1m"]}, "main10-h1p": {"mesh_fail": "main10-h1p"},
                 "main10-h2m": {"bbox_bug": "main10-h2m"}, "main10-h2p": {"apply_bug": "main10-h2p"},
                 "main10-h3m": {"swap_shapes": True}}
        expected = {"main10-h1m": "not residual-converged", "main10-h1p": "checkMesh",
                    "main10-h2m": "bounding box", "main10-h2p": "applied mainShape", "main10-h3m": "dv_mapping_mismatch"}
        for cid, mode in cases.items():
            self.assertEqual(study.run_case(cid, mode=mode), 4, cid)
            summary = json.loads((study.root / f"study/work/{cid}-a1/results/{cid}.json").read_text())
            self.assertTrue(any(expected[cid] in r for r in summary["reasons"]), (cid, summary["reasons"]))
            self.assertEqual(summary["legs"][0]["status"], "rejected")
        self.assertEqual(study.run_case("main10-h3p", mode={"crash": "main10-h3p"}), 5)
        parsed = D.parse_solver_log((study.root / "study/work/main10-h3p-a1" / D.SOLVER_LOG).read_text())
        self.assertEqual(len(parsed["solves"]), 2)
        bad_env = dict(SOLVER_ENV, PRIMAL_STOP_POLICY="residual_or_cl")
        self.assertEqual(study.run_case("noise-main10-h3p", env=bad_env), 5)

    def test_unexpected_solve_count_rejects_all_legs(self):
        study = InProcessStudy(self)
        work = study.workdir("noise-main10-h3m")
        seed_workdir(work, study.seed, study.record, "noise-main10-h3m")
        __import__("primal_stopping").set_control_end_time(work / "system/controlDict", 8000)
        D.prepare_case(study.design, "noise-main10-h3m", work)

        def runner(workdir, stage, env, log_path):
            code = fake_runner({})(workdir, stage, env, log_path)
            lines = []
            FAKE["mesh_block"](lines)
            FAKE["solve_block"](lines, 9, 1300, True, {"CL": 3.39})
            with open(log_path, "a") as stream:
                stream.write("\n".join(lines) + "\n")
            return code
        self.assertEqual(D.run_case(study.design, "noise-main10-h3m", work, runner=runner, environ=SOLVER_ENV), 4)
        summary = json.loads((work / "results/noise-main10-h3m.json").read_text())
        self.assertTrue(any("primal solves" in r for r in summary["reasons"]))
        self.assertEqual({leg["status"] for leg in summary["legs"]}, {"rejected"})

    def test_adjoint_failure_rejects_the_adjoint_case(self):
        study = InProcessStudy(self, mode={"adjoint_fail": True})
        self.assertEqual(study.run_case("adjoint"), 4)
        summary = json.loads((study.root / "study/work/adjoint-a1/results/adjoint.json").read_text())
        self.assertTrue(any("adjoint linear solves" in r for r in summary["reasons"]))

    def test_case_level_rejection_invalidates_every_leg(self):
        study = InProcessStudy(self)
        work = study.workdir("noise-main10-h3p")
        seed_workdir(work, study.seed, study.record, "noise-main10-h3p")
        __import__("primal_stopping").set_control_end_time(work / "system/controlDict", 8000)
        D.prepare_case(study.design, "noise-main10-h3p", work)

        def runner(workdir, stage, env, log_path):
            code = fake_runner({})(workdir, stage, env, log_path)
            (Path(workdir) / "constant/polyMesh/points").write_text("remeshed\n")   # connectivity not held
            return code
        self.assertEqual(D.run_case(study.design, "noise-main10-h3p", work, runner=runner, environ=SOLVER_ENV), 4)
        summary = json.loads((work / "results/noise-main10-h3p.json").read_text())
        self.assertEqual([leg["status"] for leg in summary["legs"]], ["rejected", "rejected"])

    def test_collect_inputs_refuses_modified_evidence(self):
        study = InProcessStudy(self)
        for cid in ("base", "adjoint"):
            study.run_case(cid)
        target = study.root / "study/work/base-a1/results/base.json"
        target.write_text(target.read_text().replace('"complete"', '"tampered"', 1))
        work = study.workdir("gate-main10")
        with self.assertRaises(ValueError):
            D.collect_inputs(study.design, "gate-main10", work)


# ----------------------------------------------- real T06 driver integration

class DriverExecutor:
    """Host double for the real StudyDriver: prepare commands and command-case containers run for real."""

    def __init__(self, mode=None):
        self.time = 1_800_000_000.0
        self.containers = {}
        self.mode = mode or {}
        self.crash_logs_for = None

    def now(self):
        return self.time

    def sleep(self, seconds):
        self.time += seconds

    def hostname(self):
        return "fakehost"

    def pid(self):
        return 1

    def which(self, name):
        return f"/usr/bin/{name}"

    def disk_free(self, path):
        return 500 * 2**30, 10**7

    def tree_bytes(self, path):
        return 1000

    def read_text(self, path):
        raise OSError(path)

    def run(self, argv, *, input=None, timeout=None, env=None, cwd=None):
        self.time += 1.0
        if argv[:2] == ["docker", "run"] and "--rm" in argv:
            return S.Result(0, "dafoamuser:x:1234:\n")
        if argv[:2] == ["docker", "run"]:
            name = argv[argv.index("--name") + 1]
            workdir = argv[argv.index("--volume") + 1].split(":")[0]
            envs = dict(a.split("=", 1) for i, a in enumerate(argv) if i and argv[i - 1] == "--env")
            command = argv[argv.index("study-case") + 1:]
            run_env = {**os.environ, **envs, "FAKE_MODE": json.dumps(self.mode), "PYTHONPATH": "post"}
            done = subprocess.run(command, cwd=workdir, env=run_env, capture_output=True, text=True)
            self.containers[name] = {"Running": False, "ExitCode": done.returncode, "OOMKilled": False,
                                     "log": done.stdout + done.stderr}
            return S.Result(0, f"id-{name}\n")
        if argv[:2] == ["docker", "inspect"]:
            state = self.containers.get(argv[-1])
            return S.Result(0, json.dumps(state)) if state else S.Result(1, "", "Error: No such object")
        if argv[:2] == ["docker", "logs"]:
            if self.crash_logs_for and self.crash_logs_for in argv[-1]:
                self.crash_logs_for = None
                raise RuntimeError("driver killed after the container finished")
            return S.Result(0, self.containers.get(argv[-1], {}).get("log", ""))
        if argv[:2] == ["docker", "stop"]:
            return S.Result(0)
        if argv[0] in ("python3", "bash"):
            done = subprocess.run(argv, cwd=cwd, env={**os.environ, **(env or {})}, capture_output=True, text=True)
            return S.Result(done.returncode, done.stdout, done.stderr)
        return S.Result(127, "", f"unscripted {argv[:2]}")


class DriverIntegration(unittest.TestCase):
    """The generated manifest executed by the real T06 StudyDriver (prepare, seed, run-case, gates, stops)."""

    def build(self, mode=None):
        tmp = Path(tempfile.mkdtemp(prefix="t07-driver-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        seed = tmp / "seed/case_state"
        record = make_seed(seed)
        root = tmp / "runs/study"
        populate_repo(root, DESIGN)
        record_path = write(root / "logs/analysis/snappy_control_20261005/restart_checkpoint.json", json.dumps(record))
        design = design_variant(record, D.sha256_file(record_path))
        write(root / D.DESIGN_PATH, D.dumps(design))
        write(root / "workflow.sh", "#!/usr/bin/env bash\nexec python3 \"$(dirname \"$0\")/fake_solver.py\" \"$@\"\n")
        write(root / "fake_solver.py", FAKE_SOLVER)
        manifest = D.build_manifest(design, root)
        write(root / D.MANIFEST_PATH, json.dumps(manifest, indent=2))
        registry = json.loads((root / "migration/hosts.json").read_text())
        S.validate_manifest(manifest, root, registry, study_path=D.MANIFEST_PATH)
        files = []
        for path in sorted(root.rglob("*")):
            rel = str(path.relative_to(root))
            if path.is_file() and not rel.startswith("logs/") and "__pycache__" not in rel:
                files.append({"path": rel, "bytes": path.stat().st_size, "sha256": S.sha256_file(path)})
        write(root / S.SNAPSHOT_MANIFEST, json.dumps({"files": files}))
        shutil.copyfile(record_path, root / S.SEED_RECORD_REMOTE)
        return root, seed, manifest, design, DriverExecutor(mode)

    def driver(self, root, seed, manifest, executor, resume=False):
        return S.StudyDriver(executor, root, manifest, D.MANIFEST_PATH, "t07-test", root.parent, 48, str(seed),
                             resume=resume, guard=lambda *args: None)

    def test_interrupted_driver_resumes_and_the_collection_verifies(self):
        root, seed, manifest, design, executor = self.build()
        executor.crash_logs_for = "noise-main10-h3m"
        with self.assertRaises(RuntimeError):
            self.driver(root, seed, manifest, executor).run()
        progress = S.Progress(root)
        self.assertEqual(progress.read("main10-h3p")["status"], "complete")
        self.assertEqual(progress.read("noise-main10-h3m")["status"], "running")
        self.assertIsNone(progress.read("gate-main10"))
        before = progress.read("base")["attempts"][-1]["evidence"]
        code = self.driver(root, seed, manifest, executor, resume=True).run()
        self.assertEqual(code, 0, S.read_monitor(root))
        statuses = progress.statuses(manifest)
        self.assertTrue(all(s == "complete" for s in statuses.values()), statuses)
        self.assertEqual(progress.read("base")["attempts"][-1]["evidence"], before)     # skipped, not re-run
        self.assertEqual(len(progress.read("noise-main10-h3m")["attempts"]), 1)          # adopted, not relaunched
        monitor = S.read_monitor(root)
        self.assertEqual((monitor["status"], monitor["exit_code"], monitor["oom_killed"]), ("finished", 0, False))
        attempt = progress.read("main10-h1p")["attempts"][-1]
        self.assertEqual(attempt["iteration_cap_change"]["to"], 8000)
        self.assertTrue(attempt["diagnostic_cap"])
        listing = S.list_evidence(root, manifest)
        collected = root.parent / "collected"
        for item in listing["eligible"]:
            target = collected / item["path"]
            target.parent.mkdir(parents=True, exist_ok=True)
            if item["mode"] == "file":
                shutil.copyfile(root / item["path"], target)
                self.assertEqual(S.sha256_file(target), item["sha256"])
            else:
                target.write_text(S.read_tail(root, item["path"], item["tail_lines"])["text"])
        report = D.assess_study(design, D.load_results(collected, design))
        self.assertTrue(all(d["responses"]["cl"]["status"] == "verified" for d in report["directions"].values()))
        out = collected / "analysis.json"
        self.assertEqual(D.main(["analyze", "--design", str(root / D.DESIGN_PATH), "--collected", str(collected),
                                 "--output", str(out)]), 0)
        self.assertIn("directions", json.loads(out.read_text()))
        # a changed completed result refuses a further resume (no silent reuse)
        target = root / progress.read("base")["attempts"][-1]["evidence"][0]["path"]
        target.write_text(target.read_text() + " ")
        with self.assertRaises(S.RestartMismatch):
            self.driver(root, seed, manifest, executor, resume=True).run()

    def test_gate_stop_condition_retains_completed_phases(self):
        root, seed, manifest, design, executor = self.build({"cl_sign_error": True})
        code = self.driver(root, seed, manifest, executor).run()
        self.assertEqual(code, S.EXIT_DIAGNOSTIC)
        statuses = S.Progress(root).statuses(manifest)
        self.assertEqual(statuses["gate-main10"], "rejected")
        self.assertTrue(all(statuses[c] == "complete" for c in statuses if c.startswith(("main10-", "noise-"))))
        self.assertTrue(all(statuses[c] == "pending" for c in statuses if c.startswith(("flap5", "aoa", "c1"))))
        monitor = S.read_monitor(root)
        self.assertEqual(monitor["summary"]["stopped_by"], "stop_condition:stop-after-gate-main10")


if __name__ == "__main__":
    unittest.main()
