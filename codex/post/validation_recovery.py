#!/usr/bin/env python3
"""Plan fresh-mesh recovery from validated rather than transient baselines."""

from __future__ import annotations

import json
import hashlib
import math
import os
import re
import sys
from pathlib import Path

from topology import identity as model_identity

MESH_BACKENDS = ("snappy", "body_fitted_full_quad", "mantle")
# Backends whose validation is bound to the exact archived mesh (a remesh of
# byte-identical CAD reproduces it); the body-fitted cache has its own policy.
EXACT_MESH_BACKENDS = ("snappy", "mantle")
# Refinement-offset control of each backend (MESH_REFINEMENT_LEVEL_OFFSET for snappy).
REFINEMENT_OFFSET_VARIABLES = {"mantle": "MANTLE_REFINEMENT_OFFSET"}


def content_digest(path):
    """Hash a file or directory without depending on modification times."""
    path = Path(path)
    value = hashlib.sha256()
    if path.is_file():
        value.update(path.read_bytes())
        return value.hexdigest()
    if not path.is_dir():
        return None
    for item in sorted(candidate for candidate in path.rglob("*") if candidate.is_file()):
        value.update(str(item.relative_to(path)).encode())
        value.update(item.read_bytes())
    return value.hexdigest()


def cached_mesh_provenance(source_dir, use_record=True):
    """Identify the cached mesh from generated evidence, never requested policy.

    New records bind the backend to the archived mesh digest. Legacy checkpoints
    need actual mesher commands or a valid two-O-grid/full-quad summary. A
    Mantle mesh is proven by the marker line that mesh/mantle/mesh_mantle.py
    writes to mesh.log. A conflicting or stale record fails closed.
    """
    source = Path(source_dir)
    evidence = set()
    details = []
    try:
        log = (source / "mesh.log").read_text(encoding="utf-8")
    except OSError:
        log = ""
    if re.search(r"^Exec\s*:\s*snappyHexMesh\b", log, re.MULTILINE):
        evidence.add("snappy")
        details.append("mesh.log: snappyHexMesh")
    if re.search(r"^Mantle\s*:\s*sfhm2d_v7\b", log, re.MULTILINE):
        evidence.add("mantle")
        details.append("mesh.log: Mantle sfhm2d_v7")
    gmsh_command = bool(re.search(r"^Exec\s*:\s*gmshToFoam\b", log, re.MULTILINE))
    try:
        summary = json.loads((source / "mesh_artifacts/mesh_summary.json").read_text())
        topology = summary.get("body_fitted_topology") or {}
        elements = summary.get("gmsh_elements") or {}
        body_summary = bool(
            summary.get("valid") is True
            and topology.get("generator") == "two_continuous_body_fitted_ogrids_v1"
            and topology.get("structured_zones") == 2
            and topology.get("conformal_outer_core_interface") is True
            and topology.get("outer_core") == "unstructured_quadrilateral"
            and int(elements.get("volume_cells", 0)) > 0
            and elements.get("volume_cells") == elements.get("hexahedron")
        )
    except (OSError, ValueError, TypeError, AttributeError):
        body_summary = False
    if body_summary:
        evidence.add("body_fitted_full_quad")
        details.append("mesh_summary.json: valid two O-grids with all-hex cells")
    if gmsh_command and not body_summary:
        return {"mesh_backend": None, "reason": "Gmsh cache lacks full-quad topology proof"}
    record_path = source / "mesh_provenance.json"
    if use_record and record_path.exists():
        try:
            record = json.loads(record_path.read_text())
            backend = record["mesh_backend"]
            if (record.get("schema_version") != 1
                or backend not in MESH_BACKENDS
                or record["mesh_digest"] != content_digest(source / "case_state/polyMesh")
                or not record["mesh_digest"]):
                raise ValueError("stale mesh provenance")
        except (OSError, ValueError, TypeError, KeyError):
            return {"mesh_backend": None, "reason": "invalid or stale mesh provenance record"}
        evidence.add(backend)
        details.append("mesh_provenance.json: archived mesh digest matches")
    if len(evidence) != 1:
        return {"mesh_backend": None, "reason": "conflicting mesh evidence" if evidence else "unknown cached mesh backend"}
    return {"mesh_backend": evidence.pop(), "evidence": details, "reason": "proven cached mesh backend"}


def mesh_refinement_offset(source_dir):
    """Snappy refinement-level offset that generated a candidate's mesh.

    Candidates archive the mesher's ``mesh_refinement.json``. Earlier
    candidates have none and were meshed from the unchanged template (0).
    """
    source = Path(source_dir)
    try:
        return int(json.loads((source / "mesh_refinement.json").read_text())["mesh_refinement_level_offset"])
    except FileNotFoundError:
        pass
    except (OSError, KeyError, TypeError, ValueError):
        return None
    try:
        return int(json.loads((source / "mesh_provenance.json").read_text()).get("mesh_refinement_level_offset", 0))
    except FileNotFoundError:
        return 0
    except (OSError, AttributeError, TypeError, ValueError):
        return None


def record_mesh_provenance(source_dir, expected_backend):
    source = Path(source_dir)
    provenance = cached_mesh_provenance(source, use_record=False)
    digest = content_digest(source / "case_state/polyMesh")
    if provenance["mesh_backend"] != expected_backend or digest is None:
        raise ValueError("Archived mesh does not prove the requested backend: " + str(provenance))
    record = {"schema_version": 1, **provenance, "mesh_digest": digest,
              "mesh_refinement_level_offset": mesh_refinement_offset(source)}
    (source / "mesh_provenance.json").write_text(json.dumps(record, indent=2) + "\n")
    return record


def baseline_cache_decision(
    source_dir,
    base_dir,
    active_mesh,
    baseline_path,
    cl_tolerance,
    mesh_backend,
    refinement_offset=None,
    target_identity=None,
    active_case_dir=None,
):
    """Decide whether a previously validated baseline is authoritative.

    ``target_identity`` (a ``topology.identity.collect_model_identity`` result)
    or ``active_case_dir`` switches on acceptance-certificate qualification: a
    usable *seed* (fields and mesh) is then distinguished from an *acceptance
    certificate*, and the cache is eligible only if the certificate still
    matches CAD/FFD, mesh, effective recipe, solver image, flow settings,
    acceptance policy and reference. Without either argument the decision and
    its keys are unchanged (legacy behaviour).

    ``refinement_offset`` is the active ``MESH_REFINEMENT_LEVEL_OFFSET``
    (``MANTLE_REFINEMENT_OFFSET`` for Mantle; environment when omitted). A cache meshed at another refinement level
    is never reused, even with byte-identical CAD/FFD.

    A snappy exploration result and a body-fitted validation result are not
    expected to have identical lift.  If the CAD and FFD are byte-identical,
    a prior body-fitted strict/adjoint state is the authoritative validation
    baseline; the cross-mesh lift delta remains a diagnostic, not a veto.
    """
    source = Path(source_dir)
    base = Path(base_dir)
    active_mesh = Path(active_mesh)
    baseline_path = Path(baseline_path)
    tolerance = float(cl_tolerance)
    if not math.isfinite(tolerance) or tolerance <= 0.0:
        raise ValueError("Baseline CL tolerance must be finite and positive")

    decision = {
        "eligible": False,
        "mesh_backend": str(mesh_backend),
        "cl_tolerance": tolerance,
        "reason": "unreadable cache metadata",
    }
    try:
        report = json.loads((source / "validation.json").read_text(encoding="utf-8"))
        baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
        validated_cl = float(report["validated_cl"])
        exploration_cl = float(baseline["CL"])
    except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError):
        return decision

    cl_finite = math.isfinite(validated_cl) and math.isfinite(exploration_cl)
    cl_delta = abs(validated_cl - exploration_cl) if cl_finite else None
    cl_matches = bool(cl_finite and cl_delta <= tolerance)
    relative_files = (
        "cad/main.dat",
        "cad/flap.dat",
        "cad/geometry.json",
        "FFD/twoElementFFD.xyz",
    )
    geometry_matches = all(
        content_digest(source / relative) is not None
        and content_digest(source / relative) == content_digest(base / relative)
        for relative in relative_files
    )
    required_state = all(
        (source / required).exists()
        for required in (
            "case_state/polyMesh",
            "case_state/0",
            "profile_regularity.json",
            "validation.json",
        )
    )
    active_mesh_matches = (
        content_digest(source / "case_state/polyMesh") is not None
        and content_digest(source / "case_state/polyMesh")
        == content_digest(active_mesh)
    )
    provenance = cached_mesh_provenance(source)
    backend_matches = provenance["mesh_backend"] == mesh_backend
    if refinement_offset is None:
        variable = REFINEMENT_OFFSET_VARIABLES.get(str(mesh_backend), "MESH_REFINEMENT_LEVEL_OFFSET")
        refinement_offset = os.environ.get(variable, "0") or "0"
    active_offset = int(refinement_offset)
    cached_offset = mesh_refinement_offset(source)
    refinement_matches = cached_offset == active_offset
    authoritative_body_cache = bool(
        backend_matches and mesh_backend == "body_fitted_full_quad"
    )
    prior_validation_usable = bool(
        report.get("restartable", False)
        and report.get("adjoint_succeeded", False)
        and cl_finite
        and required_state
    )
    compatible_mesh_policy = bool(
        authoritative_body_cache or (active_mesh_matches and cl_matches)
    )
    eligible = bool(
        prior_validation_usable and geometry_matches and backend_matches
        and compatible_mesh_policy and refinement_matches
    )
    if eligible and authoritative_body_cache and not cl_matches:
        reason = "authoritative body-fitted state for byte-identical CAD/FFD"
    elif eligible:
        reason = "matching validated state, geometry, mesh, and lift"
    elif not backend_matches:
        reason = "cached mesh backend is unknown or differs from target validation backend"
    elif not refinement_matches:
        reason = "cached mesh refinement offset differs from MESH_REFINEMENT_LEVEL_OFFSET"
    elif not geometry_matches:
        reason = "CAD or FFD differs from cached validation"
    elif not prior_validation_usable:
        reason = "cached strict/adjoint state is incomplete"
    elif not compatible_mesh_policy:
        reason = "mesh or lift is incompatible with the cache policy"
    else:
        reason = "cache policy rejected the baseline"
    acceptance = None
    if target_identity is not None or active_case_dir is not None:
        acceptance = acceptance_assessment(
            source, base, active_mesh, mesh_backend, active_offset, tolerance, report,
            target_identity, active_case_dir)
        if eligible and not acceptance["certificate"]["valid"]:
            eligible = False
            reason = ("usable seed but the acceptance certificate is " + acceptance["certificate"]["status"]
                      + " (" + "; ".join(acceptance["certificate"]["reasons"]) + "); fresh validation required")
    decision.update(
        {
            "eligible": eligible,
            "reason": reason,
            "validated_cl": validated_cl,
            "exploration_cl": exploration_cl,
            "cross_mesh_cl_delta": cl_delta,
            "cl_within_tolerance": cl_matches,
            "geometry_and_ffd_identical": geometry_matches,
            "active_mesh_identical": active_mesh_matches,
            "authoritative_body_cache": authoritative_body_cache,
            "prior_validation_usable": prior_validation_usable,
            "cached_mesh_backend": provenance["mesh_backend"],
            "backend_matches": backend_matches,
            "mesh_refinement_level_offset": active_offset,
            "cached_mesh_refinement_level_offset": cached_offset,
            "refinement_matches": refinement_matches,
            "mesh_provenance": provenance,
        }
    )
    if acceptance is not None:
        decision["acceptance"] = acceptance
    return decision


def acceptance_assessment(source, base, active_mesh, mesh_backend, active_offset, tolerance, report,
                          target_identity=None, active_case_dir=None):
    """Seed usability and acceptance-certificate validity of a cached validation.

    A seed is an initial field; it never certifies. The certificate is
    compared with the target model: the mesh must match the active mesh for
    snappy and Mantle (a body-fitted cache is authoritative by its own policy);
    unknown or conflicting provenance is rejected. Family labels are diagnostics only.
    """
    identity = model_identity
    certificate, load_error = identity.load_certificate(source / "acceptance_certificate.json")
    seed = identity.seed_decision(source / "case_state", certificate)
    exact_mesh = mesh_backend in EXACT_MESH_BACKENDS
    required = tuple(name for name in identity.REQUIRED_COMPONENTS if exact_mesh or name != "mesh")
    target = target_identity or identity.collect_model_identity(
        active_case_dir, backend=mesh_backend, offset=active_offset, cad_dir=base,
        mesh_dir=active_mesh if exact_mesh else None,
        policy_extra={"primary_capture_cl_tolerance": float(tolerance)})
    cached_mesh = identity.mesh_identity(source / "case_state/polyMesh")
    cached = {"component_sha256": {"cad": identity.cad_identity(source)["sha256"],
                                   "ffd": identity.ffd_identity(source)["sha256"], "mesh": cached_mesh["sha256"]}}
    decision = identity.certificate_decision(certificate, target, source=cached, required=required)
    if load_error:
        decision["reasons"].append(load_error)
    if certificate is not None and decision["status"] != "unsealed":
        body = certificate["body"]
        conflicts = []
        if (body.get("model") or {}).get("backend") != mesh_backend:
            conflicts.append("certificate backend differs from the target backend")
        recorded_cl = (body.get("results") or {}).get("validated_cl")
        if recorded_cl is None or recorded_cl != report.get("validated_cl"):
            conflicts.append("certified validated_cl conflicts with validation.json")
        if conflicts:
            decision["reasons"] += ["conflicting provenance: " + "; ".join(conflicts)]
    decision["valid"] = bool(decision["valid"] and not decision["reasons"])
    if decision["status"] == "valid" and decision["reasons"]:
        decision["status"] = "invalid"
    coloring = identity.coloring_state(active_case_dir, cached_mesh) if active_case_dir is not None else None
    family = None
    try:
        cached_family = identity.family_fingerprint(
            mesh_log=(source / "mesh.log") if (source / "mesh.log").is_file() else None,
            poly_dir=source / "case_state/polyMesh", cad_dir=source / "cad", offset=mesh_refinement_offset(source),
            **_family_backend(mesh_backend))
        active_log = Path(active_case_dir) / "logs/mesh.log" if active_case_dir is not None else None
        active_family = identity.family_fingerprint(
            mesh_log=active_log if active_log is not None and active_log.is_file() else None,
            poly_dir=active_mesh, cad_dir=base / "cad", offset=active_offset, **_family_backend(mesh_backend))
        family = identity.compare_families(cached_family, active_family)
        family["diagnostic_only"] = True
    except (OSError, ValueError, KeyError, TypeError, ImportError) as error:
        family = {"status": "unavailable", "reason": type(error).__name__, "diagnostic_only": True}
    return {
        "policy": "acceptance_certificate_required",
        "qualification": "acceptance_certificate" if decision["valid"] else (
            "seed_only" if seed["usable"] else "none"),
        "seed": seed,
        "certificate": decision,
        "required_components": list(required),
        "target_identity_sha256": target["identity_sha256"],
        "coloring": coloring,
        "family": family,
    }


def validated_base_lift(validation_path, transient_fallback):
    """Return the authoritative restartable base lift when available."""
    try:
        report = json.loads(Path(validation_path).read_text(encoding="utf-8"))
        value = float(report["validated_cl"])
        if report.get("restartable", False) and math.isfinite(value):
            return value
    except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError):
        pass
    value = float(transient_fallback)
    if not math.isfinite(value):
        raise ValueError("Neither validated nor transient baseline lift is finite")
    return value


def needs_alternate_recovery(best_lift, validated_base, required_gain):
    values = tuple(map(float, (best_lift, validated_base, required_gain)))
    if not all(math.isfinite(value) for value in values) or values[2] < 0.0:
        raise ValueError("Recovery comparison values must be finite and gain nonnegative")
    return values[0] < values[1] + values[2]


def profile_fairness_ratios(regularity_report):
    """Flatten finite cumulative fairness ratios from a regularity report."""
    values = {}
    for element, element_report in regularity_report.get("elements", {}).items():
        surfaces = (element_report.get("fairness") or {}).get("surfaces", {})
        for surface, surface_report in surfaces.items():
            value = surface_report.get("curvature_variation_ratio")
            try:
                value = float(value)
            except (TypeError, ValueError):
                continue
            if math.isfinite(value):
                values[f"{element}_{surface}"] = value
    return values


def premesh_rejection_report(regularity_report, iteration, optimizer_cl):
    """Build a validation-compatible record for a rejected CAD candidate."""
    ratios = profile_fairness_ratios(regularity_report)
    turn_failed = any(
        float(report.get("max_turn_deg", 0.0))
        > float(report.get("limit_deg", math.inf))
        for report in regularity_report.get("elements", {}).values()
    )
    fairness_failed = any(
        not bool(surface.get("satisfied", True))
        for element in regularity_report.get("elements", {}).values()
        for surface in (element.get("fairness") or {}).get("surfaces", {}).values()
    )
    reason = (
        "curvature_fairness"
        if fairness_failed
        else ("adjacent_turn" if turn_failed else "profile_regularity")
    )
    try:
        candidate_iteration = int(iteration)
    except (TypeError, ValueError):
        candidate_iteration = str(iteration)
    return {
        "candidate_iteration": candidate_iteration,
        "optimizer_cl": float(optimizer_cl),
        "validated": False,
        "validated_cl": None,
        "restartable": False,
        "rejection_stage": "pre_mesh_profile_regularity",
        "rejection_reason": reason,
        "fairness_ratios": ratios,
        "maximum_fairness_ratio": max(ratios.values(), default=None),
        "profile_regularity": regularity_report,
    }


def fairness_limit_state(
    candidate_dir,
    selected_regularity_path,
    limit,
    boundary_fraction=0.95,
):
    """Detect a cycle whose reproducible optimum lies on the fairness gate."""
    limit = float(limit)
    boundary_fraction = float(boundary_fraction)
    if limit <= 0.0 or not 0.0 < boundary_fraction <= 1.0:
        raise ValueError("Fairness limit and boundary fraction must be positive")
    selected = json.loads(Path(selected_regularity_path).read_text(encoding="utf-8"))
    selected_ratios = profile_fairness_ratios(selected)
    rejected = []
    for report_path in Path(candidate_dir).glob("*/validation.json"):
        try:
            report = json.loads(report_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if report.get("rejection_reason") != "curvature_fairness":
            continue
        rejected.append(
            {
                "candidate": report_path.parent.name,
                "optimizer_cl": report.get("optimizer_cl"),
                "maximum_fairness_ratio": report.get("maximum_fairness_ratio"),
            }
        )
    maximum = max(selected_ratios.values(), default=None)
    near_boundary = maximum is not None and maximum >= boundary_fraction * limit
    return {
        "fairness_limited": bool(near_boundary and rejected),
        "limit": limit,
        "boundary_fraction": boundary_fraction,
        "boundary_threshold": boundary_fraction * limit,
        "selected_ratios": selected_ratios,
        "maximum_selected_ratio": maximum,
        "near_boundary": near_boundary,
        "fairness_rejection_count": len(rejected),
        "fairness_rejections": rejected,
    }


def rank_failed_targets(candidate_dir, validated_base, recovery_count):
    """Choose highest, earliest, and mid-trajectory distinct failed directions."""
    validated_base = float(validated_base)
    recovery_count = int(recovery_count)
    choices = []
    for candidate in Path(candidate_dir).glob("iteration_*"):
        report_path = candidate / "validation.json"
        if not report_path.is_file():
            report_path = candidate / "cold_validation.json"
        if not report_path.is_file():
            continue
        try:
            report = json.loads(report_path.read_text(encoding="utf-8"))
            optimizer_cl = float(report["optimizer_cl"])
            iteration = int(candidate.name.removeprefix("iteration_"))
        except (KeyError, TypeError, ValueError, json.JSONDecodeError):
            continue
        if (
            report.get("restartable", False)
            or report.get("screening_passed", False)
            or not math.isfinite(optimizer_cl)
            or optimizer_cl <= validated_base
        ):
            continue
        choices.append((optimizer_cl, iteration))

    if not choices:
        return []
    choices.sort(reverse=True)
    selected = [choices[0][1]]
    remaining = [item for item in choices if item[1] != selected[0]]
    if remaining and recovery_count:
        selected.append(min(remaining, key=lambda item: item[1])[1])
    if len(selected) <= recovery_count and remaining:
        ranked = [item for item in remaining if item[1] not in selected]
        if ranked:
            selected.append(ranked[len(ranked) // 2][1])
    for _, iteration in choices:
        if len(selected) >= recovery_count + 1:
            break
        if iteration not in selected:
            selected.append(iteration)
    return selected


# -- model identity and acceptance certificates (adaptive topology T04) -------

def _candidate_identity(candidate, case_dir, backend):
    offset = mesh_refinement_offset(candidate)
    try:
        archived = json.loads((candidate / "mesh_refinement.json").read_text())
    except (OSError, ValueError):
        archived = None
    tolerance = float(os.environ.get("PRIMARY_CAPTURE_CL_TOLERANCE", "0.002") or "0.002")
    return model_identity.collect_model_identity(
        case_dir, backend=backend, offset=offset, cad_dir=candidate, mesh_dir=candidate / "case_state/polyMesh",
        archived_recipe=archived, policy_extra={"primary_capture_cl_tolerance": tolerance})


def _family_backend(backend):
    """Family-fingerprint backend argument: only Mantle is named (snappy records stay unchanged)."""
    return {"backend": backend} if backend == "mantle" else {}


def _candidate_family(candidate, offset, backend=None):
    log = candidate / "mesh.log"
    return model_identity.family_fingerprint(
        mesh_log=log if log.is_file() else None, poly_dir=candidate / "case_state/polyMesh",
        cad_dir=candidate / "cad", offset=offset, **_family_backend(backend))


def record_model_identity(candidate_dir, case_dir=".", backend=None):
    """Write ``model_identity.json`` (identity, seed state, family) for an archived primary state.

    The primary-capture record gets a pointer to it. This records a seed and
    its provenance; it is not an acceptance certificate.
    """
    candidate = Path(candidate_dir)
    backend = backend or cached_mesh_provenance(candidate)["mesh_backend"] or "unknown"
    identity = _candidate_identity(candidate, case_dir, backend)
    record = {"schema_version": 1, "role": "seed_state_provenance", "is_acceptance_certificate": False,
              "identity": identity, "state": model_identity.state_identity(candidate / "case_state"),
              "family": _candidate_family(candidate, mesh_refinement_offset(candidate), backend)}
    path = candidate / "model_identity.json"
    path.write_text(json.dumps(record, indent=2) + "\n")
    capture = candidate / "primary_capture.json"
    if capture.is_file():
        data = json.loads(capture.read_text())
        data["model_identity"] = {"path": path.name, "sha256": model_identity.file_sha256(path),
                                  "identity_sha256": identity["identity_sha256"],
                                  "unknown_components": identity["unknown"]}
        capture.write_text(json.dumps(data, indent=2) + "\n")
    return record


def issue_acceptance_certificate(candidate_dir, case_dir=".", backend=None):
    """Seal a restartable validation to its exact model identity and point validation.json at it.

    Not issued for a non-restartable or non-finite result. Unknown components
    are recorded; a certificate with unknown components never qualifies a cache.
    """
    candidate = Path(candidate_dir)
    report_path = candidate / "validation.json"
    report = json.loads(report_path.read_text())
    certificate_path = candidate / "acceptance_certificate.json"
    certificate_path.unlink(missing_ok=True)
    value = report.get("validated_cl")
    if not report.get("restartable") or not isinstance(value, (int, float)) or not math.isfinite(value):
        summary = {"status": "not_issued", "reason": "validation is not restartable with a finite validated_cl"}
    else:
        backend = backend or cached_mesh_provenance(candidate)["mesh_backend"] or "unknown"
        identity = _candidate_identity(candidate, case_dir, backend)
        capture = report.get("primary_capture") or {}
        certificate = model_identity.build_acceptance_certificate(
            identity, state=model_identity.state_identity(candidate / "case_state"),
            results={"validated_cl": value, "restartable": True, "mesh_backend": backend,
                     "candidate_iteration": report.get("candidate_iteration"),
                     "cl_only_converged": (report.get("cl_only_convergence") or {}).get("converged"),
                     "convergence_basis": (report.get("cl_only_convergence") or {}).get("convergence_basis")},
            primary_restart=bool(capture.get("validated")),
            adjoint={"required": report.get("adjoint_required"), "succeeded": report.get("adjoint_succeeded"),
                     "status": report.get("adjoint_status"), "scope": report.get("adjoint_scope")},
            family=_candidate_family(candidate, mesh_refinement_offset(candidate), backend))
        certificate_path.write_text(json.dumps(certificate, indent=2) + "\n")
        summary = {"status": "issued", "path": certificate_path.name, "sha256": certificate["sha256"],
                   "identity_sha256": identity["identity_sha256"], "unknown_components": identity["unknown"],
                   "role": "acceptance_certificate; the archived fields are only its seed"}
    report["acceptance_certificate"] = summary
    report_path.write_text(json.dumps(report, indent=2) + "\n")
    return summary


def main(argv=None):
    argv = sys.argv[1:] if argv is None else list(argv)
    commands = {"record-model-identity": lambda c, k, b=None: print(record_model_identity(c, k, b)["identity"]["identity_sha256"]),
                "issue-certificate": lambda c, k, b=None: print(json.dumps(issue_acceptance_certificate(c, k, b))),
                "bind-coloring": lambda k, m: print(json.dumps(model_identity.bind_coloring(
                    k, model_identity.mesh_identity(m)))),
                "invalidate-coloring": lambda k, m: print(json.dumps(model_identity.invalidate_stale_coloring(
                    k, model_identity.mesh_identity(m))))}
    if not argv or argv[0] not in commands:
        print("usage: validation_recovery.py {" + "|".join(commands) + "} ARG...", file=sys.stderr)
        return 2
    commands[argv[0]](*argv[1:])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
