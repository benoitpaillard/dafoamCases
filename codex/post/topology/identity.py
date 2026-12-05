#!/usr/bin/env python3
"""Exact model identity, coarse mesh-family diagnostics and certificate checks.

Two kinds of evidence are kept apart on purpose.

* **Exact identity** (SHA-256): CAD/FFD, mesh coordinates, connectivity and
  boundaries, the effective snappy recipe, the solver image, flow settings,
  the acceptance policy and the reference. An *acceptance certificate*
  binds a validated result to all of these. A usable initial field (a *seed*)
  needs none of them: it may start a solve under any model, and certifies
  nothing. A recipe, solver, policy or reference change therefore
  invalidates the certificate and leaves the seed usable.
* **Family diagnostics**: wall-face counts, cell counts, refinement and layer
  statistics, local trailing-edge/slot resolution, CAD deviation. They can flag a
  switch of the snappy topology. They never prove that two meshes are
  equivalent or that a result is accurate, and nothing in this module lets a
  family label substitute for an exact digest.

Unknown values stay ``None`` and are listed explicitly; an unknown required
component never matches. No function here starts a solver or mesher.
"""

from __future__ import annotations

import gzip
import hashlib
import importlib.util
import json
import math
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path

SCHEMA_VERSION = 1

# A coordinate change below this is classed "negligible" for family
# diagnostics only. 1e-9 m is ~1e-6 of the finest 0.25 m / 2**6 snappy cell, and
# far above the 1e-12 m text round-off of an ASCII polyMesh. It never relaxes
# an exact restart digest.
COORDINATE_DRIFT_TOLERANCE_M = 1e-9

REQUIRED_COMPONENTS = ("cad", "ffd", "mesh", "recipe", "solver", "flow", "policy", "reference")
SEED_FIELDS = ("U", "p", "T", "nuTilda", "nut", "alphat")
# Incompressible (DASimpleFoam, default since December 2026) states carry no
# thermal fields; post/flow_model.py decides which set a state needs.
INCOMPRESSIBLE_SEED_FIELDS = ("U", "p", "nuTilda", "nut")
POLY_PARTS = ("points", "faces", "owner", "neighbour", "boundary")
CAD_FILES = ("cad/main.dat", "cad/flap.dat", "cad/geometry.json")
FFD_FILE = "FFD/twoElementFFD.xyz"
FLOW_FILES = ("constant/turbulenceProperties",
              "system/fvSchemes", "system/fvSolution", "system/controlDict")
# Exactly one per flow model: thermophysicalProperties (compressible) or
# transportProperties (incompressible). A compressible case hashes the same
# file set as before the flow-model switch, so its digest is unchanged.
FLOW_PROPERTY_FILES = ("constant/thermophysicalProperties", "constant/transportProperties")
RECIPE_INPUT_FILES = ("system/blockMeshDict", "system/surfaceFeatureExtractDict",
                      "system/createPatchDict", "system/extrudeMeshDict")
WINDOW_RADIUS_M = 0.05

# Family table of findings sections 20-21 (snappy, MESH_REFINEMENT_LEVEL_OFFSET=0).
# Measured 2-D wall faces: main 417 vs 232-236; flap 97-99 vs 149-150. The bins
# are a coarse label of those observations, not a physical classification.
FAMILY_BINS = {
    "main": {"full": (400, 440), "coarse": (225, 245)},
    "flap": {"base": (95, 101), "fine": (145, 155)},
}
FAMILY_LABELS = {("full", "base"): "A", ("full", "fine"): "B",
                 ("coarse", "fine"): "C", ("coarse", "base"): "D"}
FAMILY_TABLE_SOURCE = "docs/FINDINGS_AND_DECISIONS.md sections 20-21 (offset 0 only)"


# -- hashing ---------------------------------------------------------------

def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def canonical_json(value) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def json_digest(value) -> str:
    return sha256_bytes(canonical_json(value))


def file_sha256(path):
    path = Path(path)
    return sha256_bytes(path.read_bytes()) if path.is_file() else None


def directory_digest(path):
    """Relative path plus raw bytes of every file; identical to validation_recovery.content_digest."""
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


def read_foam_file(directory, name):
    """Decompressed bytes of ``name`` or ``name.gz`` (None when absent or unreadable)."""
    directory = Path(directory)
    plain, packed = directory / name, directory / (name + ".gz")
    try:
        if plain.is_file():
            return plain.read_bytes()
        if packed.is_file():
            return gzip.decompress(packed.read_bytes())
    except (OSError, EOFError, gzip.BadGzipFile):
        return None
    return None


def foam_body(data: bytes) -> bytes:
    """Content after the FoamFile header (location/note lines do not enter a hash)."""
    match = re.search(rb"FoamFile\s*\{.*?\}", data, re.S)
    return data[match.end():] if match else data


def foam_format(data: bytes):
    match = re.search(rb"FoamFile\s*\{.*?\bformat\s+(\w+)\s*;", data, re.S)
    return match.group(1).decode() if match else None


def _positive_float(value):
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) else None


# -- exact identity components ---------------------------------------------

def mesh_identity(poly_dir):
    """Exact mesh hashes (coordinates, connectivity, boundary) plus the legacy directory digest.

    The component ``sha256`` is None unless the directory digest and all three
    part hashes are known. Hashes use decompressed bodies, so a ``.gz`` copy of
    the same mesh matches, but ``directory_digest`` stays the byte-exact restart digest.
    """
    poly = Path(poly_dir)
    result = {"present": poly.is_dir(), "directory_digest": directory_digest(poly) if poly.is_dir() else None,
              "coordinates_sha256": None, "faces_sha256": None, "owner_sha256": None,
              "neighbour_sha256": None, "connectivity_sha256": None, "boundary_sha256": None,
              "format": None, "counts": {}, "patches": {}, "unknown": [], "sha256": None}
    if not poly.is_dir():
        result["unknown"] = list(POLY_PARTS)
        return result
    raw = {name: read_foam_file(poly, name) for name in POLY_PARTS}
    formats = set()
    for name, data in raw.items():
        if data is None:
            result["unknown"].append(name)
            continue
        formats.add(foam_format(data))
        result[{"points": "coordinates_sha256", "boundary": "boundary_sha256"}.get(name, name + "_sha256")] = \
            sha256_bytes(foam_body(data))
    if all(result[key] for key in ("faces_sha256", "owner_sha256", "neighbour_sha256")):
        result["connectivity_sha256"] = json_digest(
            [result["faces_sha256"], result["owner_sha256"], result["neighbour_sha256"]])
    result["format"] = formats.pop() if len(formats) == 1 else ("mixed" if formats else None)
    owner = raw.get("owner")
    if owner is not None:
        note = re.search(rb'note\s+"nPoints:(\d+)\s+nCells:(\d+)\s+nFaces:(\d+)\s+nInternalFaces:(\d+)"', owner)
        if note:
            names = ("points", "cells", "faces", "internal_faces")
            result["counts"] = dict(zip(names, (int(value) for value in note.groups())))
    boundary = raw.get("boundary")
    if boundary is not None:
        for name, block in re.findall(r"(?ms)^\s*(\w+)\s*\n\s*\{(.*?)\n\s*\}", foam_body(boundary).decode(errors="replace")):
            values = dict(re.findall(r"\b(type|nFaces|startFace)\s+([^;\s]+)\s*;", block))
            if "nFaces" in values:
                result["patches"][name] = {"type": values.get("type"), "nFaces": int(values["nFaces"]),
                                           "startFace": int(values.get("startFace", -1))}
    parts = [result[key] for key in ("coordinates_sha256", "connectivity_sha256", "boundary_sha256")]
    if all(parts) and result["directory_digest"]:
        result["sha256"] = json_digest([result["directory_digest"], *parts])
    return result


def cad_identity(case_dir):
    root = Path(case_dir)
    files = {name: file_sha256(root / name) for name in CAD_FILES}
    unknown = [name for name, value in files.items() if value is None]
    return {"files": files, "unknown": unknown, "sha256": None if unknown else json_digest(files)}


def ffd_identity(case_dir):
    digest = file_sha256(Path(case_dir) / FFD_FILE)
    return {"files": {FFD_FILE: digest}, "unknown": [] if digest else [FFD_FILE], "sha256": digest}


def _load_snappy_refinement(case_dir):
    path = Path(case_dir) / "mesh/snappy_refinement.py"
    spec = importlib.util.spec_from_file_location("_identity_snappy_refinement", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _load_mantle_recipe(case_dir):
    path = Path(case_dir) / "mesh/mantle/recipe.py"
    spec = importlib.util.spec_from_file_location("_identity_mantle_recipe", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def mantle_recipe_identity(case_dir, offset=None, archived_record=None, domain_half=None):
    """Effective Mantle recipe: offset, settings, domain and backend source bytes (mesh/mantle/recipe.py).

    ``archived_record`` is the mesher's own ``mesh_refinement.json`` (its
    ``recipe_sha256`` was taken when the mesh was made) and is preferred.
    Without it, the record is derived from the current backend files with the
    offset and ``domain_half`` (default: the ``MESH_DOMAIN_HALF`` environment,
    else 100 m) and ``MANTLE_GRADE``. Any missing or conflicting value leaves
    the digest unknown.
    """
    root = Path(case_dir)
    result = {"backend": "mantle", "offset": None, "recipe_sha256": None, "domain_half_m": None,
              "basis": None, "unknown": [], "sha256": None}
    record = archived_record or {}
    if record:
        try:
            if record.get("mesh_backend") != "mantle":
                raise KeyError("mesh_backend")
            recorded_offset = int(record["mesh_refinement_level_offset"])
            digest = record["recipe_sha256"]
            if not digest:
                raise KeyError("recipe_sha256")
        except (KeyError, TypeError, ValueError):
            result["unknown"].append("archived record is not a Mantle recipe record")
            return result
        if offset is not None and int(offset) != recorded_offset:
            result["unknown"].append("archived recipe offset conflicts with the requested offset")
            result["offset"] = int(offset)
            return result
        result.update(offset=recorded_offset, recipe_sha256=digest, basis="archived_mesh_record",
                      domain_half_m=(record.get("domain") or {}).get("half_size_m"))
    else:
        if offset is None:
            result["unknown"].append("recipe offset")
            return result
        if domain_half is None:
            domain_half = os.environ.get("MESH_DOMAIN_HALF", "") or "100"
        try:
            module = _load_mantle_recipe(root)
            built = module.recipe_record(root, offset, domain_half, os.environ.get("MANTLE_GRADE", ""))
        except (OSError, ValueError, KeyError, AttributeError, ImportError, SyntaxError) as error:
            result["unknown"].append(f"Mantle recipe unavailable: {type(error).__name__}")
            return result
        if built["recipe_sha256"] is None:
            result["unknown"].append("Mantle recipe sources missing: " + ", ".join(built["missing_sources"]))
            return result
        result.update(offset=built["mesh_refinement_level_offset"], recipe_sha256=built["recipe_sha256"],
                      basis="derived_from_current_backend", domain_half_m=built["domain"]["half_size_m"])
    result["sha256"] = json_digest({"backend": "mantle", "offset": result["offset"],
                                    "recipe_sha256": result["recipe_sha256"]})
    return result


def recipe_identity(case_dir, backend="snappy", offset=None, archived_record=None):
    """Effective mesher recipe: refinement offset, effective dictionary and fixed mesh inputs.

    ``archived_record`` is the mesher's own ``mesh_refinement.json``; its
    effective dictionary hash was taken when the mesh was made and is preferred.
    Without it, the hash is derived from the current template and the offset. At
    offset 0 the effective dictionary is the template itself, so a template
    edit changes the recipe although the offset stays 0. Mantle has its own
    digest (``mantle_recipe_identity``). Any other backend gets
    ``sha256 = None`` (unknown, never matching).
    """
    if backend == "mantle":
        return mantle_recipe_identity(case_dir, offset, archived_record)
    root = Path(case_dir)
    result = {"backend": backend, "offset": None, "effective_dict_sha256": None, "template_sha256": None,
              "basis": None, "inputs": {name: file_sha256(root / name) for name in RECIPE_INPUT_FILES},
              "unknown": [], "sha256": None}
    if backend != "snappy":
        result["unknown"].append("recipe digest is defined for snappy and mantle only")
        return result
    record = archived_record or {}
    try:
        recorded_offset = int(record["mesh_refinement_level_offset"])
        if offset is not None and int(offset) != recorded_offset:
            result["unknown"].append("archived recipe offset conflicts with the requested offset")
            result["offset"] = int(offset)
            return result
        result.update(offset=recorded_offset, effective_dict_sha256=record["effective_dict_sha256"],
                      template_sha256=record.get("template_sha256"), basis="archived_mesh_record")
    except (KeyError, TypeError, ValueError):
        if offset is None:
            result["unknown"].append("recipe offset")
            return result
        try:
            module = _load_snappy_refinement(root)
            template = root / "system/snappyHexMeshDict"
            with tempfile.TemporaryDirectory() as temporary:
                built = module.build(template, module.parse_offset(offset), Path(temporary) / "dict")
            result.update(offset=int(offset), effective_dict_sha256=built["effective_dict_sha256"],
                          template_sha256=built["template_sha256"], basis="derived_from_current_template")
        except (OSError, ValueError, KeyError, AttributeError, ImportError, SyntaxError) as error:
            result["offset"] = int(offset)
            result["unknown"].append(f"effective dictionary unavailable: {type(error).__name__}")
            return result
    result["unknown"] += [f"input {name}" for name, value in result["inputs"].items() if value is None
                          and (root / name).exists()]
    result["sha256"] = json_digest({"backend": backend, "offset": result["offset"],
                                    "effective_dict_sha256": result["effective_dict_sha256"],
                                    "inputs": result["inputs"]})
    return result


def flow_identity(case_dir, extra=None):
    """Flow settings (OpenFOAM dictionaries, initial conditions) and optional operating inputs."""
    root = Path(case_dir)
    files = {name: file_sha256(root / name) for name in FLOW_FILES}
    properties = [name for name in FLOW_PROPERTY_FILES if (root / name).is_file()]
    for name in properties or FLOW_PROPERTY_FILES[:1]:
        files[name] = file_sha256(root / name)
    files["0.orig"] = directory_digest(root / "0.orig")
    unknown = [name for name, value in files.items() if value is None]
    decomposition = file_sha256(root / "system/decomposeParDict")
    sha = None if unknown else json_digest({"files": files, "extra": extra})
    # decomposeParDict follows the host's rank count, so it is recorded but not matched.
    return {"files": files, "extra": extra, "decomposition_recorded_not_matched": decomposition,
            "unknown": unknown, "sha256": sha}


def policy_identity(case_dir, extra=None):
    """Acceptance policy: stopping contract, frozen study policy and explicit tolerances."""
    root = Path(case_dir)
    unknown = []
    try:
        import primal_stopping
        contract = json_digest(primal_stopping.STOPPING_CONTRACT)
    except Exception:  # noqa: BLE001 - any import failure leaves the contract unknown
        contract = None
        unknown.append("primal stopping contract")
    frozen = file_sha256(root / "studies/adaptive_topology/policy_frozen.json")
    if frozen is None:
        unknown.append("frozen study policy (policy_frozen.json)")
    sha = json_digest({"stopping_contract": contract, "frozen_policy": frozen, "extra": extra}) \
        if contract else None
    return {"stopping_contract_sha256": contract, "frozen_policy_sha256": frozen, "extra": extra,
            "unknown": unknown, "sha256": sha}


def reference_identity(case_dir):
    """Immutable fairness reference and the historical anchor it is compared with."""
    root = Path(case_dir)
    analytic = directory_digest(root / "reference/analytic_cad")
    anchor = None
    unknown = []
    frozen = root / "studies/adaptive_topology/policy_frozen.json"
    try:
        reference = json.loads(frozen.read_text())["reference"]
        anchor = {"checkpoint": reference.get("checkpoint"),
                  "cl": (reference.get("cl") or {}).get("value"),
                  "mesh_digest": reference.get("mesh_digest")}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        unknown.append("reference anchor (policy_frozen.json reference)")
    if analytic is None:
        unknown.append("reference/analytic_cad")
    sha = json_digest({"analytic_cad": analytic, "anchor": anchor}) if analytic and anchor else None
    return {"analytic_cad_sha256": analytic, "anchor": anchor, "unknown": unknown, "sha256": sha}


def solver_identity(case_dir, image_id=None, environ=None):
    """Solver image: observed through ``SOLVER_IMAGE_ID`` or only the recorded expected image."""
    environ = os.environ if environ is None else environ
    observed = image_id or environ.get("SOLVER_IMAGE_ID") or None
    if observed:
        return {"image_id": observed, "basis": "observed", "unknown": [], "sha256": json_digest(observed)}
    try:
        recorded = json.loads((Path(case_dir) / "handoff/environment.json").read_text())["image"]["Id"]
    except (OSError, ValueError, KeyError, TypeError):
        return {"image_id": None, "basis": None, "unknown": ["solver image"], "sha256": None}
    return {"image_id": recorded, "basis": "recorded_expected", "unknown": [], "sha256": json_digest(recorded)}


def seed_fields_for(fields_dir, stems):
    """Required primary fields of a state: by its flow model (p dimensions, else thermal fields)."""
    try:
        import flow_model
        model = flow_model.fields_model(fields_dir)
    except ImportError:
        model = "compressible" if stems & {"T", "alphat"} else None
    return INCOMPRESSIBLE_SEED_FIELDS if model == "incompressible" else SEED_FIELDS


def state_identity(state_dir):
    """Seed state: primary field hashes plus the mesh it belongs to."""
    state = Path(state_dir)
    fields = {}
    fields_dir = state / "0"
    if fields_dir.is_dir():
        for item in sorted(fields_dir.iterdir()):
            if item.is_file():
                data = item.read_bytes()
                fields[item.name] = {"bytes": len(data), "sha256": sha256_bytes(data)}
    stems = {name.split(".")[0] for name in fields}
    missing = [name for name in seed_fields_for(fields_dir, stems) if name not in stems]
    mesh = mesh_identity(state / "polyMesh")
    sha = None if missing or mesh["sha256"] is None else json_digest({"fields": fields, "mesh": mesh["sha256"]})
    return {"fields": fields, "missing_fields": missing, "mesh": mesh, "sha256": sha}


def collect_model_identity(case_dir, *, backend="snappy", offset=None, cad_dir=None, mesh_dir=None,
                           archived_recipe=None, image_id=None, policy_extra=None, flow_extra=None,
                           environ=None):
    """Assemble the exact identity of one numerical model.

    ``case_dir`` supplies recipe, flow, policy, reference and solver identity;
    ``cad_dir`` (default ``case_dir``) the CAD/FFD; ``mesh_dir`` the polyMesh.
    A component whose ``sha256`` is None is unknown and listed in ``unknown``.
    """
    root = Path(case_dir)
    geometry = Path(cad_dir) if cad_dir is not None else root
    components = {
        "cad": cad_identity(geometry),
        "ffd": ffd_identity(geometry),
        "mesh": mesh_identity(mesh_dir) if mesh_dir is not None else
        {"present": False, "unknown": ["mesh not supplied"], "sha256": None},
        "recipe": recipe_identity(root, backend, offset, archived_recipe),
        "solver": solver_identity(root, image_id, environ),
        "flow": flow_identity(root, flow_extra),
        "policy": policy_identity(root, policy_extra),
        "reference": reference_identity(root),
    }
    digests = {name: component["sha256"] for name, component in components.items()}
    unknown = sorted(name for name, value in digests.items() if value is None)
    return {"schema_version": SCHEMA_VERSION, "backend": backend, "components": components,
            "component_sha256": digests, "unknown": unknown,
            "identity_sha256": None if unknown else json_digest(digests)}


# -- mesh-family diagnostics ------------------------------------------------

def parse_patch_table(log_text):
    """Faces per patch from the last checkMesh 'Checking patch topology' table."""
    index = log_text.rfind("Checking patch topology")
    if index < 0:
        return {}
    patches = {}
    for line in log_text[index:].splitlines()[2:]:
        match = re.match(r'^\s*("?[\w.*]+"?)\s+(\d+)\s+(\d+)\s+(?:ok|\S)', line)
        if not match:
            if patches:
                break
            continue
        patches[match.group(1).strip('"')] = int(match.group(2))
    return patches


def parse_feature_marked_cells(log_text):
    """Cells marked by explicit feature edges in each snappy refinement pass."""
    return [int(value) for value in re.findall(
        r"Marked for refinement due to explicit features\s*:\s*(\d+) cells", log_text)]


def wall_geometry(poly_dir, cad_dir=None, radius_m=WINDOW_RADIUS_M):
    """Local wall resolution at main TE, flap TE and the slot, plus CAD-to-wall deviation.

    Uses the z-minimum plane of the one-cell-thick mesh. ASCII polyMesh only.
    Values are unknown (None, with a reason) when the data cannot support them.
    """
    try:
        import numpy as np
        from analyze_refinement_meshes import read_boundary, read_faces, read_points
    except ImportError as error:
        return {"te_slot_resolution": None, "cad_fit": None, "unknown": [f"geometry needs numpy: {error}"]}
    poly = Path(poly_dir)
    unknown = []
    out = {"te_slot_resolution": None, "cad_fit": None, "unknown": unknown}
    head = read_foam_file(poly, "points")
    if head is None or foam_format(head) != "ascii":
        unknown.append("polyMesh is missing or not ASCII")
        return out
    try:
        points, faces, boundary = read_points(poly), read_faces(poly), read_boundary(poly)
    except (OSError, ValueError, UnicodeDecodeError, FileNotFoundError):
        unknown.append("polyMesh could not be parsed")
        return out
    if len(points) == 0 or not {"main", "flap"} <= set(boundary):
        unknown.append("main/flap wall patches or points missing")
        return out
    zmin = points[:, 2].min()
    segments = {}
    for name in ("main", "flap"):
        patch = boundary[name]
        found = []
        for face in faces[patch["startFace"]:patch["startFace"] + patch["nFaces"]]:
            low = points[face][np.abs(points[face][:, 2] - zmin) < 1e-9][:, :2]
            if len(low) == 2:
                found.append(low)
        if not found:
            unknown.append(f"no {name} wall segments on the back plane")
            return out
        segments[name] = np.array(found)
    ends = {name: seg.reshape(-1, 2) for name, seg in segments.items()}
    te = {name: ends[name][np.argmax(ends[name][:, 0])] for name in ends}
    gap = np.linalg.norm(ends["main"][:, None, :] - ends["flap"][None, :, :], axis=2)
    i, j = np.unravel_index(np.argmin(gap), gap.shape)
    centres = {"main_te": te["main"], "flap_te": te["flap"], "slot": (ends["main"][i] + ends["flap"][j]) / 2.0}
    lengths = {name: np.linalg.norm(seg[:, 0] - seg[:, 1], axis=1) for name, seg in segments.items()}
    mids = {name: seg.mean(axis=1) for name, seg in segments.items()}
    windows = {}
    for label, centre in centres.items():
        counts, near = {}, []
        for name in ("main", "flap"):
            inside = np.linalg.norm(mids[name] - centre, axis=1) <= radius_m
            counts[name + "_faces"] = int(inside.sum())
            near.append(lengths[name][inside])
        near = np.concatenate(near)
        windows[label] = {**counts, "min_face_length_m": float(near.min()) if near.size else None,
                          "median_face_length_m": float(np.median(near)) if near.size else None}
    out["te_slot_resolution"] = {"radius_m": radius_m, "slot_gap_m": float(gap.min()),
                                 "centres_xy_m": {k: [float(v[0]), float(v[1])] for k, v in centres.items()},
                                 "windows": windows}
    if cad_dir is None:
        unknown.append("CAD deviation needs cad_dir")
        return out
    fit = {}
    for name in ("main", "flap"):
        try:
            rows = (Path(cad_dir) / f"{name}.dat").read_text().splitlines()[1:]
            cad = np.array([[float(v) for v in row.split()] for row in rows if row.strip()])
        except (OSError, ValueError):
            unknown.append(f"CAD profile {name}.dat unreadable")
            continue
        if cad.ndim != 2 or cad.shape[1] != 2 or len(cad) < 3:
            unknown.append(f"CAD profile {name}.dat has an unexpected shape")
            continue
        if np.max(np.abs(cad.min(axis=0) - ends[name].min(axis=0))) > 0.05 or \
                np.max(np.abs(cad.max(axis=0) - ends[name].max(axis=0))) > 0.05:
            unknown.append(f"CAD profile {name}.dat is not in the mesh coordinates")
            continue
        a, b = cad[:-1], cad[1:]
        edge = b - a
        length2 = np.maximum((edge ** 2).sum(axis=1), 1e-300)
        distances = []
        for p in ends[name]:
            t = np.clip(((p - a) * edge).sum(axis=1) / length2, 0.0, 1.0)
            distances.append(np.linalg.norm(a + t[:, None] * edge - p, axis=1).min())
        distances = np.array(distances)
        fit[name] = {"max_m": float(distances.max()), "mean_m": float(distances.mean()),
                     "p95_m": float(np.percentile(distances, 95))}
    out["cad_fit"] = fit or None
    return out


def family_fingerprint(*, mesh_log=None, poly_dir=None, cad_dir=None, offset=None, backend=None):
    """Coarse diagnostics of one mesh from its snappy/checkMesh log and/or its polyMesh.

    Every field is None when unavailable. The fingerprint flags a topology
    switch; it never proves equivalence or accuracy. ``backend`` (recorded only
    when given) keeps a non-snappy mesh out of the snappy family table.
    """
    text = None
    if mesh_log is not None:
        candidate = Path(str(mesh_log)) if "\n" not in str(mesh_log) and len(str(mesh_log)) < 4096 else None
        try:
            text = candidate.read_text(errors="replace") if candidate is not None and candidate.is_file() else str(mesh_log)
        except OSError:
            text = None
    fingerprint = {"schema_version": SCHEMA_VERSION, "offset": offset, "sources": [], "unknown": [], "conflicts": [],
                   "wall_faces_2d": None, "cells": None, "cell_types": None, "quality": None, "layers": None,
                   "refinement": None, "te_slot_resolution": None, "cad_fit": None, "mesh": None}
    if backend is not None:
        fingerprint["backend"] = backend
    from_log, from_poly = {}, {}
    if text is not None:
        fingerprint["sources"].append("mesh_log")
        patches = parse_patch_table(text)
        from_log["wall_faces_2d"] = {k: patches[k] for k in ("main", "flap") if k in patches} or None
        try:
            from analyze_refinement_meshes import parse_mesh_log
            stats = parse_mesh_log(text)
        except ImportError:
            stats = None
            fingerprint["unknown"].append("checkMesh statistics need numpy")
        if stats is not None and stats.get("checkmesh_found"):
            from_log["cells"] = stats["cells"]
            fingerprint["cell_types"] = stats["cell_types"] or None
            fingerprint["quality"] = {key: stats[key] for key in (
                "max_non_orthogonality_deg", "mean_non_orthogonality_deg", "max_skewness", "max_aspect_ratio",
                "min_volume_m3", "failed_checks", "small_determinant_cells", "concave_cells", "mesh_ok")}
            snappy = stats["snappy"]
            layers = snappy["layers"]
            fingerprint["layers"] = {name: {"mean_layers": row["mean_layers"], "target_layers": row["target_layers"],
                                            "thickness_percent_of_target": row["thickness_percent_of_target"]}
                                     for name, row in layers.items() if name in ("main", "flap")} or None
            fingerprint["refinement"] = {
                "cells_per_refinement_level_3d": snappy["cells_per_refinement_level_3d"] or None,
                "final_illegal_faces": snappy["final_illegal_faces"]}
        marks = parse_feature_marked_cells(text)
        refinement = fingerprint["refinement"] or {}
        refinement.update(feature_marked_cells_per_pass=marks or None, first_feature_marked_cells=marks[0] if marks else None)
        fingerprint["refinement"] = refinement
    if poly_dir is not None:
        mesh = mesh_identity(poly_dir)
        fingerprint["sources"].append("polyMesh")
        fingerprint["mesh"] = {key: mesh[key] for key in (
            "directory_digest", "coordinates_sha256", "connectivity_sha256", "boundary_sha256", "format", "sha256")}
        from_poly["cells"] = mesh["counts"].get("cells")
        walls = {k: mesh["patches"][k]["nFaces"] for k in ("main", "flap") if k in mesh["patches"]}
        from_poly["wall_faces_2d"] = walls or None
        geometry = wall_geometry(poly_dir, cad_dir)
        fingerprint["te_slot_resolution"] = geometry["te_slot_resolution"]
        fingerprint["cad_fit"] = geometry["cad_fit"]
        fingerprint["unknown"] += geometry["unknown"]
    for key in ("wall_faces_2d", "cells"):
        a, b = from_log.get(key), from_poly.get(key)
        if a is not None and b is not None and a != b:
            fingerprint["conflicts"].append(f"{key}: mesh log {a} vs polyMesh {b}")
        fingerprint[key] = b if b is not None else a
    for key in ("wall_faces_2d", "cells", "quality", "layers", "te_slot_resolution", "cad_fit"):
        if fingerprint[key] is None:
            fingerprint["unknown"].append(key)
    fingerprint["classification"] = classify_family(fingerprint)
    return fingerprint


def _bin(value, table):
    for name, (low, high) in table.items():
        if low <= value <= high:
            return name
    return None


def classify_family(fingerprint):
    """Label the 2-D wall-face fingerprint A/B/C/D, or leave it unclassified.

    The label is a diagnostic of the snappy topology switch of findings
    21-22. Two meshes with one label are not equivalent and neither is shown
    to be accurate; the label is defined at refinement offset 0 only.
    """
    result = {"label": None, "state": "unclassified", "reasons": [], "caveats": [],
              "table": FAMILY_TABLE_SOURCE, "diagnostic_only": True,
              "proves_equivalence": False, "proves_accuracy": False}
    backend = fingerprint.get("backend")
    if backend not in (None, "snappy"):
        result["reasons"].append(f"family table is defined for snappy meshes, not {backend}")
        return result
    offset = fingerprint.get("offset")
    if offset is not None and int(offset) != 0:
        result["reasons"].append(f"family table is defined at offset 0, not {offset}")
        return result
    if offset is None:
        result["caveats"].append("refinement offset unknown; the table is defined at offset 0")
    walls = fingerprint.get("wall_faces_2d") or {}
    if "main" not in walls or "flap" not in walls:
        result["reasons"].append("main/flap wall-face counts unknown")
        return result
    main_bin, flap_bin = _bin(walls["main"], FAMILY_BINS["main"]), _bin(walls["flap"], FAMILY_BINS["flap"])
    if main_bin is None or flap_bin is None:
        result["reasons"].append(f"wall faces main/flap {walls['main']}/{walls['flap']} are outside every family bin")
        return result
    if fingerprint.get("conflicts"):
        result["reasons"].append("conflicting sources: " + "; ".join(fingerprint["conflicts"]))
        return result
    result.update(label=FAMILY_LABELS[(main_bin, flap_bin)], state="classified", main_bin=main_bin, flap_bin=flap_bin)
    return result


def compare_families(a, b):
    """Compare two fingerprints without turning equal counts into equivalence.

    ``equivalence_proven`` is true only for equal exact mesh digests;
    ``accuracy_proven`` is never true.
    """
    label_a, label_b = (a.get("classification") or classify_family(a)), (b.get("classification") or classify_family(b))
    mesh_a, mesh_b = a.get("mesh") or {}, b.get("mesh") or {}
    exact = None
    if mesh_a.get("directory_digest") and mesh_b.get("directory_digest"):
        exact = mesh_a["directory_digest"] == mesh_b["directory_digest"]
    connectivity = None
    if mesh_a.get("connectivity_sha256") and mesh_b.get("connectivity_sha256"):
        connectivity = mesh_a["connectivity_sha256"] == mesh_b["connectivity_sha256"]
    same_label = bool(label_a["label"] and label_a["label"] == label_b["label"])
    counts_equal = bool(a.get("cells") is not None and a.get("cells") == b.get("cells")
                        and a.get("wall_faces_2d") is not None and a.get("wall_faces_2d") == b.get("wall_faces_2d"))
    warnings = []
    if (same_label or counts_equal) and exact is not True:
        warnings.append("equal labels or counts are not mesh equivalence")
    if counts_equal and connectivity is False:
        warnings.append("equal cell and wall-face counts with different connectivity")
    if exact is None:
        warnings.append("exact digests unavailable for at least one mesh")
    return {"label_a": label_a["label"], "label_b": label_b["label"], "same_label": same_label,
            "counts_equal": counts_equal, "connectivity_equal": connectivity, "exact_mesh_match": exact,
            "comparable_for_diagnostics": same_label, "equivalence_proven": exact is True,
            "accuracy_proven": False, "warnings": warnings}


def compare_poly_meshes(poly_a, poly_b, tolerance_m=COORDINATE_DRIFT_TOLERANCE_M):
    """Classify a coordinate difference; the exact restart digest is reported separately.

    ``negligible_coordinate_drift`` means identical connectivity and boundaries
    with every point within ``tolerance_m``. It is a family diagnostic only: such a
    mesh does *not* match the exact restart digest (``exact_restart_digest_match``).
    """
    a, b = mesh_identity(poly_a), mesh_identity(poly_b)
    exact = None
    if a["directory_digest"] and b["directory_digest"]:
        exact = a["directory_digest"] == b["directory_digest"]
    result = {"tolerance_m": tolerance_m, "exact_restart_digest_match": exact, "max_coordinate_delta_m": None,
              "same_connectivity": None, "same_boundary": None, "classification": "unknown", "reasons": []}
    for key, name in (("connectivity_sha256", "same_connectivity"), ("boundary_sha256", "same_boundary")):
        if a[key] and b[key]:
            result[name] = a[key] == b[key]
    if result["same_connectivity"] is False or result["same_boundary"] is False:
        result["classification"] = "topology_change"
        return result
    if result["same_connectivity"] is None or result["same_boundary"] is None:
        result["reasons"].append("connectivity or boundary hash unavailable")
        return result
    if a["coordinates_sha256"] and a["coordinates_sha256"] == b["coordinates_sha256"]:
        result.update(max_coordinate_delta_m=0.0, classification="identical")
        return result
    try:
        import numpy as np
        from analyze_refinement_meshes import read_points
        if a["format"] != "ascii" or b["format"] != "ascii":
            raise ValueError("coordinates are not ASCII")
        pa, pb = read_points(Path(poly_a)), read_points(Path(poly_b))
        if pa.shape != pb.shape:
            raise ValueError("point counts differ")
        delta = float(np.abs(pa - pb).max())
    except (ImportError, ValueError, OSError):
        result["reasons"].append("coordinates could not be compared")
        return result
    result["max_coordinate_delta_m"] = delta
    result["classification"] = "negligible_coordinate_drift" if delta <= tolerance_m else "coordinate_change"
    return result


# -- DAFoam dRdW coloring cache ----------------------------------------------

COLORING_SIDECAR = "dRdWColoring_identity.json"


def _coloring_files(case_dir):
    return sorted(path for pattern in ("dRdWColoring_*.bin", "dRdWColoring_*.bin.info")
                  for path in Path(case_dir).glob(pattern))


def bind_coloring(case_dir, mesh):
    """Record which mesh connectivity the current coloring files belong to."""
    files = {path.name: file_sha256(path) for path in _coloring_files(case_dir)}
    sidecar = Path(case_dir) / COLORING_SIDECAR
    if not files:
        sidecar.unlink(missing_ok=True)
        return {"schema_version": SCHEMA_VERSION, "files": {}, "connectivity_sha256": None}
    if not mesh.get("connectivity_sha256"):
        raise ValueError("Cannot bind a coloring cache to an unknown connectivity")
    record = {"schema_version": SCHEMA_VERSION, "connectivity_sha256": mesh["connectivity_sha256"], "files": files}
    sidecar.write_text(json.dumps(record, indent=2) + "\n")
    return record


def coloring_state(case_dir, mesh):
    """absent | valid | unbound | invalid. DAFoam names the cache only by MPI size.

    ``valid`` needs the sidecar and unchanged files for the same connectivity.
    ``unbound`` (files, no sidecar) has unknown provenance and ``invalid``
    (topology or file changed after binding) is stale; neither may be reused.
    """
    files = _coloring_files(case_dir)
    sidecar = Path(case_dir) / COLORING_SIDECAR
    if not files:
        return {"status": "absent", "files": [], "reasons": []}
    names = [path.name for path in files]
    if not sidecar.is_file():
        return {"status": "unbound", "files": names, "reasons": ["coloring cache has no connectivity record"]}
    try:
        record = json.loads(sidecar.read_text())
        expected = record["files"]
        bound = record["connectivity_sha256"]
    except (OSError, ValueError, KeyError, TypeError):
        return {"status": "invalid", "files": names, "reasons": ["unreadable coloring record"]}
    reasons = []
    if not mesh.get("connectivity_sha256"):
        return {"status": "unbound", "files": names, "reasons": ["mesh connectivity unknown"]}
    if bound != mesh["connectivity_sha256"]:
        reasons.append("mesh connectivity changed since the coloring was bound")
    if expected != {path.name: file_sha256(path) for path in files}:
        reasons.append("coloring files changed since they were bound")
    return {"status": "invalid" if reasons else "valid", "files": names, "reasons": reasons}


def invalidate_stale_coloring(case_dir, mesh):
    """Delete a coloring cache that is not valid for ``mesh``; return the removed names."""
    state = coloring_state(case_dir, mesh)
    if state["status"] in ("absent", "valid"):
        return []
    for name in state["files"] + [COLORING_SIDECAR]:
        try:
            (Path(case_dir) / name).unlink()
        except FileNotFoundError:
            pass
    return state["files"]


# -- certificates ---------------------------------------------------------------

def build_acceptance_certificate(identity, *, state, results, kind="validation", family=None, created_at=None,
                                 primary_restart=None, adjoint=None):
    """Seal a validated result to the exact identity under which it was obtained.

    ``state`` is the ``state_identity`` of the archived primary fields (the seed
    this validation leaves behind); it is recorded for seed verification but
    is not what the certificate certifies. ``family`` is diagnostic and never
    part of the match. ``primary_restart`` and ``adjoint`` keep primary restart
    qualification and adjoint qualification as separate booleans/records.
    """
    body = {
        "kind": kind,
        "model": {"identity_sha256": identity["identity_sha256"], "backend": identity["backend"],
                  "components": identity["components"], "component_sha256": identity["component_sha256"],
                  "unknown": identity["unknown"]},
        "state": state,
        "results": results,
        "primary_restart_qualified": primary_restart,
        "adjoint": adjoint,
        "family_diagnostic": {"fingerprint": family, "part_of_match": False},
    }
    created = created_at or datetime.now(timezone.utc).isoformat()
    return {"schema_version": SCHEMA_VERSION, "created_at": created, "body": body, "sha256": json_digest(body)}


def load_certificate(path):
    """Return ``(certificate, error)``; both None when the file does not exist."""
    path = Path(path)
    if not path.is_file():
        return None, None
    try:
        return json.loads(path.read_text()), None
    except (OSError, ValueError) as error:
        return None, f"unreadable certificate: {type(error).__name__}"


def certificate_seal_ok(certificate):
    try:
        return certificate["sha256"] == json_digest(certificate["body"])
    except (KeyError, TypeError, ValueError):
        return False


def _status(cert_digest, other_digest):
    if cert_digest is None or other_digest is None:
        return "unknown"
    return "match" if cert_digest == other_digest else "mismatch"


def certificate_decision(certificate, target, *, source=None, required=REQUIRED_COMPONENTS, coloring=None):
    """Decide whether ``certificate`` still certifies the ``target`` model.

    ``target`` is a ``collect_model_identity`` result. ``source`` is the
    identity recomputed from the cached files themselves; it must still match
    the certificate (guards edits after sealing). ``required`` names the
    components that must match the target; each is unknown-rejecting.
    ``coloring`` is an optional ``coloring_state``: an unbound or invalid
    cache blocks adjoint qualification.
    """
    decision = {"status": "absent", "valid": False, "reasons": [], "components": {}, "mismatched": [],
                "unknown": [], "stale_files": [], "certificate_sha256": None, "kind": None}
    if certificate is None:
        decision["reasons"].append("no acceptance certificate")
        return decision
    if not certificate_seal_ok(certificate):
        decision.update(status="unsealed")
        decision["reasons"].append("certificate seal does not match its content")
        return decision
    body = certificate["body"]
    model = body.get("model") or {}
    cert_digests = model.get("component_sha256") or {}
    decision.update(certificate_sha256=certificate["sha256"], kind=body.get("kind"))
    for name in required:
        outcome = _status(cert_digests.get(name), (target.get("component_sha256") or {}).get(name))
        decision["components"][name] = outcome
        if outcome == "mismatch":
            decision["mismatched"].append(name)
        elif outcome == "unknown":
            decision["unknown"].append(name)
    if source is not None:
        for name in ("cad", "ffd", "mesh"):
            if _status(cert_digests.get(name), (source.get("component_sha256") or {}).get(name)) != "match":
                decision["stale_files"].append(name)
    if (model.get("unknown")):
        decision["reasons"].append("certificate was issued with unknown components: " + ", ".join(model["unknown"]))
    if decision["mismatched"]:
        decision["reasons"].append("changed since certification: " + ", ".join(decision["mismatched"]))
    if decision["unknown"]:
        decision["reasons"].append("unknown provenance: " + ", ".join(decision["unknown"]))
    if decision["stale_files"]:
        decision["reasons"].append("cached files no longer match the certificate: " + ", ".join(decision["stale_files"]))
    if coloring is not None and coloring["status"] in ("unbound", "invalid"):
        decision["reasons"].append("dRdW coloring cache is " + coloring["status"])
    decision["valid"] = not decision["reasons"]
    decision["status"] = "valid" if decision["valid"] else "invalid"
    return decision


def seed_decision(state_dir, certificate=None):
    """Whether ``state_dir`` can start a solve. It never certifies an acceptance.

    The seed is usable when all primary fields and a mesh exist. If a
    certificate records the state, matching hashes make it ``verified``;
    changed hashes leave the files usable as a plain initial field but unverified.
    """
    state = state_identity(state_dir)
    usable = not state["missing_fields"] and state["mesh"]["present"]
    recorded = ((certificate or {}).get("body") or {}).get("state") or {}
    verified = None
    changed = []
    if recorded.get("fields"):
        changed = sorted(name for name in set(recorded["fields"]) | set(state["fields"])
                         if recorded["fields"].get(name) != state["fields"].get(name))
        if (recorded.get("mesh") or {}).get("directory_digest") != state["mesh"]["directory_digest"]:
            changed.append("polyMesh")
        verified = not changed
    return {"usable": bool(usable), "verified_against_certificate": verified, "changed": changed,
            "missing_fields": state["missing_fields"], "role": "initial_field_only",
            "is_acceptance_certificate": False, "state_sha256": state["sha256"]}
