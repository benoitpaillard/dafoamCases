#!/usr/bin/env python3
"""Freeze compact mesh-family fixtures from the saved c1 and control evidence.

Reads the git-ignored ``logs/analysis`` trees once and writes
``post/fixtures/topology_identity/mesh_families.json``: for every c1 candidate
and the +/-3 mm pair, a verbatim excerpt of the mesher log (patch table, explicit
feature-edge passes, checkMesh counts) with the SHA-256 of the full log, plus the
exact mesh hashes of the October 5 control mesh. Unit tests use the fixture, so
they do not depend on the untracked analysis directories.

Usage: python3 post/topology/build_family_fixtures.py
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "post"))

from topology import identity  # noqa: E402

C1 = ROOT / "logs/analysis/joint_continuation_c1_20261008"
CANDIDATES = C1 / "evidence/stages/current_joint_run_20261008T165324Z/01_joint/remesh_validation/candidates"
PAIR = ROOT / "logs/analysis/topology_perturbation_pair_20261008/evidence"
CONTROL_POLY = ROOT / "logs/analysis/refinement_meshes_20261008/evidence/offset_0/polyMesh"
CONTROL_CAD = CANDIDATES / "shape_baseline/cad"
OUTPUT = ROOT / "post/fixtures/topology_identity/mesh_families.json"

KEEP = re.compile(r"^\s*(Exec\s+: checkMesh|cells:|hexahedra:|prisms:|polyhedra:|Mesh non-orthogonality Max|"
                  r"Max skewness|Max aspect ratio|Marked for refinement due to explicit features|"
                  r"Checking patch topology)")


def finding_family_by_cells(cells):
    """Family by the cell-count bands of findings sections 20-21 (independent of wall faces)."""
    for name, (low, high) in {"A": (17000, 17110), "B": (17540, 17610), "C": (15800, 16000),
                              "D": (15300, 15500)}.items():
        if low <= cells <= high:
            return name
    return None


def excerpt(text):
    """Feature-edge passes, then the final checkMesh counts/quality lines and its patch table."""
    marks = [line for line in text.splitlines() if line.startswith("Marked for refinement due to explicit features")]
    lines = text[text.rfind("Exec   : checkMesh"):].splitlines()
    kept = [lines[0]] + [line for line in lines[1:] if KEEP.match(line) and not line.startswith("Checking patch")]
    table = next(i for i, line in enumerate(lines) if line.startswith("Checking patch topology"))
    return "\n".join(marks + kept + lines[table:table + 8]) + "\n"


def case_entry(name, log_path, source_note, group=None):
    text = log_path.read_text(errors="replace")
    short = excerpt(text)
    fingerprint = identity.family_fingerprint(mesh_log=text, offset=0)
    return {"name": name, "source": {"path": str(log_path.relative_to(ROOT)),
                                     "sha256": hashlib.sha256(log_path.read_bytes()).hexdigest(),
                                     "note": source_note},
            "c1_cell_group": group, "cells": fingerprint["cells"], "wall_faces_2d": fingerprint["wall_faces_2d"],
            "first_feature_marked_cells": fingerprint["refinement"]["first_feature_marked_cells"],
            "finding_family_by_cells": finding_family_by_cells(fingerprint["cells"]),
            "log_excerpt": short}


def main():
    analysis = json.loads((C1 / "analysis.json").read_text())
    groups = {name: group for group, names in analysis["mesh_families"].items() for name in names}
    cases = [case_entry("c1/" + path.name, path / "mesh.log", "c1 candidate fresh-mesh validation", groups.get(path.name))
             for path in sorted(CANDIDATES.iterdir()) if (path / "mesh.log").is_file()]
    for label in ("p3mm", "m3mm"):
        log = PAIR / f"topology_perturb_main_{label}/candidate/mesh.log"
        cases.append(case_entry(f"pair/{label}", log, "finding 21 +/-3 mm main[10] fresh mesh"))
    mesh = identity.mesh_identity(CONTROL_POLY)
    control = {
        "name": "snappy_control_20261005 (refinement_meshes offset_0)",
        "mesh": {key: mesh[key] for key in ("directory_digest", "coordinates_sha256", "faces_sha256", "owner_sha256",
                                            "neighbour_sha256", "connectivity_sha256", "boundary_sha256", "format",
                                            "counts", "patches", "sha256")},
        "part_files": {item.name: hashlib.sha256(item.read_bytes()).hexdigest()
                       for item in sorted(CONTROL_POLY.iterdir()) if item.is_file()
                       and item.name.split(".")[0] in identity.POLY_PARTS},
        "source": str(CONTROL_POLY.relative_to(ROOT)),
        "cad_fit_max_m": identity.family_fingerprint(poly_dir=CONTROL_POLY, cad_dir=CONTROL_CAD, offset=0)["cad_fit"],
    }
    record = {"schema_version": 1,
              "purpose": "Frozen family-fingerprint inputs for post/test_topology_identity.py",
              "family_table": identity.FAMILY_TABLE_SOURCE, "control": control, "cases": cases}
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(record, indent=1) + "\n")
    print(f"wrote {OUTPUT.relative_to(ROOT)}: {len(cases)} cases, {OUTPUT.stat().st_size} bytes")


if __name__ == "__main__":
    main()
