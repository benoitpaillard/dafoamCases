#!/usr/bin/env python3
"""Model identity, topology-family diagnostics and acceptance-certificate qualification (T04).

Real data enter through ``fixtures/topology_identity/mesh_families.json``: verbatim
excerpts of the c1 candidate and +/-3 mm mesher logs (SHA-256 of each full log) and
the exact hashes of the October 5 control mesh. Synthetic ASCII polyMeshes test
what the saved evidence cannot: coordinate drift and equal-count meshes with
different connectivity.
"""

from __future__ import annotations

import contextlib
import copy
import gzip
import hashlib
import io
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import test_validation_recovery as legacy_cache
import validation_recovery
import workflow_steps
from topology import identity as ident

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = json.loads((Path(__file__).resolve().parent / "fixtures/topology_identity/mesh_families.json").read_text())
CASES = {case["name"]: case for case in FIXTURE["cases"]}
CONTROL_DIGEST = "0bdba560ca08af6603c294d9053a730ef2c9825c2b6c4f2962aea799e760db2a"
HEX64 = 64


# -- synthetic ASCII polyMesh -------------------------------------------------

def foam_header(cls, obj, note=None, fmt="ascii"):
    extra = f'    note        "{note}";\n' if note else ""
    return ("FoamFile\n{\n    version     2.0;\n    format      " + fmt + ";\n    class       " + cls
            + ";\n" + extra + '    location    "constant/polyMesh";\n    object      ' + obj + ";\n}\n\n")


def wall_mesh(drift=0.0, rotate_face=None, owner_swap=None, extra_main=0):
    """One-cell-thick wall strips: 12(+extra) main faces, 6 flap faces and one back-plane face."""
    points, faces, patches = [], [], []

    def strip(name, count, x0, y0, dx, dy):
        start = len(faces)
        for i in range(count):
            base = len(points)
            x, y = x0 + i * dx, y0 + i * dy
            points.extend([(x, y, 0.0), (x + dx, y + dy, 0.0), (x + dx, y + dy, 0.1), (x, y, 0.1)])
            faces.append([base, base + 1, base + 2, base + 3])
        patches.append((name, "wall", count, start))

    strip("main", 12 + extra_main, 0.0, 0.0, 0.05, 0.002)
    strip("flap", 6, 0.77, -0.04, 0.05, -0.01)
    start = len(faces)
    base = len(points)
    points.extend([(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)])
    faces.append([base, base + 1, base + 2, base + 3])
    patches.append(("sym", "symmetry", 1, start))
    if drift:
        points[3] = (points[3][0] + drift, points[3][1], points[3][2])
    if rotate_face is not None:
        faces[rotate_face] = faces[rotate_face][1:] + faces[rotate_face][:1]
    owner = list(range(len(faces)))
    if owner_swap:
        owner[owner_swap[0]], owner[owner_swap[1]] = owner[owner_swap[1]], owner[owner_swap[0]]
    return points, faces, owner, patches


def write_poly(directory, mesh, gz=False, fmt="ascii", location="constant/polyMesh"):
    points, faces, owner, patches = mesh
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    note = f"nPoints:{len(points)}  nCells:{len(owner)}  nFaces:{len(faces)}  nInternalFaces:0"
    texts = {
        "points": foam_header("vectorField", "points", fmt=fmt) + f"{len(points)}\n(\n"
        + "".join("(" + " ".join(repr(float(c)) for c in p) + ")\n" for p in points) + ")\n",
        "faces": foam_header("faceList", "faces", fmt=fmt) + f"{len(faces)}\n(\n"
        + "".join(f"{len(f)}(" + " ".join(map(str, f)) + ")\n" for f in faces) + ")\n",
        "owner": foam_header("labelList", "owner", note, fmt=fmt) + f"{len(owner)}\n(\n"
        + "".join(f"{o}\n" for o in owner) + ")\n",
        "neighbour": foam_header("labelList", "neighbour", note, fmt=fmt) + "0\n(\n)\n",
        "boundary": foam_header("polyBoundaryMesh", "boundary", fmt=fmt) + f"{len(patches)}\n(\n"
        + "".join(f"    {n}\n    {{\n        type            {t};\n        nFaces          {c};\n"
                 f"        startFace       {s};\n    }}\n" for n, t, c, s in patches) + ")\n",
    }
    for name, text in texts.items():
        text = text.replace('location    "constant/polyMesh"', f'location    "{location}"')
        if gz:
            (directory / (name + ".gz")).write_bytes(gzip.compress(text.encode(), mtime=0))
        else:
            (directory / name).write_text(text)
    return directory


def excerpt_fingerprint(name, **kwargs):
    return ident.family_fingerprint(mesh_log=CASES[name]["log_excerpt"], offset=0, **kwargs)


# -- synthetic working case and cached validation -----------------------------

POLICY = {"reference": {"checkpoint": "snappy_control_20261005", "cl": {"value": 3.394693148763606},
                        "mesh_digest": CONTROL_DIGEST}}


def make_case(root):
    """A minimal working case: real dictionaries and snappy generator, synthetic policy/solver records."""
    root = Path(root)
    properties = tuple(name for name in ident.FLOW_PROPERTY_FILES if (ROOT / name).is_file())
    for name in ident.FLOW_FILES + properties + ("system/decomposeParDict",) + ident.RECIPE_INPUT_FILES + ("system/snappyHexMeshDict",):
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / name, root / name)
    shutil.copytree(ROOT / "0.orig", root / "0.orig")
    shutil.copytree(ROOT / "reference/analytic_cad", root / "reference/analytic_cad")
    (root / "mesh").mkdir()
    shutil.copy(ROOT / "mesh/snappy_refinement.py", root / "mesh/snappy_refinement.py")
    (root / "studies/adaptive_topology").mkdir(parents=True)
    (root / "studies/adaptive_topology/policy_frozen.json").write_text(json.dumps(POLICY))
    (root / "handoff").mkdir()
    (root / "handoff/environment.json").write_text(json.dumps({"image": {"Id": "sha256:" + "9" * 64}}))
    return root


def write_geometry(directory, tag="a"):
    directory = Path(directory)
    for relative in ident.CAD_FILES + (ident.FFD_FILE,):
        (directory / relative).parent.mkdir(parents=True, exist_ok=True)
        (directory / relative).write_text(f"{relative} {tag}\n")


def make_candidate(root, case, validated_cl=3.3946931):
    """Validated snappy cache (offset 0) with the mesher's archived record; no certificate yet."""
    root = Path(root)
    source, base, baseline = root / "source", root / "base", root / "baseline.json"
    write_geometry(source)
    write_geometry(base)
    write_poly(source / "case_state/polyMesh", wall_mesh())
    shutil.copytree(source / "case_state/polyMesh", case / "constant/polyMesh")
    (source / "case_state/0").mkdir(parents=True)
    for name in ident.SEED_FIELDS:
        (source / "case_state/0" / name).write_text(f"{name} field\n")
    (source / "mesh.log").write_text("Exec   : snappyHexMesh -overwrite\n")
    (source / "profile_regularity.json").write_text("{}")
    module = ident._load_snappy_refinement(case)
    record = module.build(case / "system/snappyHexMeshDict", 0, root / "unused_dict")
    (source / "mesh_refinement.json").write_text(json.dumps(record))
    (source / "validation.json").write_text(json.dumps({
        "restartable": True, "validated": True, "adjoint_succeeded": True, "adjoint_required": True,
        "adjoint_status": "passed", "validated_cl": validated_cl, "candidate_iteration": "base",
        "primary_capture": {"validated": True}}))
    baseline.write_text(json.dumps({"CL": validated_cl}))
    return source, base, case / "constant/polyMesh", baseline


class CaseTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.case = make_case(self.root / "case")
        environment = {key: value for key, value in os.environ.items()
                       if key not in ("SOLVER_IMAGE_ID", "PRIMARY_CAPTURE_CL_TOLERANCE", "ACCEPTANCE_CERTIFICATE_POLICY")}
        patcher = mock.patch.dict(os.environ, environment, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def candidate(self):
        return make_candidate(self.root, self.case)

    def decision(self, paths, **kwargs):
        return validation_recovery.baseline_cache_decision(*paths[:4], 0.002, "snappy", 0, active_case_dir=self.case, **kwargs)


# -- 1. fixtures: A/B/C/D and the control ------------------------------------

class SavedFamilies(unittest.TestCase):
    def test_fixture_records_source_hashes(self):
        self.assertGreaterEqual(len(CASES), 27)
        for case in CASES.values():
            self.assertEqual(len(case["source"]["sha256"]), HEX64, case["name"])
            self.assertTrue(case["source"]["path"].startswith("logs/analysis/"), case["name"])
        for case in CASES.values():
            path = ROOT / case["source"]["path"]
            if path.is_file():
                self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), case["source"]["sha256"], case["name"])

    def test_all_four_families_are_detected_from_wall_faces(self):
        """Labels from 2-D wall faces agree with the independent cell-count bands of findings 20-21."""
        found = {}
        for name, case in CASES.items():
            fingerprint = excerpt_fingerprint(name)
            self.assertEqual(fingerprint["cells"], case["cells"], name)
            self.assertEqual(fingerprint["wall_faces_2d"], case["wall_faces_2d"], name)
            label = fingerprint["classification"]["label"]
            self.assertEqual(label, case["finding_family_by_cells"], f"{name}: {fingerprint['wall_faces_2d']}")
            found.setdefault(label, []).append(name)
        self.assertEqual(sorted(found), ["A", "B", "C", "D"])
        self.assertIn("c1/shape_baseline", found["A"])
        self.assertIn("c1/interpolation_6_0p0703", found["D"])
        self.assertIn("pair/p3mm", found["A"])   # +3 mm stayed in the reference family
        self.assertIn("pair/m3mm", found["D"])   # -3 mm switched to D

    def test_control_is_family_a_with_the_reference_digest(self):
        control = FIXTURE["control"]
        self.assertEqual(control["mesh"]["directory_digest"], CONTROL_DIGEST)
        policy = json.loads((ROOT / "tasks/adaptive_topology/policy.json").read_text())
        self.assertEqual(policy["reference"]["mesh_digest"], control["mesh"]["directory_digest"])
        self.assertEqual({k: v["nFaces"] for k, v in control["mesh"]["patches"].items() if k in ("main", "flap")},
                         {"main": 417, "flap": 99})
        self.assertEqual(control["mesh"]["counts"]["cells"], 17096)
        self.assertEqual(control["mesh"]["format"], "ascii")
        # CAD-to-wall deviation of the snapped reference wall: a recorded diagnostic, in metres.
        self.assertLess(control["cad_fit_max_m"]["main"]["max_m"], 1e-6)
        poly = ROOT / control["source"]
        if poly.is_dir():
            recomputed = ident.mesh_identity(poly)
            for key, value in control["mesh"].items():
                self.assertEqual(recomputed[key], value, key)
            for name, digest in control["part_files"].items():
                self.assertEqual(hashlib.sha256((poly / name).read_bytes()).hexdigest(), digest, name)

    def test_fingerprint_records_what_it_can_and_names_unknowns(self):
        fingerprint = excerpt_fingerprint("c1/shape_baseline")
        self.assertEqual(fingerprint["refinement"]["first_feature_marked_cells"], 9)
        self.assertEqual(fingerprint["refinement"]["feature_marked_cells_per_pass"][:3], [9, 24, 40])
        self.assertEqual(fingerprint["cell_types"]["polyhedra"], 892)
        self.assertEqual(fingerprint["quality"]["max_non_orthogonality_deg"], 39.5127972646)
        # a log excerpt has no polyMesh: geometry-dependent diagnostics are unknown, not invented
        for key in ("te_slot_resolution", "cad_fit", "layers"):
            self.assertIsNone(fingerprint[key], key)
            self.assertIn(key, fingerprint["unknown"])
        self.assertTrue(fingerprint["classification"]["diagnostic_only"])
        self.assertFalse(fingerprint["classification"]["proves_accuracy"])

    def test_same_label_is_not_equivalence_or_accuracy(self):
        a, b = excerpt_fingerprint("c1/shape_baseline"), excerpt_fingerprint("c1/interpolation_4_0p5000")
        comparison = ident.compare_families(a, b)
        self.assertTrue(comparison["same_label"])
        self.assertFalse(comparison["counts_equal"])           # 17096 vs 17078 cells
        self.assertIsNone(comparison["exact_mesh_match"])      # no digests: unknown, not "equal"
        self.assertFalse(comparison["equivalence_proven"])
        self.assertFalse(comparison["accuracy_proven"])
        self.assertIn("equal labels or counts are not mesh equivalence", comparison["warnings"])
        across = ident.compare_families(a, excerpt_fingerprint("pair/m3mm"))
        self.assertFalse(across["same_label"])
        self.assertEqual((across["label_a"], across["label_b"]), ("A", "D"))

    def test_unclassified_cases_are_not_forced_into_a_family(self):
        fingerprint = excerpt_fingerprint("c1/shape_baseline")
        outside = dict(fingerprint, wall_faces_2d={"main": 834, "flap": 298})
        self.assertEqual(ident.classify_family(outside)["state"], "unclassified")  # an offset +1 mesh
        self.assertEqual(ident.classify_family(dict(fingerprint, offset=1))["label"], None)
        self.assertEqual(ident.classify_family(dict(fingerprint, wall_faces_2d=None))["label"], None)
        unknown_offset = ident.classify_family(dict(fingerprint, offset=None))
        self.assertEqual(unknown_offset["label"], "A")
        self.assertTrue(unknown_offset["caveats"])
        conflict = dict(fingerprint, conflicts=["cells: mesh log 1 vs polyMesh 2"])
        self.assertIsNone(ident.classify_family(conflict)["label"])


# -- 2. exact mesh identity: drift and equal-count connectivity ---------------

class MeshIdentity(CaseTestCase):
    def write(self, name, **kwargs):
        return write_poly(self.root / name, wall_mesh(**{k: v for k, v in kwargs.items() if k in
                                                         ("drift", "rotate_face", "owner_swap", "extra_main")}),
                          gz=kwargs.get("gz", False))

    def test_hashes_are_exact_and_separate(self):
        a = ident.mesh_identity(self.write("a"))
        self.assertEqual(a["counts"], {"points": 76, "cells": 19, "faces": 19, "internal_faces": 0})
        self.assertEqual({k: v["nFaces"] for k, v in a["patches"].items()}, {"main": 12, "flap": 6, "sym": 1})
        self.assertEqual(a["unknown"], [])
        for key in ("coordinates_sha256", "connectivity_sha256", "boundary_sha256", "directory_digest", "sha256"):
            self.assertEqual(len(a[key]), HEX64, key)
        self.assertEqual(a["directory_digest"], validation_recovery.content_digest(self.root / "a"))
        self.assertEqual(ident.mesh_identity(self.write("again"))["sha256"], a["sha256"])  # deterministic

    def test_gzip_copy_has_equal_part_hashes_but_not_the_restart_digest(self):
        plain, packed = ident.mesh_identity(self.write("plain")), ident.mesh_identity(self.write("packed", gz=True))
        for key in ("coordinates_sha256", "connectivity_sha256", "boundary_sha256"):
            self.assertEqual(plain[key], packed[key], key)
        self.assertNotEqual(plain["directory_digest"], packed["directory_digest"])

    def test_header_location_does_not_enter_part_hashes(self):
        write_poly(self.root / "moved", wall_mesh(), location="0/polyMesh")
        self.assertEqual(ident.mesh_identity(self.write("home"))["coordinates_sha256"],
                         ident.mesh_identity(self.root / "moved")["coordinates_sha256"])

    def test_missing_parts_stay_unknown(self):
        directory = self.write("partial")
        (directory / "owner").unlink()
        result = ident.mesh_identity(directory)
        self.assertIn("owner", result["unknown"])
        self.assertIsNone(result["connectivity_sha256"])
        self.assertIsNone(result["sha256"])
        self.assertIsNone(ident.mesh_identity(self.root / "absent")["sha256"])

    def test_one_picometre_drift_is_negligible_for_family_but_never_an_exact_match(self):
        a, b = self.write("a"), self.write("drift", drift=1e-12)
        comparison = ident.compare_poly_meshes(a, b)
        self.assertEqual(comparison["classification"], "negligible_coordinate_drift")
        self.assertAlmostEqual(comparison["max_coordinate_delta_m"], 1e-12, delta=1e-13)
        self.assertIs(comparison["exact_restart_digest_match"], False)
        self.assertTrue(comparison["same_connectivity"] and comparison["same_boundary"])
        ia, ib = ident.mesh_identity(a), ident.mesh_identity(b)
        self.assertNotEqual(ia["sha256"], ib["sha256"])
        self.assertEqual(ia["connectivity_sha256"], ib["connectivity_sha256"])
        # a larger move is a real change, and the tolerance is explicit
        self.assertEqual(ident.compare_poly_meshes(a, self.write("moved", drift=1e-6))["classification"], "coordinate_change")
        self.assertEqual(ident.compare_poly_meshes(a, b, tolerance_m=1e-15)["classification"], "coordinate_change")
        self.assertEqual(ident.compare_poly_meshes(a, self.write("same"))["classification"], "identical")

    def test_drifted_mesh_never_matches_an_exact_certificate(self):
        paths = self.candidate()
        validation_recovery.issue_acceptance_certificate(paths[0], self.case)
        shutil.rmtree(paths[0] / "case_state/polyMesh")
        write_poly(paths[0] / "case_state/polyMesh", wall_mesh(drift=1e-12))
        certificate, _ = ident.load_certificate(paths[0] / "acceptance_certificate.json")
        cached = {"component_sha256": {"cad": ident.cad_identity(paths[0])["sha256"],
                                       "ffd": ident.ffd_identity(paths[0])["sha256"],
                                       "mesh": ident.mesh_identity(paths[0] / "case_state/polyMesh")["sha256"]}}
        target = ident.collect_model_identity(self.case, offset=0, cad_dir=paths[1], mesh_dir=paths[2],
                                              policy_extra={"primary_capture_cl_tolerance": 0.002})
        decision = ident.certificate_decision(certificate, target, source=cached)
        self.assertFalse(decision["valid"])
        self.assertIn("mesh", decision["stale_files"])   # the cached files no longer match what was certified
        drifted = ident.collect_model_identity(self.case, offset=0, cad_dir=paths[1], mesh_dir=paths[0] / "case_state/polyMesh",
                                               policy_extra={"primary_capture_cl_tolerance": 0.002})
        decision = ident.certificate_decision(certificate, drifted, source=cached)
        self.assertEqual(decision["components"]["mesh"], "mismatch")
        self.assertFalse(decision["valid"])

    def test_equal_counts_with_different_connectivity_are_not_equivalent(self):
        a = self.write("a")
        b = self.write("rotated", rotate_face=3)
        c = self.write("swapped", owner_swap=(1, 2))
        ia, ib, ic = (ident.mesh_identity(p) for p in (a, b, c))
        self.assertEqual(ia["counts"], ib["counts"])
        self.assertEqual(ia["patches"], ib["patches"])
        self.assertNotEqual(ia["connectivity_sha256"], ib["connectivity_sha256"])
        self.assertNotEqual(ia["connectivity_sha256"], ic["connectivity_sha256"])
        self.assertEqual(ident.compare_poly_meshes(a, b)["classification"], "topology_change")
        self.assertEqual(ident.compare_poly_meshes(a, c)["classification"], "topology_change")
        fa, fb = (ident.family_fingerprint(poly_dir=p, offset=0) for p in (a, b))
        comparison = ident.compare_families(fa, fb)
        self.assertTrue(comparison["counts_equal"])
        self.assertIs(comparison["connectivity_equal"], False)
        self.assertIs(comparison["exact_mesh_match"], False)
        self.assertFalse(comparison["equivalence_proven"])
        self.assertIn("equal cell and wall-face counts with different connectivity", comparison["warnings"])

    def test_family_label_alone_cannot_stand_in_for_connectivity(self):
        """Two meshes carrying the same A label and counts, but different connectivity hashes."""
        base = excerpt_fingerprint("c1/shape_baseline")
        one = dict(base, mesh={"directory_digest": "d" * 64, "connectivity_sha256": "1" * 64})
        two = dict(base, mesh={"directory_digest": "e" * 64, "connectivity_sha256": "2" * 64})
        comparison = ident.compare_families(one, two)
        self.assertTrue(comparison["same_label"] and comparison["counts_equal"])
        self.assertFalse(comparison["equivalence_proven"])
        same = ident.compare_families(one, dict(one))
        self.assertTrue(same["equivalence_proven"])
        self.assertFalse(same["accuracy_proven"])  # exact equality still says nothing about accuracy

    def test_wall_geometry_reports_te_slot_resolution_and_cad_fit(self):
        poly = self.write("geometry")
        cad = self.root / "cad"
        cad.mkdir()
        points, faces, _, _ = wall_mesh()
        for name, count in (("main", 12), ("flap", 6)):
            ring = [points[4 * i][:2] for i in range(count)] if name == "main" else \
                [points[4 * (12 + i)][:2] for i in range(count)]
            last = points[4 * (count - 1) + 1] if name == "main" else points[4 * (12 + count - 1) + 1]
            ring.append(last[:2])
            (cad / f"{name}.dat").write_text(name + "\n" + "\n".join(f"{x!r} {y!r}" for x, y in ring) + "\n")
        fingerprint = ident.family_fingerprint(poly_dir=poly, cad_dir=cad, offset=0)
        resolution = fingerprint["te_slot_resolution"]
        self.assertEqual(set(resolution["windows"]), {"main_te", "flap_te", "slot"})
        self.assertAlmostEqual(resolution["windows"]["main_te"]["min_face_length_m"], (0.05 ** 2 + 0.002 ** 2) ** 0.5, places=9)
        self.assertGreater(resolution["slot_gap_m"], 0.0)
        self.assertLess(fingerprint["cad_fit"]["main"]["max_m"], 1e-12)
        # a CAD profile that is not in mesh coordinates is reported unknown, never fitted
        (cad / "main.dat").write_text("main\n5.0 5.0\n6.0 5.0\n7.0 5.0\n")
        misplaced = ident.family_fingerprint(poly_dir=poly, cad_dir=cad, offset=0)
        self.assertNotIn("main", misplaced["cad_fit"])
        self.assertTrue(any("main.dat is not in the mesh coordinates" in text for text in misplaced["unknown"]))

    def test_binary_polymesh_has_exact_hashes_but_unknown_geometry(self):
        directory = write_poly(self.root / "binary", wall_mesh(), fmt="binary")
        result = ident.mesh_identity(directory)
        self.assertEqual(result["format"], "binary")
        self.assertIsNotNone(result["sha256"])
        fingerprint = ident.family_fingerprint(poly_dir=directory, offset=0)
        self.assertIsNone(fingerprint["te_slot_resolution"])
        self.assertIn("polyMesh is missing or not ASCII", fingerprint["unknown"])
        other = write_poly(self.root / "binary2", wall_mesh(drift=1e-12), fmt="binary")
        comparison = ident.compare_poly_meshes(directory, other)
        self.assertEqual(comparison["classification"], "unknown")

    def test_log_and_mesh_conflicts_are_not_classified(self):
        fingerprint = ident.family_fingerprint(mesh_log=CASES["c1/shape_baseline"]["log_excerpt"],
                                               poly_dir=self.write("a"), offset=0)
        self.assertTrue(fingerprint["conflicts"])
        self.assertIsNone(fingerprint["classification"]["label"])


# -- 3. identity components ---------------------------------------------------

class Components(CaseTestCase):
    def test_every_required_component_is_explicit(self):
        paths = self.candidate()
        identity = ident.collect_model_identity(self.case, offset=0, cad_dir=paths[1], mesh_dir=paths[2])
        self.assertEqual(set(identity["components"]), set(ident.REQUIRED_COMPONENTS))
        self.assertEqual(identity["unknown"], [])
        for name in ident.REQUIRED_COMPONENTS:
            self.assertEqual(len(identity["component_sha256"][name]), HEX64, name)
        self.assertEqual(identity["components"]["solver"]["basis"], "recorded_expected")
        self.assertEqual(identity["components"]["recipe"]["basis"], "derived_from_current_template")
        self.assertEqual(identity["components"]["recipe"]["offset"], 0)
        self.assertEqual(identity["components"]["reference"]["anchor"]["mesh_digest"], CONTROL_DIGEST)
        self.assertIn("decomposition_recorded_not_matched", identity["components"]["flow"])

    def test_each_component_changes_the_identity_independently(self):
        def edit_file(case, paths, relative, text=None, base=None):
            path = (base or case) / relative
            path.write_text(text if text is not None else path.read_text() + "\n// edit\n")

        edits = {
            "cad": lambda case, paths: edit_file(case, paths, "cad/main.dat", "different", paths[1]),
            "ffd": lambda case, paths: edit_file(case, paths, ident.FFD_FILE, "different", paths[1]),
            "recipe": lambda case, paths: edit_file(case, paths, "system/snappyHexMeshDict"),
            "flow": lambda case, paths: edit_file(case, paths, "system/fvSchemes"),
            "policy": lambda case, paths: edit_file(case, paths, "studies/adaptive_topology/policy_frozen.json",
                                                    json.dumps({**POLICY, "note": "policy v2"})),
            "reference": lambda case, paths: edit_file(case, paths, "reference/analytic_cad/main.dat", "different"),
            "solver": lambda case, paths: os.environ.__setitem__("SOLVER_IMAGE_ID", "sha256:" + "1" * 64),
            "mesh": lambda case, paths: edit_file(case, paths, "points", base=paths[2]),
        }
        for name, edit in edits.items():
            with self.subTest(component=name), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                case = make_case(root / "case")
                paths = make_candidate(root, case)

                def identity():
                    return ident.collect_model_identity(case, offset=0, cad_dir=paths[1], mesh_dir=paths[2],
                                                        policy_extra={"t": 1})
                before = identity()
                self.assertEqual(before["unknown"], [])
                edit(case, paths)
                after = identity()
                changed = {n for n in ident.REQUIRED_COMPONENTS if before["component_sha256"][n] != after["component_sha256"][n]}
                self.assertEqual(changed, {name})
                self.assertNotEqual(before["identity_sha256"], after["identity_sha256"])
                os.environ.pop("SOLVER_IMAGE_ID", None)

    def test_offset_zero_recipe_follows_the_template_not_just_the_offset(self):
        before = ident.recipe_identity(self.case, offset=0)
        template = self.case / "system/snappyHexMeshDict"
        self.assertEqual(before["effective_dict_sha256"], hashlib.sha256(template.read_bytes()).hexdigest())
        template.write_text(template.read_text() + "\n// a changed template at offset 0\n")
        after = ident.recipe_identity(self.case, offset=0)
        self.assertEqual(before["offset"], after["offset"])
        self.assertNotEqual(before["sha256"], after["sha256"])
        shifted = ident.recipe_identity(self.case, offset=1)
        self.assertNotEqual(shifted["sha256"], after["sha256"])
        self.assertNotEqual(shifted["effective_dict_sha256"], shifted["template_sha256"])

    def test_archived_recipe_is_preferred_and_must_agree_with_the_offset(self):
        archived = {"mesh_refinement_level_offset": 0, "effective_dict_sha256": "a" * 64, "template_sha256": "a" * 64}
        recipe = ident.recipe_identity(self.case, offset=0, archived_record=archived)
        self.assertEqual((recipe["basis"], recipe["effective_dict_sha256"]), ("archived_mesh_record", "a" * 64))
        conflict = ident.recipe_identity(self.case, offset=1, archived_record=archived)
        self.assertIsNone(conflict["sha256"])
        self.assertTrue(conflict["unknown"])

    def test_unknown_values_stay_unknown(self):
        self.assertIsNone(ident.recipe_identity(self.case, backend="body_fitted_full_quad", offset=0)["sha256"])
        self.assertIsNone(ident.recipe_identity(self.case, offset=None)["sha256"])
        (self.case / "handoff/environment.json").unlink()
        self.assertIsNone(ident.solver_identity(self.case)["sha256"])
        (self.case / "studies/adaptive_topology/policy_frozen.json").unlink()
        self.assertIn("reference", ident.collect_model_identity(self.case, offset=0)["unknown"])
        (self.case / "system/fvSolution").unlink()
        self.assertIsNone(ident.flow_identity(self.case)["sha256"])
        self.assertIn("mesh", ident.collect_model_identity(self.case, offset=0)["unknown"])  # not supplied

    def test_observed_image_overrides_the_recorded_expected_image(self):
        self.assertEqual(ident.solver_identity(self.case)["basis"], "recorded_expected")
        observed = ident.solver_identity(self.case, environ={"SOLVER_IMAGE_ID": "sha256:" + "2" * 64})
        self.assertEqual(observed["basis"], "observed")
        self.assertNotEqual(observed["sha256"], ident.solver_identity(self.case)["sha256"])

    def test_policy_covers_stopping_contract_frozen_policy_and_tolerances(self):
        base = ident.policy_identity(self.case, {"primary_capture_cl_tolerance": 0.002})
        self.assertEqual(len(base["stopping_contract_sha256"]), HEX64)
        self.assertNotEqual(base["sha256"], ident.policy_identity(self.case, {"primary_capture_cl_tolerance": 0.003})["sha256"])
        with mock.patch.object(__import__("primal_stopping"), "STOPPING_CONTRACT", {"policy_schema_version": 99}):
            self.assertNotEqual(base["sha256"], ident.policy_identity(self.case, {"primary_capture_cl_tolerance": 0.002})["sha256"])


# -- 4. certificates, seeds and the cache --------------------------------------

class Certificates(CaseTestCase):
    def issue(self, paths=None):
        paths = paths or self.candidate()
        summary = validation_recovery.issue_acceptance_certificate(paths[0], self.case)
        return paths, summary

    def test_issue_records_exact_identity_and_separates_seed_from_certificate(self):
        paths, summary = self.issue()
        self.assertEqual(summary["status"], "issued")
        self.assertEqual(summary["unknown_components"], [])
        certificate, error = ident.load_certificate(paths[0] / "acceptance_certificate.json")
        self.assertIsNone(error)
        self.assertTrue(ident.certificate_seal_ok(certificate))
        body = certificate["body"]
        self.assertTrue(body["primary_restart_qualified"])
        self.assertEqual(body["adjoint"]["status"], "passed")
        self.assertFalse(body["family_diagnostic"]["part_of_match"])
        self.assertEqual(set(body["model"]["component_sha256"]), set(ident.REQUIRED_COMPONENTS))
        report = json.loads((paths[0] / "validation.json").read_text())
        self.assertEqual(report["acceptance_certificate"]["sha256"], certificate["sha256"])

    def test_not_restartable_result_gets_no_certificate(self):
        paths = self.candidate()
        report = json.loads((paths[0] / "validation.json").read_text())
        report.update(restartable=False, validated_cl=None)
        (paths[0] / "validation.json").write_text(json.dumps(report))
        summary = validation_recovery.issue_acceptance_certificate(paths[0], self.case)
        self.assertEqual(summary["status"], "not_issued")
        self.assertFalse((paths[0] / "acceptance_certificate.json").exists())

    def test_legacy_decision_is_unchanged_without_a_target(self):
        paths = self.candidate()
        decision = validation_recovery.baseline_cache_decision(*paths, 0.002, "snappy", 0)
        self.assertTrue(decision["eligible"])
        self.assertNotIn("acceptance", decision)

    def test_seed_without_certificate_is_usable_but_not_qualified(self):
        paths = self.candidate()
        decision = self.decision(paths)
        acceptance = decision["acceptance"]
        self.assertFalse(decision["eligible"])
        self.assertEqual(acceptance["qualification"], "seed_only")
        self.assertTrue(acceptance["seed"]["usable"])
        self.assertFalse(acceptance["seed"]["is_acceptance_certificate"])
        self.assertEqual(acceptance["certificate"]["status"], "absent")
        self.assertIn("usable seed", decision["reason"])
        self.assertTrue(decision["prior_validation_usable"])  # the legacy view would have reused it

    def test_matching_certificate_qualifies_the_cache(self):
        paths, _ = self.issue()
        decision = self.decision(paths)
        self.assertTrue(decision["eligible"], decision["reason"])
        self.assertEqual(decision["acceptance"]["qualification"], "acceptance_certificate")
        self.assertTrue(decision["acceptance"]["seed"]["verified_against_certificate"])
        self.assertEqual(decision["acceptance"]["certificate"]["mismatched"], [])
        family = decision["acceptance"]["family"]
        self.assertFalse(family["accuracy_proven"])
        self.assertTrue(family["equivalence_proven"] is False or family["exact_mesh_match"])

    def assert_invalidated(self, paths, component):
        decision = self.decision(paths)
        self.assertFalse(decision["eligible"], component)
        acceptance = decision["acceptance"]
        self.assertEqual(acceptance["qualification"], "seed_only", component)
        self.assertTrue(acceptance["seed"]["usable"], component)
        self.assertEqual(acceptance["certificate"]["status"], "invalid")
        self.assertIn(component, acceptance["certificate"]["mismatched"])
        self.assertEqual(acceptance["certificate"]["components"][component], "mismatch")
        self.assertIn(component, decision["reason"])
        # the legacy decision would have reused it
        self.assertTrue(validation_recovery.baseline_cache_decision(*paths[:4], 0.002, "snappy", 0)["eligible"])

    def test_recipe_change_at_offset_zero_invalidates_the_certificate(self):
        paths, _ = self.issue()
        template = self.case / "system/snappyHexMeshDict"
        template.write_text(template.read_text() + "\n// recipe edit, offset still 0\n")
        decision = self.decision(paths)
        self.assertEqual(decision["mesh_refinement_level_offset"], decision["cached_mesh_refinement_level_offset"])
        self.assertTrue(decision["refinement_matches"])   # the offset-only check cannot see it
        self.assert_invalidated(paths, "recipe")

    def test_policy_changes_invalidate_the_certificate(self):
        paths, _ = self.issue()
        frozen = self.case / "studies/adaptive_topology/policy_frozen.json"
        original = frozen.read_text()
        frozen.write_text(json.dumps({**POLICY, "note": "policy v2"}))
        self.assert_invalidated(paths, "policy")
        frozen.write_text(original)
        self.assertTrue(self.decision(paths)["eligible"])
        with mock.patch.object(__import__("primal_stopping"), "STOPPING_CONTRACT", {"policy_schema_version": 99}):
            self.assert_invalidated(paths, "policy")
        decision = validation_recovery.baseline_cache_decision(*paths[:4], 0.004, "snappy", 0, active_case_dir=self.case)
        self.assertIn("policy", decision["acceptance"]["certificate"]["mismatched"])  # tolerance is policy

    def test_solver_flow_and_reference_changes_invalidate_the_certificate(self):
        paths, _ = self.issue()
        with mock.patch.dict(os.environ, {"SOLVER_IMAGE_ID": "sha256:" + "3" * 64}):
            self.assert_invalidated(paths, "solver")
        schemes = self.case / "system/fvSchemes"
        schemes.write_text(schemes.read_text() + "\n// edit\n")
        self.assert_invalidated(paths, "flow")
        shutil.copy(ROOT / "system/fvSchemes", schemes)
        reference = self.case / "reference/analytic_cad/flap.dat"
        reference.write_text(reference.read_text() + "0 0\n")
        self.assert_invalidated(paths, "reference")

    def test_geometry_change_invalidates_the_certificate(self):
        paths, _ = self.issue()
        (paths[1] / "cad/main.dat").write_text("new geometry")
        decision = self.decision(paths)
        self.assertFalse(decision["eligible"])
        self.assertIn("cad", decision["acceptance"]["certificate"]["mismatched"])

    def test_tampered_or_conflicting_certificates_are_rejected(self):
        paths, _ = self.issue()
        path = paths[0] / "acceptance_certificate.json"
        original = path.read_text()
        tampered = json.loads(original)
        tampered["body"]["results"]["validated_cl"] = 3.5
        path.write_text(json.dumps(tampered))
        decision = self.decision(paths)
        self.assertEqual(decision["acceptance"]["certificate"]["status"], "unsealed")
        self.assertFalse(decision["eligible"])
        # a resealed certificate whose result disagrees with validation.json is conflicting provenance
        tampered["sha256"] = ident.json_digest(tampered["body"])
        path.write_text(json.dumps(tampered))
        decision = self.decision(paths)
        self.assertFalse(decision["eligible"])
        self.assertIn("conflicting provenance", " ".join(decision["acceptance"]["certificate"]["reasons"]))
        path.write_text("{ not json")
        self.assertFalse(self.decision(paths)["eligible"])
        self.assertTrue(self.decision(paths)["acceptance"]["seed"]["usable"])

    def test_unknown_components_never_qualify(self):
        paths, _ = self.issue()
        (self.case / "studies/adaptive_topology/policy_frozen.json").unlink()
        decision = self.decision(paths)  # target policy and reference are now unknown
        self.assertFalse(decision["eligible"])
        certificate = decision["acceptance"]["certificate"]
        self.assertEqual(certificate["unknown"], ["reference"])      # its anchor lives in the frozen policy
        self.assertEqual(certificate["mismatched"], ["policy"])      # a vanished policy file is a change
        self.assertIn("unknown provenance", " ".join(decision["acceptance"]["certificate"]["reasons"]))

    def test_certificate_issued_with_unknown_components_never_qualifies(self):
        (self.case / "handoff/environment.json").unlink()
        paths = self.candidate()
        summary = validation_recovery.issue_acceptance_certificate(paths[0], self.case)
        self.assertEqual(summary["unknown_components"], ["solver"])
        decision = self.decision(paths)
        self.assertFalse(decision["eligible"])
        self.assertIn("certificate was issued with unknown components", " ".join(decision["acceptance"]["certificate"]["reasons"]))

    def test_body_fitted_cache_is_rejected_for_lack_of_a_recipe_digest(self):
        paths, _ = self.issue()
        decision = validation_recovery.baseline_cache_decision(
            *paths[:4], 0.002, "body_fitted_full_quad", 0, active_case_dir=self.case)
        self.assertFalse(decision["eligible"])
        self.assertNotIn("mesh", decision["acceptance"]["required_components"])
        self.assertIn("recipe", decision["acceptance"]["certificate"]["unknown"])

    def test_family_label_does_not_replace_the_mesh_digest(self):
        paths, _ = self.issue()
        shutil.rmtree(self.case / "constant/polyMesh")
        write_poly(self.case / "constant/polyMesh", wall_mesh(rotate_face=2))  # same counts, other connectivity
        decision = self.decision(paths)
        self.assertFalse(decision["eligible"])
        self.assertFalse(decision["active_mesh_identical"])
        certificate = decision["acceptance"]["certificate"]
        self.assertEqual(certificate["components"]["mesh"], "mismatch")
        family = decision["acceptance"]["family"]
        self.assertTrue(family["counts_equal"])
        self.assertFalse(family["equivalence_proven"])

    def test_seed_decision_reports_changes_without_certifying(self):
        paths, _ = self.issue()
        certificate, _ = ident.load_certificate(paths[0] / "acceptance_certificate.json")
        self.assertTrue(ident.seed_decision(paths[0] / "case_state", certificate)["verified_against_certificate"])
        (paths[0] / "case_state/0/U").write_text("changed")
        seed = ident.seed_decision(paths[0] / "case_state", certificate)
        self.assertTrue(seed["usable"])
        self.assertIs(seed["verified_against_certificate"], False)
        self.assertEqual(seed["changed"], ["U"])
        (paths[0] / "case_state/0/nut").unlink()
        self.assertFalse(ident.seed_decision(paths[0] / "case_state")["usable"])
        self.assertEqual(ident.seed_decision(paths[0] / "case_state")["missing_fields"], ["nut"])

    def test_primary_state_record_is_a_seed_record_not_a_certificate(self):
        paths = self.candidate()
        (paths[0] / "primary_capture.json").write_text(json.dumps({"validated": True}))
        record = validation_recovery.record_model_identity(paths[0], self.case, "snappy")
        self.assertFalse(record["is_acceptance_certificate"])
        self.assertEqual(record["state"]["missing_fields"], [])
        pointer = json.loads((paths[0] / "primary_capture.json").read_text())["model_identity"]
        self.assertEqual(pointer["sha256"], ident.file_sha256(paths[0] / "model_identity.json"))
        self.assertFalse((paths[0] / "acceptance_certificate.json").exists())

    def test_workflow_step_is_gated_by_the_certificate_policy(self):
        paths = self.candidate()
        arguments = [str(paths[0]), str(paths[1]), str(paths[2]), str(paths[3]), "0.002", "snappy"]
        previous = Path.cwd()
        os.chdir(self.case)
        self.addCleanup(os.chdir, previous)
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            legacy_status = workflow_steps.baseline_cache_decision(*arguments)
        self.assertEqual(legacy_status, 0)
        self.assertNotIn("acceptance", json.loads(buffer.getvalue()))
        buffer = io.StringIO()
        with mock.patch.dict(os.environ, {"ACCEPTANCE_CERTIFICATE_POLICY": "required"}), contextlib.redirect_stdout(buffer):
            strict_status = workflow_steps.baseline_cache_decision(*arguments)
        self.assertEqual(strict_status, 1)   # no certificate: the seed alone is not enough
        self.assertEqual(json.loads(buffer.getvalue())["acceptance"]["qualification"], "seed_only")

    def test_command_line_adapters(self):
        paths = self.candidate()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(validation_recovery.main(["issue-certificate", str(paths[0]), str(self.case)]), 0)
        self.assertEqual(json.loads(out.getvalue())["status"], "issued")
        with contextlib.redirect_stderr(io.StringIO()) as errors:
            self.assertEqual(validation_recovery.main(["unknown-command"]), 2)
        self.assertIn("usage", errors.getvalue())


# -- 5. coloring cache -----------------------------------------------------------

class Coloring(CaseTestCase):
    def setUp(self):
        super().setUp()
        self.a = ident.mesh_identity(write_poly(self.root / "a", wall_mesh()))
        self.b = ident.mesh_identity(write_poly(self.root / "b", wall_mesh(rotate_face=2)))
        self.case.joinpath("dRdWColoring_16.bin").write_bytes(b"colors")
        self.case.joinpath("dRdWColoring_16.bin.info").write_text("info")

    def test_states(self):
        empty = self.root / "empty"
        empty.mkdir()
        self.assertEqual(ident.coloring_state(empty, self.a)["status"], "absent")
        self.assertEqual(ident.coloring_state(self.case, self.a)["status"], "unbound")
        ident.bind_coloring(self.case, self.a)
        self.assertEqual(ident.coloring_state(self.case, self.a)["status"], "valid")
        state = ident.coloring_state(self.case, self.b)  # same MPI size, other topology
        self.assertEqual(state["status"], "invalid")
        self.assertIn("connectivity changed", " ".join(state["reasons"]))
        self.case.joinpath("dRdWColoring_16.bin").write_bytes(b"other colors")
        self.assertEqual(ident.coloring_state(self.case, self.a)["status"], "invalid")

    def test_invalidated_coloring_blocks_adjoint_qualification(self):
        paths = self.candidate()
        validation_recovery.issue_acceptance_certificate(paths[0], self.case)
        certificate, _ = ident.load_certificate(paths[0] / "acceptance_certificate.json")
        target = ident.collect_model_identity(self.case, offset=0, cad_dir=paths[1], mesh_dir=paths[2],
                                              policy_extra={"primary_capture_cl_tolerance": 0.002})
        self.assertTrue(ident.certificate_decision(certificate, target)["valid"])
        ident.bind_coloring(self.case, self.a)
        stale = ident.coloring_state(self.case, self.b)
        blocked = ident.certificate_decision(certificate, target, coloring=stale)
        self.assertFalse(blocked["valid"])
        self.assertIn("coloring", " ".join(blocked["reasons"]))
        good = ident.certificate_decision(certificate, target, coloring=ident.coloring_state(self.case, self.a))
        self.assertTrue(good["valid"])
        unbound = self.root / "unbound"
        unbound.mkdir()
        (unbound / "dRdWColoring_16.bin").write_bytes(b"x")
        self.assertFalse(ident.certificate_decision(
            certificate, target, coloring=ident.coloring_state(unbound, self.a))["valid"])

    def test_unbound_cache_is_flagged_in_the_decision_and_removed_on_demand(self):
        paths, _ = Certificates.issue(self)
        decision = self.decision(paths)
        self.assertEqual(decision["acceptance"]["coloring"]["status"], "unbound")
        removed = ident.invalidate_stale_coloring(self.case, ident.mesh_identity(paths[2]))
        self.assertEqual(sorted(removed), ["dRdWColoring_16.bin", "dRdWColoring_16.bin.info"])
        self.assertEqual(ident.coloring_state(self.case, self.a)["status"], "absent")
        self.assertEqual(ident.invalidate_stale_coloring(self.case, self.a), [])

    def test_valid_cache_is_kept_and_bound_without_files_is_a_no_op(self):
        ident.bind_coloring(self.case, self.a)
        self.assertEqual(ident.invalidate_stale_coloring(self.case, self.a), [])
        self.assertTrue(self.case.joinpath("dRdWColoring_16.bin").exists())
        empty = self.root / "empty"
        empty.mkdir()
        self.assertEqual(ident.bind_coloring(empty, self.a)["files"], {})
        self.assertFalse((empty / ident.COLORING_SIDECAR).exists())

    def test_command_line_bind_and_invalidate(self):
        poly = self.root / "a"
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(validation_recovery.main(["bind-coloring", str(self.case), str(poly)]), 0)
        self.assertEqual(ident.coloring_state(self.case, self.a)["status"], "valid")
        write_poly(self.case / "constant/polyMesh", wall_mesh(rotate_face=2))
        with contextlib.redirect_stdout(io.StringIO()):
            validation_recovery.main(["invalidate-coloring", str(self.case), str(self.case / "constant/polyMesh")])
        self.assertEqual(ident.coloring_state(self.case, self.b)["status"], "absent")

    def candidate(self):
        return make_candidate(self.root, self.case)

    def decision(self, paths):
        return validation_recovery.baseline_cache_decision(*paths[:4], 0.002, "snappy", 0, active_case_dir=self.case)


# -- 6. hashing primitives and compatibility -----------------------------------------

class Primitives(unittest.TestCase):
    def test_directory_digest_matches_the_legacy_content_digest(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "d/e").mkdir(parents=True)
            (root / "d/a").write_bytes(b"1")
            (root / "d/e/b").write_bytes(b"2")
            self.assertEqual(ident.directory_digest(root / "d"), validation_recovery.content_digest(root / "d"))
            self.assertEqual(ident.directory_digest(root / "d/a"), validation_recovery.content_digest(root / "d/a"))
            self.assertIsNone(ident.directory_digest(root / "missing"))

    def test_json_digest_is_canonical_and_rejects_nan(self):
        self.assertEqual(ident.json_digest({"b": 1, "a": [1, 2]}), ident.json_digest({"a": [1, 2], "b": 1}))
        with self.assertRaises(ValueError):
            ident.json_digest({"x": float("nan")})

    def test_legacy_tests_still_pass_their_fixture(self):
        with tempfile.TemporaryDirectory() as temporary:
            paths = legacy_cache.ValidationRecoveryTests._write_cache_fixture(Path(temporary))
            self.assertTrue(validation_recovery.baseline_cache_decision(*paths, 0.002, "body_fitted_full_quad")["eligible"])
            self.assertNotIn("acceptance", validation_recovery.baseline_cache_decision(*paths, 0.002, "body_fitted_full_quad"))


if __name__ == "__main__":
    unittest.main()
