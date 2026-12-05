#!/usr/bin/env python3
"""Check that a seeded continuation case describes one restartable state.

``./launch.sh joint-remesh-continue`` (``JOINT_START_MODE=current``) recaptures
the primary high-lift state from the root ``constant/polyMesh`` and ``0/`` at
the ``cad/geometry.json`` angle and compares it with ``logs/validated_result.json``.
Robust validation later reuses that report's ``selected_candidate_dir`` as the
baseline cache. This checker proves, before any Docker launch, that the root
mesh/fields, root CAD/FFD, the report and its candidate directory are all the
same explicitly recorded checkpoint, that cumulative thickness/volume metadata
is carried by the CAD, and that cumulative fairness is measured against the
immutable analytic reference. The record, the report and the active mesh must
all name the continuation's mesh backend (``--mesh-backend``: snappy by
default, or mantle). It never launches a solve.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from datetime import datetime, timezone
from pathlib import Path

from validate_primary_capture import field_angle_deg, load_json
from validation_recovery import content_digest
import flow_model

ROOT = Path(__file__).resolve().parents[1]
FAIRNESS_ROOT = "reference/analytic_cad"
CASE_DEFINITION = ("cad/main.dat", "cad/flap.dat", "cad/geometry.json", "FFD/twoElementFFD.xyz")
SHAPE_REFERENCE_SIZES = {"main_thickness_ratio": 50, "flap_thickness_ratio": 36,
                         "main_volume_ratio": 1, "flap_volume_ratio": 1}
ANGLE_TOLERANCE_DEG = 1.0e-9
CL_TOLERANCE = 1.0e-12
RATIO_TOLERANCE = 1.0e-9
CONTINUATION_BACKENDS = ("snappy", "mantle")


def sha256(path):
    path = Path(path)
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None


def relative_inside(root, value):
    """Resolve a recorded relative path, refusing absolute or escaping paths."""
    relative = Path(value)
    if relative.is_absolute() or ".." in relative.parts:
        raise ValueError(f"Recorded path must be relative and inside the case: {value}")
    return Path(root) / relative


def check(passed, **detail):
    return {"passed": bool(passed), **detail}


def curvature_ratios(report):
    """Flatten ``check_profile_regularity`` output to {element.surface: ratio}."""
    ratios = {}
    for element, metrics in report["elements"].items():
        for surface, values in metrics["fairness"]["surfaces"].items():
            ratios[f"{element}.{surface}"] = values.get("curvature_variation_ratio")
    return ratios


def check_shape_reference(geometry, handoff_geometry=None):
    reference = geometry.get("shape_reference") or {}
    sizes, finite, deviation = {}, True, 0.0
    ranges = {}
    for name, size in SHAPE_REFERENCE_SIZES.items():
        values = reference.get(name)
        values = values if isinstance(values, list) else []
        sizes[name] = len(values)
        good = [float(v) for v in values if isinstance(v, (int, float)) and math.isfinite(v) and v > 0]
        finite = finite and len(good) == len(values) == size
        if good:
            deviation = max(deviation, max(abs(v - 1.0) for v in good))
            ranges[name] = [min(good), max(good)]
    lineage = geometry.get("optimization_lineage") or []
    same_as_handoff = None
    if handoff_geometry is not None:
        same_as_handoff = (handoff_geometry.get("shape_reference") == reference
                           and handoff_geometry.get("optimization_lineage") == lineage)
    carried = finite and deviation > 1.0e-6 and len(lineage) > 0 and same_as_handoff is not False
    return check(carried, sizes=sizes, expected_sizes=SHAPE_REFERENCE_SIZES, ranges=ranges,
                 max_abs_deviation_from_one=deviation, lineage_entries=len(lineage),
                 lineage_last_cl=(lineage[-1].get("lift_coefficient") if lineage else None),
                 identical_to_handoff_latest_snappy=same_as_handoff,
                 note="cumulative thickness/volume ratios relative to the analytic CAD; "
                      "all-ones or an empty lineage would mean a silent reset")


def check_fairness_reference(case_dir, fairness_root, lineage_reference=None):
    case_dir = Path(case_dir)
    expected = (case_dir / FAIRNESS_ROOT).resolve()
    configured = Path(fairness_root)
    resolved = (configured if configured.is_absolute() else case_dir / configured).resolve()
    detail = {"configured": str(fairness_root), "resolved": str(resolved), "expected": str(expected)}
    meta_path = expected / "reference.json"
    try:
        meta = json.loads(meta_path.read_text())
    except (OSError, json.JSONDecodeError):
        return check(False, **detail, reason="reference.json is missing or unreadable")
    hashes = {name: sha256(expected / f"{name}.dat") for name in ("main", "flap")}
    recorded = {name: meta.get(f"{name}_sha256") for name in ("main", "flap")}
    detail.update(kind=meta.get("kind"), sha256=hashes, recorded_sha256=recorded)
    matches_lineage = None
    if lineage_reference is not None:
        lineage_reference = Path(lineage_reference)
        matches_lineage = all(sha256(lineage_reference / f"{n}.dat") == hashes[n] for n in hashes)
        detail.update(lineage_reference=str(lineage_reference),
                      identical_to_lineage_reference=matches_lineage)
    passed = (resolved == expected and meta.get("kind") == "analytic_cumulative_fairness_reference"
              and all(hashes.values()) and hashes == recorded and matches_lineage is not False)
    return check(passed, **detail)


def check_cumulative_curvature(case_dir, candidate_dir, reference_dir, limit):
    """Recompute curvature-variation ratios of the seeded CAD vs the analytic reference."""
    from check_profile_regularity import analyze

    case_dir, candidate_dir, reference_dir = map(Path, (case_dir, candidate_dir, reference_dir))
    current = analyze(case_dir / "cad/main.dat", case_dir / "cad/flap.dat", 5.0, 0.02,
                      reference_dir / "main.dat", reference_dir / "flap.dat", limit, 0.05, 7)
    ratios = curvature_ratios(current)
    try:
        archived = curvature_ratios(json.loads((candidate_dir / "profile_regularity.json").read_text()))
    except (OSError, KeyError, json.JSONDecodeError):
        archived = {}
    agree = bool(archived) and set(archived) == set(ratios) and all(
        archived[k] is not None and abs(ratios[k] - archived[k]) <= RATIO_TOLERANCE * max(1.0, abs(archived[k]))
        for k in ratios)
    not_reset = any(abs(value - 1.0) > 1.0e-6 for value in ratios.values())
    return check(agree and not_reset and current["satisfied"], ratios=ratios, archived_ratios=archived,
                 matches_archived_validation=agree, cumulative_not_reset=not_reset,
                 max_ratio=max(ratios.values()), limit_ratio=limit, satisfied=current["satisfied"])


def seed_flow_model(record):
    """Flow model of a seed record: explicit ``flow_model``, else inferred (T present -> compressible)."""
    model = record.get("flow_model")
    if model:
        return model
    return "compressible" if "T" in record.get("primary_fields", {}) else "incompressible"


def check_continuation_seed(case_dir, record, seed_source_root, fairness_root,
                            handoff_candidate=None, lineage_reference=None, curvature_limit=3.5,
                            mesh_backend="snappy"):
    if mesh_backend not in CONTINUATION_BACKENDS:
        raise ValueError(f"continuation mesh backend must be one of {CONTINUATION_BACKENDS}: {mesh_backend}")
    case_dir = Path(case_dir)
    source_root = Path(seed_source_root)
    checks = {}
    selected_rel = record.get("selected_validation_report", "")
    candidate_rel = record.get("candidate_directory", "")
    try:
        selected = relative_inside(case_dir, selected_rel)
        candidate = relative_inside(case_dir, candidate_rel)
        source_selected = relative_inside(source_root, selected_rel)
        source_validation_dir = source_selected.parent
    except ValueError as error:
        return {"consistent": False, "checks": {"record_paths": check(False, reason=str(error))}}

    checks["record"] = check(
        record.get("restartable") is True and record.get("mesh_backend") == mesh_backend
        and record.get("fairness_reference") == FAIRNESS_ROOT and bool(record.get("mesh_digest"))
        and set(record.get("primary_fields", {})) >= set(flow_model.seed_fields(seed_flow_model(record))),
        restartable=record.get("restartable"), mesh_backend=record.get("mesh_backend"),
        flow_model=seed_flow_model(record),
        fairness_reference=record.get("fairness_reference"), validated_cl=record.get("validated_cl"),
        aoa_deg=record.get("aoa_deg"))

    result_path = case_dir / "logs/validated_result.json"
    result_hash = sha256(result_path)
    checks["validated_result_is_selected_report"] = check(
        result_hash is not None and result_hash == sha256(selected) == sha256(source_selected),
        validated_result_sha256=result_hash, selected_report=selected_rel,
        selected_report_sha256=sha256(selected), source_report_sha256=sha256(source_selected))
    try:
        report = json.loads(result_path.read_text())
    except (OSError, json.JSONDecodeError):
        report = {}
    strict = report.get("strict_residual") or {}
    checks["report_restartable"] = check(
        all(report.get(k) is True for k in ("validated", "restartable", "adjoint_succeeded", "strict_converged"))
        and report.get("validation_tier") == "full" and report.get("mesh_backend") == mesh_backend
        and report.get("adjoint_scope") == record.get("adjoint_scope"),
        **{k: report.get(k) for k in ("validated", "restartable", "adjoint_succeeded", "strict_converged",
                                      "validation_tier", "mesh_backend", "adjoint_scope", "baseline_only")})
    try:
        validated_cl, strict_cl = float(report["validated_cl"]), float(strict["CL"])
        cl_ok = (abs(validated_cl - float(record["validated_cl"])) <= CL_TOLERANCE
                 and abs(strict_cl - validated_cl) <= CL_TOLERANCE)
    except (KeyError, TypeError, ValueError):
        validated_cl = strict_cl = None
        cl_ok = False
    checks["report_cl_matches_record"] = check(
        cl_ok and strict.get("field_scenario") == "high_lift",
        validated_cl=validated_cl, strict_cl=strict_cl, record_cl=record.get("validated_cl"),
        field_scenario=strict.get("field_scenario"))

    selected_dir = report.get("selected_candidate_dir")
    checks["report_candidate_dir"] = check(
        selected_dir == candidate_rel and candidate.is_dir(),
        selected_candidate_dir=selected_dir, record_candidate_directory=candidate_rel,
        exists_in_case=candidate.is_dir())
    copy_digest = content_digest(selected.parent)
    checks["validation_stage_copy_identical"] = check(
        copy_digest is not None and copy_digest == content_digest(source_validation_dir),
        copied=str(selected.parent.relative_to(case_dir)), digest=copy_digest,
        source=str(source_validation_dir))

    root_mesh = content_digest(case_dir / "constant/polyMesh")
    provenance = report.get("mesh_provenance") or {}
    checks["root_mesh"] = check(
        root_mesh is not None and root_mesh == record.get("mesh_digest")
        == content_digest(candidate / "case_state/polyMesh") == provenance.get("mesh_digest"),
        root_digest=root_mesh, record_digest=record.get("mesh_digest"),
        report_provenance_digest=provenance.get("mesh_digest"))
    field_mismatch = []
    for name, entry in sorted(record.get("primary_fields", {}).items()):
        actual = case_dir / "0" / Path(entry["path"]).name
        if sha256(actual) != entry["sha256"] or actual.stat().st_size != entry["bytes"]:
            field_mismatch.append(name)
    root_fields = content_digest(case_dir / "0")
    checks["root_fields"] = check(
        not field_mismatch and root_fields == content_digest(candidate / "case_state/0"),
        mismatched_fields=field_mismatch, root_digest=root_fields)

    definition = {}
    for relative in CASE_DEFINITION:
        hashes = {"root": sha256(case_dir / relative), "candidate": sha256(candidate / relative)}
        if handoff_candidate is not None:
            hashes["handoff_latest_snappy"] = sha256(Path(handoff_candidate) / relative)
        definition[relative] = hashes
    checks["cad_ffd"] = check(all(h["root"] and len(set(h.values())) == 1 for h in definition.values()),
                              sha256=definition)

    try:
        geometry = json.loads((case_dir / "cad/geometry.json").read_text())
        cad_aoa = float(geometry["operating_aoa_deg"])
    except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError):
        geometry, cad_aoa = {}, None
    capture = load_json(result_path) if report else {}
    angles = {"cad_operating_aoa_deg": cad_aoa, "report_aoa_deg": capture.get("aoa_deg"),
              "record_aoa_deg": record.get("aoa_deg")}
    try:
        values = [float(v) for v in angles.values()]
        aoa_ok = max(values) - min(values) <= ANGLE_TOLERANCE_DEG
    except (TypeError, ValueError):
        aoa_ok = False
    checks["operating_angle"] = check(aoa_ok, **angles, tolerance_deg=ANGLE_TOLERANCE_DEG)

    seed_u = case_dir / "0/U.gz"
    seed_u = seed_u if seed_u.is_file() else case_dir / "0/U"
    try:
        seed_angle = field_angle_deg(seed_u)
    except (OSError, ValueError):
        seed_angle = None
    same_angle = seed_angle is not None and cad_aoa is not None and abs(seed_angle - cad_aoa) <= 1.0e-3
    checks["capture_expectation"] = check(
        capture.get("CL") is not None and capture.get("aoa_deg") is not None,
        expected_cl=capture.get("CL"), expected_aoa_deg=capture.get("aoa_deg"),
        seed_inlet_angle_deg=seed_angle, capture_is_same_angle_solve=same_angle,
        note="informational: the continuation's first solve recaptures this state; "
             "an angle-change classification only forces a residual stop")

    handoff_geometry = None
    if handoff_candidate is not None:
        try:
            handoff_geometry = json.loads((Path(handoff_candidate) / "cad/geometry.json").read_text())
        except (OSError, json.JSONDecodeError):
            handoff_geometry = {}
    checks["cumulative_shape_metadata"] = check_shape_reference(geometry, handoff_geometry)
    checks["fairness_reference"] = check_fairness_reference(case_dir, fairness_root, lineage_reference)
    try:
        checks["cumulative_curvature"] = check_cumulative_curvature(
            case_dir, candidate, case_dir / FAIRNESS_ROOT, curvature_limit)
    except (OSError, ValueError) as error:
        checks["cumulative_curvature"] = check(False, reason=str(error))

    backend_file = case_dir / "logs/active_mesh_backend.txt"
    checks["active_mesh_backend"] = check(
        backend_file.is_file() and backend_file.read_text().strip() == mesh_backend,
        value=backend_file.read_text().strip() if backend_file.is_file() else None)

    failed = sorted(name for name, item in checks.items() if not item["passed"])
    return {"schema_version": 1, "checked_at": datetime.now(timezone.utc).isoformat(),
            "case_dir": str(case_dir), "seed_source_root": str(source_root),
            "consistent": not failed, "failed_checks": failed, "checks": checks,
            "simulation_launched": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case-dir", type=Path, default=ROOT)
    parser.add_argument("--record", type=Path, required=True, help="restart_checkpoint.json of the seed")
    parser.add_argument("--seed-source-root", type=Path,
                        help="snapshot holding the seed (default: the record's remote_directory)")
    parser.add_argument("--fairness-root", default=os.environ.get("PROFILE_FAIRNESS_ROOT_DIR", ""),
                        help="configured PROFILE_FAIRNESS_ROOT_DIR (default: from the environment)")
    parser.add_argument("--handoff-candidate", type=Path,
                        default=ROOT / "handoff/restart/latest_snappy/candidate")
    parser.add_argument("--lineage-reference", type=Path,
                        help="fairness reference archived by the restored lineage (00_initial/fairness_reference/cad)")
    parser.add_argument("--curvature-limit", type=float,
                        default=float(os.environ.get("PROFILE_MAX_CURVATURE_VARIATION_RATIO", 3.5)))
    parser.add_argument("--mesh-backend", choices=CONTINUATION_BACKENDS, default="snappy",
                        help="mesh backend the seed and the continuation use (default snappy)")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    record = json.loads(args.record.read_text())
    source_root = args.seed_source_root or Path(record["remote_directory"])
    report = check_continuation_seed(args.case_dir, record, source_root, args.fairness_root,
                                     args.handoff_candidate, args.lineage_reference, args.curvature_limit,
                                     args.mesh_backend)
    text = json.dumps(report, indent=2) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text)
    print(text, end="")
    raise SystemExit(0 if report["consistent"] else 1)


if __name__ == "__main__":
    main()
