#!/usr/bin/env python3
"""Effective recipe of the Mantle mesh backend (MESH_BACKEND=mantle).

Single source of every Mantle setting used by mesh/generate_mantle_mesh.sh,
mesh/mantle/mesh_mantle.py and the model identity (post/topology/identity.py).
Standard library only.

Refinement offset k (MANTLE_REFINEMENT_OFFSET, 0, 1 or 2) divides every
near-body size by 2**k, as in studies/cfd_validity/mantle_family.py: wall
cell, first layer cell, layer stack, wake band and the size gradient. The
0.25 m far-field cell of the reference inner block (-8..12 x -6..6 m) is
unchanged, so the Mantle outer edge stitches perfectly onto the graded
blockMesh ring that extends the domain to +-MESH_DOMAIN_HALF m (default 100).
Offset -1 is refused: Mantle leaves an arrowhead cell at the blunt main
trailing edge there (CFD-validity study, December 2026).

The recipe digest covers the effective parameters, the domain and the bytes
of every file of the backend (vendored Mantle source included). It changes
whenever any of them changes, so a certificate never survives a recipe edit.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCHEMA_VERSION = 1
INNER_DOMAIN_M = (-8.0, 12.0, -6.0, 6.0)   # reference inner block: x0, x1, y0, y1
INNER_CELLS = (80, 48)                     # 0.25 m lattice of the reference blockMesh
BASE_CELL_M = 0.25
ROOT_SIZE_M = 4.0                          # 5 x 3 quadtree roots tile the inner block
SPAN_M = 0.1
N_LAYERS = 3
GROWTH = 1.25
FIRST_CELL_BASE_M = 0.00075
WAKE_BOX_X_MAX_M = 4.00
GRIDRES = 12.0
RING_GROWTH = 1.12
SUPPORTED_OFFSETS = (0, 1, 2)
# Base size gradient before the 2**-k scaling. +2 needs a faster gradient so
# that the Mantle outer edge still reaches 0.25 m (perfect stitch): 0.20 ->
# effective 0.05 meshed cleanly in the study (studies/cfd_validity/quick_mfix.sh).
DEFAULT_GRADE = {0: 0.18, 1: 0.18, 2: 0.20}
DEFAULT_DOMAIN_HALF = "100"
REFERENCE_DOMAIN = "reference"
SOURCE_FILES = (
    "mesh/generate_mantle_mesh.sh",
    "mesh/mantle/recipe.py",
    "mesh/mantle/mesh_mantle.py",
    "mesh/mantle/ring_blockmesh.py",
    "mesh/mantle/createPatchDict.ring",
    "mesh/mantle/vendor/sfhm2d_v7.py",
)
PROVENANCE_FILE = "mesh/mantle/vendor/PROVENANCE.json"


def canonical_json(value) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def sha256_file(path):
    path = Path(path)
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None


def parse_offset(value):
    text = str(value).strip()
    try:
        offset = int(text[1:] if text.startswith("+") else text)
    except ValueError:
        raise ValueError(f"MANTLE_REFINEMENT_OFFSET must be 0, 1 or 2; got {value!r}") from None
    if offset == -1:
        raise ValueError("MANTLE_REFINEMENT_OFFSET=-1 is not supported: Mantle leaves an arrowhead cell "
                         "at the blunt main trailing edge (CFD-validity study, December 2026)")
    if offset not in SUPPORTED_OFFSETS:
        raise ValueError(f"MANTLE_REFINEMENT_OFFSET must be 0, 1 or 2; got {value!r}")
    return offset


def parse_domain_half(value):
    """Half size of the square outer domain in metres, or None for the reference inner block alone."""
    text = str(value if value not in (None, "") else DEFAULT_DOMAIN_HALF).strip()
    if text == REFERENCE_DOMAIN:
        return None
    try:
        half = float(text)
    except ValueError:
        raise ValueError(f"MESH_DOMAIN_HALF must be a number of metres or '{REFERENCE_DOMAIN}'; got {value!r}") from None
    limit = max(abs(INNER_DOMAIN_M[0]), INNER_DOMAIN_M[1], abs(INNER_DOMAIN_M[2]), INNER_DOMAIN_M[3])
    if not math.isfinite(half) or half <= limit:
        raise ValueError(f"MESH_DOMAIN_HALF must exceed the {limit:g} m reference inner block; got {value!r}")
    return half


def parse_grade(value, offset):
    if value in (None, ""):
        return DEFAULT_GRADE[offset]
    try:
        grade = float(value)
    except ValueError:
        raise ValueError(f"MANTLE_GRADE must be a positive number; got {value!r}") from None
    if not math.isfinite(grade) or grade <= 0.0:
        raise ValueError(f"MANTLE_GRADE must be a positive number; got {value!r}")
    return grade


def parameters(offset, grade=None):
    """Effective Mantle settings at refinement offset ``offset`` (sizes in metres)."""
    k = parse_offset(offset)
    factor = 2.0 ** -k
    h_wall = BASE_CELL_M / 2 ** (6 + k)
    h_wake = BASE_CELL_M / 2 ** (3 + k)
    first = FIRST_CELL_BASE_M * factor
    layer_total = first * sum(GROWTH ** i for i in range(N_LAYERS))
    grade_base = parse_grade(grade, k)
    lmin = round(math.log2(ROOT_SIZE_M / BASE_CELL_M))
    lmax = round(math.log2(ROOT_SIZE_M / h_wall))
    assert ROOT_SIZE_M / 2 ** lmax == h_wall and ROOT_SIZE_M / 2 ** lmin == BASE_CELL_M
    mantle_args = {
        "geom": "two_element", "delta": layer_total, "nlayers": N_LAYERS, "growth": GROWTH,
        "hwall": h_wall, "domain": ROOT_SIZE_M, "lmin": lmin, "lmax": lmax, "gridres": GRIDRES,
        "snap": 0.25, "dz": SPAN_M, "variable": False, "smooth": 0, "plot": False, "shell": "eikonal",
        "tmax": 1.5, "maxretry": 8, "layers": "yplus", "dy0": first, "clean": True, "bridge": 5.0,
        "fan_grade": 2.5, "grade": grade_base * factor, "wake_len": WAKE_BOX_X_MAX_M - 1.06,
        "wake_dir": 0.0, "wake_h": h_wake, "wake_growth": 0.0, "wake_src_xmin": 0.9, "su2": False,
    }
    return {"offset": k, "size_factor": factor, "H_WALL": h_wall, "H_WAKE": h_wake, "FIRST_CELL": first,
            "LAYER_TOTAL": layer_total, "N_LAYERS": N_LAYERS, "GROWTH": GROWTH, "grade_base": grade_base,
            "grade_effective": grade_base * factor, "LMIN": lmin, "LMAX": lmax,
            "root_size_m": ROOT_SIZE_M, "roots": [round((INNER_DOMAIN_M[1] - INNER_DOMAIN_M[0]) / ROOT_SIZE_M),
                                                   round((INNER_DOMAIN_M[3] - INNER_DOMAIN_M[2]) / ROOT_SIZE_M)],
            "mantle_args": mantle_args}


def domain(domain_half):
    half = parse_domain_half(domain_half)
    return {"inner_m": list(INNER_DOMAIN_M), "inner_cells": list(INNER_CELLS), "base_cell_m": BASE_CELL_M,
            "span_m": SPAN_M, "kind": REFERENCE_DOMAIN if half is None else "graded_ring_stitched",
            "half_size_m": half, "ring_growth": None if half is None else RING_GROWTH,
            "outer_patch": "inout", "symmetry_patch": "sym", "wall_patches": ["main", "flap"]}


def sources(case_dir=ROOT):
    root = Path(case_dir)
    return {name: sha256_file(root / name) for name in SOURCE_FILES}


def verify_vendored_source(case_dir=ROOT):
    """Raise unless the vendored Mantle files match PROVENANCE.json; return the provenance."""
    root = Path(case_dir)
    provenance = json.loads((root / PROVENANCE_FILE).read_text())
    vendor = root / Path(PROVENANCE_FILE).parent
    for name, expected in provenance["files"].items():
        actual = sha256_file(vendor / name)
        if actual != expected:
            raise RuntimeError(f"vendored Mantle file {name} has sha256 {actual}, PROVENANCE.json records {expected}")
    return provenance


def recipe_record(case_dir=ROOT, offset=0, domain_half=None, grade=None):
    """mesh_refinement.json of a Mantle mesh: offset, effective settings, domain, sources, digest."""
    root = Path(case_dir)
    params = parameters(offset, grade)
    dom = domain(domain_half)
    files = sources(root)
    missing = sorted(name for name, value in files.items() if value is None)
    try:
        provenance = json.loads((root / PROVENANCE_FILE).read_text())
        upstream = {key: provenance.get(key) for key in ("upstream_url", "upstream_commit",
                                                         "upstream_archive_sha256", "upstream_path")}
    except (OSError, ValueError):
        upstream = None
        missing.append(PROVENANCE_FILE)
    digest = None if missing else hashlib.sha256(canonical_json(
        {"backend": "mantle", "parameters": params, "domain": dom, "sources": files})).hexdigest()
    return {"schema_version": SCHEMA_VERSION, "mesh_backend": "mantle",
            "mesh_refinement_level_offset": params["offset"], "mantle_refinement_offset": params["offset"],
            "parameters": params, "domain": dom, "sources": files, "mantle_upstream": upstream,
            "missing_sources": missing, "recipe_sha256": digest}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--offset", default="0")
    parser.add_argument("--domain-half", default=DEFAULT_DOMAIN_HALF)
    parser.add_argument("--grade", default="")
    parser.add_argument("--case-dir", type=Path, default=ROOT)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    try:
        record = recipe_record(args.case_dir, args.offset, args.domain_half, args.grade)
    except ValueError as error:
        print(error, file=sys.stderr)
        return 2
    if record["recipe_sha256"] is None:
        print("Mantle recipe sources are missing: " + ", ".join(record["missing_sources"]), file=sys.stderr)
        return 3
    text = json.dumps(record, indent=2) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text)
    print(text, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
