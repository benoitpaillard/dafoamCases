#!/usr/bin/env python3
"""Build a controlled single-control-point FFD perturbation of a checkpoint CAD.

Two steps, so the pyGeo part runs where pyGeo works (the exact solver image)
and the rest runs anywhere with numpy:

``deform`` (inside the solver image) applies one shape-function design
variable, e.g. ``mainShape[k] = +0.003`` m, with the same pyGeo FFD/shape
functions as the optimizer (``post/export_shapes.build_geometry``) and writes
the deformed ``main.dat``/``flap.dat`` plus a ``geometry.json`` whose
cumulative ``shape_reference`` thickness/volume ratios are multiplied by the
local pyGeo ratios (the export_best_design rebase rule; never reset).

``package`` (host side) canonicalises each deformed CAD exactly as the
validation mesher will (``cad/generate_geometry.py --preserve-profiles``,
checked to be a fixed point), regenerates the FFD from it, runs
``post/check_profile_regularity.py`` against the immutable fairness reference,
computes the first-order CL change predicted by a saved CL adjoint, and writes
a self-describing package with input/output SHA-256 digests. The package is
applied on the solver host by ``migration/apply_ffd_perturbation.py``.
Nothing here launches CFD.
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
CASE_FILES = ("cad/main.dat", "cad/flap.dat", "cad/geometry.json", "FFD/twoElementFFD.xyz")
SPAN = 0.1


def sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def digests(root: Path, names=CASE_FILES) -> dict:
    return {name: sha256(root / name) for name in names}


def candidate_name(dv: str, index: int, delta_m: float) -> str:
    sign = "p" if delta_m > 0 else "m"
    return f"{dv}_k{index:02d}_{sign}{abs(delta_m) * 1000.0:g}mm"


# --------------------------------------------------------------------- deform
def _extruded_surface(profiles):
    """Triangulate closed, span-extruded profiles as pyGeo point-vector data."""
    p0, v1, v2 = [], [], []
    for points in profiles:
        loop = np.vstack((points, points[:1]))
        for a, b in zip(loop[:-1], loop[1:]):
            a0, b0 = np.r_[a, 0.0], np.r_[b, 0.0]
            a1, b1 = np.r_[a, SPAN], np.r_[b, SPAN]
            for x, y, z in ((a0, b0, b1), (a0, b1, a1)):
                p0.append(x)
                v1.append(y - x)
                v2.append(z - x)
    return [np.asarray(p0), np.asarray(v1), np.asarray(v2)]


def deform(args):
    sys.path.insert(0, str(ROOT / "post"))
    from pygeo import DVConstraints  # noqa: E402  (solver image only)
    from export_shapes import build_geometry, flap_point  # noqa: E402

    base = args.base_dir.resolve()
    metadata = json.loads((base / "cad" / "geometry.json").read_text(encoding="utf-8"))
    raw = {name: np.loadtxt(base / "cad" / f"{name}.dat", skiprows=1) for name in ("main", "flap")}
    headers = {name: (base / "cad" / f"{name}.dat").read_text(encoding="utf-8").splitlines()[0]
               for name in ("main", "flap")}
    eps = 1.0e-5
    angle = float(metadata["flap"]["angle_deg"])
    origin = np.asarray(metadata["flap"]["origin_m"], dtype=float)
    flap_le = flap_point(angle, origin, 0.015)
    flap_te = flap_point(angle, origin, 0.305)
    # Same sections as runScript.py (thickness/volume constraint definitions).
    sections = {
        "main": ([[0.02, 0.0, eps], [0.02, 0.0, SPAN - eps]],
                 [[0.78, 0.0, eps], [0.78, 0.0, SPAN - eps]], 25),
        "flap": ([[*flap_le, eps], [*flap_le, SPAN - eps]],
                 [[*flap_te, eps], [*flap_te, SPAN - eps]], 18),
    }
    out_root = args.output_dir.resolve()
    out_root.mkdir(parents=True, exist_ok=True)
    summary = []
    for index in args.index:
        for delta in args.delta_m:
            geometry = build_geometry(base)
            dvcon = DVConstraints()
            dvcon.setDVGeo(geometry)
            dvcon.setSurface(_extruded_surface([raw["main"], raw["flap"]]))
            for element, (le, te, n_chord) in sections.items():
                dvcon.addThicknessConstraints2D(le, te, nSpan=2, nChord=n_chord, name=f"{element}Thickness")
                dvcon.addVolumeConstraint(le, te, nSpan=2, nChord=n_chord, name=f"{element}Volume")
            current = geometry.getValues()
            if args.dv not in current:
                raise SystemExit(f"Unknown design variable {args.dv}")
            values = {name: np.zeros_like(np.atleast_1d(value), dtype=float) for name, value in current.items()}
            if not 0 <= index < values[args.dv].size:
                raise SystemExit(f"{args.dv} has {values[args.dv].size} entries; index {index} is invalid")
            values[args.dv][index] = float(delta)
            # Map the shape function back to its FFD control points.
            volume = 0 if args.dv == "mainShape" else 1
            local = geometry.getLocalIndex(volume)
            shape = geometry.DV_listLocal[args.dv].shapes[index]
            coef = geometry.FFD.coef
            moved = []
            for global_index, direction in shape.items():
                ijk = [int(v) for v in np.argwhere(local == global_index)[0]]
                moved.append({"global_index": int(global_index), "ijk": ijk,
                              "xyz_m": [float(v) for v in coef[global_index]],
                              "direction": [float(v) for v in direction]})
            # Apply only the DV-induced displacement to the original points:
            # pyGeo's embedding round trip alone moves points by ~1e-12 m, which
            # would otherwise touch every point and the flap file.
            zero = {name: geometry.update(f"{name}Profile")[:, :2].copy() for name in ("main", "flap")}
            geometry.setDesignVars(values)
            profiles = {name: raw[name] + (geometry.update(f"{name}Profile")[:, :2] - zero[name])
                        for name in ("main", "flap")}
            funcs = {}
            dvcon.evalFunctions(funcs)
            ratio = {key: np.ravel(funcs[f"{key}"]).astype(float) for key in
                     ("mainThickness", "mainVolume", "flapThickness", "flapVolume")}
            moved_profile = {name: float(np.max(np.linalg.norm(profiles[name] - raw[name], axis=1)))
                             for name in profiles}

            new_metadata = json.loads(json.dumps(metadata))
            reference = new_metadata.setdefault("shape_reference", {})
            for meta_name, key, size, element in (
                ("main_thickness_ratio", "mainThickness", 50, "main"),
                ("main_volume_ratio", "mainVolume", 1, "main"),
                ("flap_thickness_ratio", "flapThickness", 36, "flap"),
                ("flap_volume_ratio", "flapVolume", 1, "flap"),
            ):
                if moved_profile[element] == 0.0:
                    continue  # element untouched: its cumulative ratios stay byte-identical
                previous = np.ravel(np.asarray(reference.get(meta_name, np.ones(size)), dtype=float))
                if previous.size == 1:
                    previous = np.full(size, float(previous[0]))
                if previous.size != size or ratio[key].size != size:
                    raise SystemExit(f"Cannot update {meta_name}: expected {size} values")
                reference[meta_name] = (previous * ratio[key]).tolist()
            record = {
                "kind": "single_control_point_ffd_perturbation",
                "design_variable": args.dv, "index": int(index), "delta_m": float(delta),
                "moved_control_points": moved,
                "base_digests": digests(base),
                "created_utc": datetime.now(timezone.utc).isoformat(),
            }
            new_metadata["controlled_perturbation"] = record
            new_metadata.setdefault("optimization_lineage", []).append(
                {"history": None, "exported_utc": record["created_utc"],
                 "controlled_perturbation": f"{args.dv}[{index}]={delta:+.6g} m"})

            out = out_root / candidate_name(args.dv, index, delta)
            (out / "cad").mkdir(parents=True, exist_ok=True)
            for name in ("main", "flap"):
                if moved_profile[name] == 0.0:
                    shutil.copy2(base / "cad" / f"{name}.dat", out / "cad" / f"{name}.dat")
                else:
                    with (out / "cad" / f"{name}.dat").open("w", encoding="utf-8") as stream:
                        stream.write(headers[name] + "\n")
                        np.savetxt(stream, profiles[name], fmt="%.12e")
            (out / "cad" / "geometry.json").write_text(json.dumps(new_metadata, indent=2) + "\n", encoding="utf-8")
            deformation = {**record, "max_profile_displacement_m": moved_profile,
                           "local_ratios": {k: v.tolist() for k, v in ratio.items()}}
            (out / "deformation.json").write_text(json.dumps(deformation, indent=2) + "\n", encoding="utf-8")
            summary.append({"candidate": out.name, "max_profile_displacement_m": moved_profile,
                            "main_volume_ratio": float(ratio["mainVolume"][0]),
                            "main_thickness_ratio_range": [float(ratio["mainThickness"].min()),
                                                           float(ratio["mainThickness"].max())],
                            "moved_ijk": [m["ijk"] for m in moved]})
    print(json.dumps(summary, indent=2))


# -------------------------------------------------------------------- package
def adjoint_gradient(log_path: Path, dv: str) -> np.ndarray:
    """Parse ``('high_lift.aero_post.CL', dv): array([[...]])`` from an adjoint log."""
    text = log_path.read_text(encoding="utf-8", errors="replace")
    match = re.search(r"\('high_lift\.aero_post\.CL', '" + re.escape(dv) + r"'\): array\((\[\[.*?\]\])\)",
                      text, re.S)
    if match is None:
        raise SystemExit(f"No CL gradient for {dv} in {log_path}")
    return np.ravel(np.asarray(ast.literal_eval(re.sub(r"\s+", " ", match.group(1))), dtype=float))


def canonicalise(raw_cad: Path, work: Path) -> bool:
    """Run the validation mesher's geometry step on *raw_cad* in *work*.

    Returns whether a second pass leaves every file unchanged (fixed point).
    A non-fixed-point CAD (e.g. trailing-edge regularisation re-triggered)
    would be modified again by the validation mesher, so it is not packaged.
    """
    shutil.rmtree(work, ignore_errors=True)
    for sub in ("cad", "FFD", "constant"):
        (work / sub).mkdir(parents=True)
    shutil.copy2(ROOT / "cad" / "generate_geometry.py", work / "cad")
    for name in ("main.dat", "flap.dat", "geometry.json"):
        shutil.copy2(raw_cad / name, work / "cad" / name)
    run = [sys.executable, "cad/generate_geometry.py", "--preserve-profiles"]
    subprocess.run(run, cwd=work, check=True, stdout=subprocess.DEVNULL)
    first = digests(work)
    subprocess.run(run, cwd=work, check=True, stdout=subprocess.DEVNULL)
    return digests(work) == first


def regularity(case: Path, reference: Path, output: Path, max_turn: float, max_ratio: float) -> dict:
    command = [sys.executable, str(ROOT / "post" / "check_profile_regularity.py"),
               "--main", str(case / "cad" / "main.dat"), "--flap", str(case / "cad" / "flap.dat"),
               "--max-turn-deg", str(max_turn),
               "--reference-main", str(reference / "main.dat"), "--reference-flap", str(reference / "flap.dat"),
               "--max-curvature-variation-ratio", str(max_ratio), "--output", str(output)]
    status = subprocess.run(command, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True).returncode
    report = json.loads(output.read_text(encoding="utf-8")) if output.is_file() else {}
    elements = report.get("elements", {})
    return {"exit_status": status, "passed": status == 0 and report.get("satisfied") is True,
            "max_turn_deg": {name: item.get("max_turn_deg") for name, item in elements.items()},
            "curvature_variation_ratio": {
                f"{name}.{surface}": values.get("curvature_variation_ratio")
                for name, item in elements.items()
                for surface, values in item.get("fairness", {}).get("surfaces", {}).items()},
            "report": report}


def package(args):
    raw_root = args.raw_dir.resolve()
    base = args.base_dir.resolve()
    reference = args.reference_dir.resolve()
    gradient = adjoint_gradient(args.adjoint_log, args.dv)
    base_digests = digests(base)
    with tempfile.TemporaryDirectory() as scratch:
        scratch = Path(scratch)
        if not canonicalise(base / "cad", scratch / "base") or digests(scratch / "base") != base_digests:
            raise SystemExit("The checkpoint CAD/FFD is not a fixed point of generate_geometry.py")
        base_regularity = regularity(base, reference, scratch / "base_regularity.json",
                                     args.max_turn_deg, args.max_curvature_ratio)
        rows = []
        for raw in sorted(p for p in raw_root.iterdir() if (p / "deformation.json").is_file()):
            deformation = json.loads((raw / "deformation.json").read_text(encoding="utf-8"))
            if deformation["base_digests"] != base_digests:
                raise SystemExit(f"{raw.name} was deformed from a different base")
            work = scratch / raw.name
            fixed_point = canonicalise(raw / "cad", work)
            check = regularity(work, reference, work / "profile_regularity.json",
                               args.max_turn_deg, args.max_curvature_ratio)
            index, delta = int(deformation["index"]), float(deformation["delta_m"])
            rows.append({"candidate": raw.name, "index": index, "delta_m": delta, "check": check,
                         "geometry_fixed_point": fixed_point,
                         "moved_ijk": [m["ijk"] for m in deformation["moved_control_points"]],
                         "gradient_dCL_per_m": float(gradient[index]),
                         "predicted_delta_cl": float(gradient[index] * delta),
                         "regularity_passed": check["passed"], "regularity": check["report"],
                         "ffd_changed": sha256(work / "FFD/twoElementFFD.xyz") != base_digests["FFD/twoElementFFD.xyz"],
                         "max_profile_displacement_m": deformation["max_profile_displacement_m"],
                         "_work": work, "_raw": raw})
        if args.screen_output:
            screen = [{k: v for k, v in row.items() if not k.startswith("_") and k not in ("regularity", "check")}
                      | {"max_turn_deg": row["check"]["max_turn_deg"],
                         "curvature_variation_ratio": row["check"]["curvature_variation_ratio"]}
                      for row in rows]
            screen.insert(0, {"candidate": "base", "regularity_passed": base_regularity["passed"],
                              "max_turn_deg": base_regularity["max_turn_deg"],
                              "curvature_variation_ratio": base_regularity["curvature_variation_ratio"]})
            args.screen_output.write_text(json.dumps(screen, indent=2) + "\n", encoding="utf-8")
        for spec in args.emit or []:
            label, name = spec.split("=", 1)
            row = next((r for r in rows if r["candidate"] == name), None)
            if row is None:
                raise SystemExit(f"Unknown candidate {name}")
            if not row["regularity_passed"]:
                raise SystemExit(f"{name} fails profile regularity/fairness; refusing to package it")
            if not row["geometry_fixed_point"]:
                raise SystemExit(f"{name} is changed again by generate_geometry.py; refusing to package it")
            out = args.package_root.resolve() / label
            if out.exists():
                raise SystemExit(f"Package already exists: {out}")
            for sub in ("cad", "FFD"):
                (out / sub).mkdir(parents=True)
            for name_ in CASE_FILES:
                shutil.copy2(row["_work"] / name_, out / name_)
            shutil.copy2(row["_work"] / "profile_regularity.json", out / "profile_regularity.json")
            shutil.copy2(row["_raw"] / "deformation.json", out / "deformation.json")
            record = {
                "schema_version": 1, "label": label, "candidate": name,
                "kind": "single_control_point_ffd_perturbation",
                "design_variable": args.dv, "index": row["index"], "delta_m": row["delta_m"],
                "moved_ffd_control_points_ijk": row["moved_ijk"],
                "max_profile_displacement_m": row["max_profile_displacement_m"],
                "ffd_lattice_changed": row["ffd_changed"],
                "base": {"source": str(args.base_dir), "digests": base_digests,
                         "checkpoint_record": "logs/analysis/snappy_control_20261005/restart_checkpoint.json",
                         "validated_cl": args.base_cl},
                "perturbed_digests": digests(out),
                "apply_to": ["<case>/cad + <case>/FFD", "<run>/<latest NN_joint>/base/{cad,FFD}"],
                "adjoint_prediction": {
                    "source_log": str(args.adjoint_log), "source_log_sha256": sha256(args.adjoint_log),
                    "objective": "high_lift.aero_post.CL", "units": "dCL per metre of the design variable",
                    "gradient_component": row["gradient_dCL_per_m"],
                    "predicted_delta_cl": row["predicted_delta_cl"],
                    "predicted_cl": args.base_cl + row["predicted_delta_cl"],
                    "main_shape_gradient": gradient.tolist(),
                },
                "profile_regularity": {
                    "passed": True, "reference": str(args.reference_dir),
                    "reference_digests": {n: sha256(reference / n) for n in ("main.dat", "flap.dat")},
                    "max_turn_deg_limit": args.max_turn_deg, "max_curvature_ratio_limit": args.max_curvature_ratio,
                    "max_turn_deg": row["check"]["max_turn_deg"],
                    "curvature_variation_ratio": row["check"]["curvature_variation_ratio"],
                    "base_curvature_variation_ratio": base_regularity["curvature_variation_ratio"],
                },
                "canonicalised_by": "cad/generate_geometry.py --preserve-profiles (fixed point verified)",
                "created_utc": datetime.now(timezone.utc).isoformat(),
            }
            (out / "perturbation.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
            print(json.dumps({k: record[k] for k in ("label", "candidate", "delta_m", "perturbed_digests")}
                             | {"predicted_delta_cl": row["predicted_delta_cl"]}, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    d = sub.add_parser("deform", help="apply DV perturbations with pyGeo (solver image)")
    d.add_argument("--base-dir", type=Path, required=True, help="directory with cad/ and FFD/")
    d.add_argument("--output-dir", type=Path, required=True)
    d.add_argument("--dv", default="mainShape", choices=("mainShape", "flapShape"))
    d.add_argument("--index", type=int, action="append", required=True)
    d.add_argument("--delta-m", type=float, action="append", required=True)
    p = sub.add_parser("package", help="canonicalise, check fairness and write packages (host)")
    p.add_argument("--raw-dir", type=Path, required=True, help="output directory of the deform step")
    p.add_argument("--base-dir", type=Path, required=True)
    p.add_argument("--reference-dir", type=Path, default=ROOT / "reference" / "analytic_cad")
    p.add_argument("--adjoint-log", type=Path, required=True)
    p.add_argument("--base-cl", type=float, required=True)
    p.add_argument("--dv", default="mainShape")
    p.add_argument("--max-turn-deg", type=float, default=5.0)
    p.add_argument("--max-curvature-ratio", type=float, default=3.5)
    p.add_argument("--screen-output", type=Path)
    p.add_argument("--package-root", type=Path, default=ROOT / "perturbations")
    p.add_argument("--emit", action="append", metavar="LABEL=CANDIDATE")
    args = parser.parse_args()
    deform(args) if args.command == "deform" else package(args)


if __name__ == "__main__":
    main()
