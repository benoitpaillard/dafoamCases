#!/usr/bin/env python3
"""MESH_BACKEND=mantle: recipe, ring layout, vendored source, provenance and identity.

No mesher runs here. The real Mantle meshes were generated on the solver host
(jony1, December 2026): base 30 170 cells, main/flap 422/155 wall faces; +1
63 475 cells, 843/313 (equal to the CFD-validity study meshes).
"""

from __future__ import annotations

import contextlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import validation_recovery
from topology import identity as ident
from validation_recovery import baseline_cache_decision, cached_mesh_provenance, record_mesh_provenance

ROOT = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True


def load(name, relative):
    spec = importlib.util.spec_from_file_location(name, ROOT / relative)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


recipe = load("recipe", "mesh/mantle/recipe.py")
ring = load("ring_blockmesh", "mesh/mantle/ring_blockmesh.py")
MARKER = "Mantle : sfhm2d_v7 sha256=3643dcf6446ba2668418b00fd06c2f19c76b0d4553c689d60a193b429ee138cb upstream=b7e5\n"


def backend_copy(destination):
    """Copy of the Mantle backend files (and nothing else) under a temporary case root."""
    for name in (*recipe.SOURCE_FILES, recipe.PROVENANCE_FILE, "mesh/mantle/vendor/LICENSE",
                 "mesh/mantle/vendor/NOTICE"):
        (destination / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / name, destination / name)
    return destination


class Recipe(unittest.TestCase):
    def test_offsets_scale_every_near_body_size_and_refuse_minus_one(self):
        base, fine, finest = (recipe.parameters(k) for k in (0, 1, 2))
        self.assertEqual(base["H_WALL"], 0.25 / 64)
        self.assertEqual(fine["H_WALL"], base["H_WALL"] / 2)
        self.assertEqual(fine["FIRST_CELL"], 0.000375)
        self.assertEqual(fine["H_WAKE"], base["H_WAKE"] / 2)
        self.assertEqual((base["LMIN"], base["LMAX"], fine["LMAX"], finest["LMAX"]), (4, 10, 11, 12))
        self.assertAlmostEqual(base["grade_effective"], 0.18)
        self.assertAlmostEqual(fine["grade_effective"], 0.09)
        self.assertAlmostEqual(finest["grade_effective"], 0.05)   # base 0.20: perfect stitch at +2
        self.assertEqual(recipe.parameters("+1")["offset"], 1)
        self.assertAlmostEqual(recipe.parameters(1, "0.2")["grade_effective"], 0.1)
        for bad in (-1, "-1", 3, "x"):
            with self.assertRaises(ValueError):
                recipe.parameters(bad)
        with self.assertRaisesRegex(ValueError, "arrowhead"):
            recipe.parse_offset(-1)
        with self.assertRaises(ValueError):
            recipe.parameters(0, "-0.1")

    def test_mantle_arguments_match_the_study_family(self):
        # studies/cfd_validity/mantle_family.py + studies/mesh_study/mesh_mantle.py at offset 1.
        args = recipe.parameters(1)["mantle_args"]
        self.assertEqual((args["hwall"], args["dy0"], args["wake_h"], args["lmin"], args["lmax"]),
                         (0.25 / 128, 0.000375, 0.25 / 16, 4, 11))
        self.assertAlmostEqual(args["delta"], 0.000375 * (1 + 1.25 + 1.25 ** 2))
        self.assertAlmostEqual(args["grade"], 0.09)
        self.assertAlmostEqual(args["wake_len"], 2.94)
        self.assertEqual((args["domain"], args["dz"], args["gridres"], args["layers"]), (4.0, 0.1, 12.0, "yplus"))

    def test_domain_half(self):
        self.assertEqual(recipe.parse_domain_half(None), 100.0)
        self.assertEqual(recipe.parse_domain_half("100"), recipe.parse_domain_half("100.0"))
        self.assertIsNone(recipe.parse_domain_half("reference"))
        for bad in ("12", "5", "nan", "inf", "big"):
            with self.assertRaises(ValueError):
                recipe.parse_domain_half(bad)
        self.assertEqual(recipe.domain("100")["kind"], "graded_ring_stitched")
        self.assertEqual(recipe.domain("reference")["kind"], "reference")

    def test_digest_follows_parameters_domain_and_source_bytes(self):
        record = recipe.recipe_record(ROOT, 0, "100")
        self.assertEqual(len(record["recipe_sha256"]), 64)
        self.assertEqual(record["mesh_refinement_level_offset"], 0)
        self.assertEqual(record["mesh_backend"], "mantle")
        self.assertEqual(record, recipe.recipe_record(ROOT, "0", "100.0"))
        digests = {record["recipe_sha256"], recipe.recipe_record(ROOT, 1, "100")["recipe_sha256"],
                   recipe.recipe_record(ROOT, 0, "50")["recipe_sha256"],
                   recipe.recipe_record(ROOT, 0, "reference")["recipe_sha256"],
                   recipe.recipe_record(ROOT, 0, "100", "0.2")["recipe_sha256"]}
        self.assertEqual(len(digests), 5)
        with tempfile.TemporaryDirectory() as temporary:
            case = backend_copy(Path(temporary))
            self.assertEqual(recipe.recipe_record(case, 0, "100")["recipe_sha256"], record["recipe_sha256"])
            with open(case / "mesh/mantle/ring_blockmesh.py", "a") as stream:
                stream.write("# edit\n")
            self.assertNotEqual(recipe.recipe_record(case, 0, "100")["recipe_sha256"], record["recipe_sha256"])
            (case / "mesh/generate_mantle_mesh.sh").unlink()
            missing = recipe.recipe_record(case, 0, "100")
            self.assertIsNone(missing["recipe_sha256"])
            self.assertEqual(missing["missing_sources"], ["mesh/generate_mantle_mesh.sh"])

    def test_cli_rejects_bad_settings(self):
        result = subprocess.run([sys.executable, str(ROOT / "mesh/mantle/recipe.py"), "--offset", "-1"],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)
        self.assertIn("arrowhead", result.stderr)


class VendoredSource(unittest.TestCase):
    def test_vendored_mantle_matches_its_provenance(self):
        provenance = recipe.verify_vendored_source(ROOT)
        self.assertTrue(provenance["unmodified"])
        self.assertEqual(provenance["upstream_commit"], "b7e598e8a0e67656af21d3a63d22c7d79b01c415")
        self.assertEqual(provenance["files"]["sfhm2d_v7.py"],
                         recipe.sources(ROOT)["mesh/mantle/vendor/sfhm2d_v7.py"])

    def test_edited_vendored_source_is_refused(self):
        with tempfile.TemporaryDirectory() as temporary:
            case = backend_copy(Path(temporary))
            with open(case / "mesh/mantle/vendor/sfhm2d_v7.py", "a") as stream:
                stream.write("\n")
            with self.assertRaisesRegex(RuntimeError, "sfhm2d_v7.py"):
                recipe.verify_vendored_source(case)

    def test_no_bytecode_cache_is_tracked_next_to_the_vendored_file(self):
        self.assertEqual(sorted(p.name for p in (ROOT / "mesh/mantle/vendor").iterdir() if p.name != "__pycache__"),
                         ["LICENSE", "NOTICE", "PROVENANCE.json", "sfhm2d_v7.py"])


class Ring(unittest.TestCase):
    def test_ring_hole_is_the_reference_lattice(self):
        text, layout = ring.ring_dict(100.0)
        self.assertEqual(layout["cells_x"], [34, 80, 34])
        self.assertEqual(layout["cells_y"], [34, 48, 34])
        self.assertEqual(layout["ring_inner_faces"], 256)   # 2 x (80 + 48) faces of 0.25 m
        self.assertEqual(layout["ring_cells"], 148 * 116 - 80 * 48)
        self.assertIn("(-100 -100 0)", text)
        self.assertIn("(100 100 0.1)", text)
        for name, kind in (("inlet", "patch"), ("back", "symmetry"), ("front", "symmetry"), ("ringInner", "patch")):
            self.assertIn(f"    {name} {{ type {kind};", text)
        self.assertEqual(text.count("hex ("), 8)
        self.assertLess(max(layout["outer_last_cell_m"]), 11.0)

    def test_cli_refuses_the_reference_domain(self):
        with tempfile.TemporaryDirectory() as temporary:
            result = subprocess.run([sys.executable, str(ROOT / "mesh/mantle/ring_blockmesh.py"), "--half",
                                     "reference", "--output", str(Path(temporary) / "d")],
                                    capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)


class MeshScripts(unittest.TestCase):
    def test_generate_mesh_dispatches_mantle_and_settings_fail_before_meshing(self):
        dispatcher = (ROOT / "mesh/generate_mesh.sh").read_text()
        self.assertIn('mantle)\n', dispatcher)
        self.assertIn('exec "$case_dir/mesh/generate_mantle_mesh.sh"', dispatcher)
        with tempfile.TemporaryDirectory() as temporary:
            case = Path(temporary)
            backend_copy(case)
            shutil.copy2(ROOT / "mesh/generate_mesh.sh", case / "mesh/generate_mesh.sh")
            shim = case / "bin"
            shim.mkdir()
            (shim / "python").symlink_to(sys.executable)
            sentinel = case / "constant/polyMesh/points"
            sentinel.parent.mkdir(parents=True)
            sentinel.write_text("previous mesh")
            env = {"PATH": f"{shim}:/usr/bin:/bin", "MESH_BACKEND": "mantle", "HOME": temporary}
            for settings, message in (({"MANTLE_REFINEMENT_OFFSET": "-1"}, "arrowhead"),
                                      ({"MESH_DOMAIN_HALF": "10"}, "MESH_DOMAIN_HALF"),
                                      ({}, "OpenFOAM/DAFoam environment is not loaded")):
                result = subprocess.run(["bash", str(case / "mesh/generate_mesh.sh")], capture_output=True,
                                        text=True, env={**env, **settings})
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn(message, result.stderr)
                self.assertEqual(sentinel.read_text(), "previous mesh")
            self.assertFalse((case / ".mantle_work").exists())
            self.assertEqual(list((case / "logs").iterdir()), [])

    def test_workflows_accept_mantle(self):
        for script in ("iterative_joint_workflow.sh", "cross_mesh_audit.sh"):
            self.assertIn('"mantle"', (ROOT / script).read_text(), script)
        launch = (ROOT / "launch.sh").read_text()
        for name in ("MANTLE_REFINEMENT_OFFSET", "MESH_DOMAIN_HALF", "MANTLE_GRADE"):
            self.assertIn(f'--env "{name}=', launch)
        self.assertIn('--env "MESH_BACKEND=${MESH_BACKEND:-snappy}"', launch)


class Provenance(unittest.TestCase):
    @staticmethod
    def candidate(root, log=MARKER + "Exec   : stitchMesh -perfect -overwrite mantleOuter ringInner\n", offset=0):
        source, base, active = root / "source", root / "base", root / "active_mesh"
        for relative in ("cad/main.dat", "cad/flap.dat", "cad/geometry.json", "FFD/twoElementFFD.xyz"):
            for directory in (source, base):
                (directory / relative).parent.mkdir(parents=True, exist_ok=True)
                (directory / relative).write_text(relative)
        (source / "case_state/polyMesh").mkdir(parents=True)
        (source / "case_state/polyMesh/points").write_text("mantle mesh")
        (source / "case_state/0").mkdir()
        (source / "case_state/0/U").write_text("fields")
        (source / "mesh.log").write_text(log)
        (source / "mesh_refinement.json").write_text(json.dumps(recipe.recipe_record(ROOT, offset, "100")))
        (source / "profile_regularity.json").write_text("{}")
        (source / "validation.json").write_text(json.dumps(
            {"restartable": True, "adjoint_succeeded": True, "validated_cl": 3.1}))
        active.mkdir()
        (active / "points").write_text("mantle mesh")
        (root / "baseline.json").write_text(json.dumps({"CL": 3.1005}))
        return source, base, active, root / "baseline.json"

    def test_mesh_log_marker_proves_mantle(self):
        with tempfile.TemporaryDirectory() as temporary:
            paths = self.candidate(Path(temporary))
            proven = cached_mesh_provenance(paths[0])
            self.assertEqual(proven["mesh_backend"], "mantle")
            self.assertEqual(proven["evidence"], ["mesh.log: Mantle sfhm2d_v7"])
            record = record_mesh_provenance(paths[0], "mantle")
            self.assertEqual(record["mesh_refinement_level_offset"], 0)
            self.assertEqual(cached_mesh_provenance(paths[0])["mesh_backend"], "mantle")
            with self.assertRaises(ValueError):
                record_mesh_provenance(paths[0], "snappy")

    def test_conflicting_mesher_evidence_fails_closed(self):
        with tempfile.TemporaryDirectory() as temporary:
            paths = self.candidate(Path(temporary), log=MARKER + "Exec   : snappyHexMesh -overwrite\n")
            self.assertIsNone(cached_mesh_provenance(paths[0])["mesh_backend"])
            (paths[0] / "mesh.log").write_text("Mantle parameters: {}\n")   # no marker: unknown
            self.assertIsNone(cached_mesh_provenance(paths[0])["mesh_backend"])

    def test_cache_needs_the_same_backend_mesh_and_mantle_offset(self):
        with tempfile.TemporaryDirectory() as temporary:
            paths = self.candidate(Path(temporary))
            self.assertTrue(baseline_cache_decision(*paths, 0.002, "mantle", 0)["eligible"])
            self.assertFalse(baseline_cache_decision(*paths, 0.002, "snappy", 0)["eligible"])
            refined = baseline_cache_decision(*paths, 0.002, "mantle", 1)
            self.assertFalse(refined["eligible"])
            self.assertIn("refinement offset", refined["reason"])
            with mock.patch.dict(os.environ, {"MANTLE_REFINEMENT_OFFSET": "1", "MESH_REFINEMENT_LEVEL_OFFSET": "0"}):
                self.assertFalse(baseline_cache_decision(*paths, 0.002, "mantle")["eligible"])
            with mock.patch.dict(os.environ, {"MANTLE_REFINEMENT_OFFSET": "0", "MESH_REFINEMENT_LEVEL_OFFSET": "1"}):
                self.assertTrue(baseline_cache_decision(*paths, 0.002, "mantle")["eligible"])
            (paths[2] / "points").write_text("another mesh")   # an exact-mesh backend, like snappy
            self.assertFalse(baseline_cache_decision(*paths, 0.002, "mantle", 0)["eligible"])

    def test_exact_mesh_backends(self):
        self.assertEqual(validation_recovery.EXACT_MESH_BACKENDS, ("snappy", "mantle"))
        self.assertIn("mantle", validation_recovery.MESH_BACKENDS)


class Identity(unittest.TestCase):
    def test_archived_and_derived_mantle_recipe(self):
        archived = recipe.recipe_record(ROOT, 1, "100")
        from_record = ident.recipe_identity(ROOT, backend="mantle", offset=1, archived_record=archived)
        self.assertEqual(from_record["basis"], "archived_mesh_record")
        self.assertEqual(len(from_record["sha256"]), 64)
        self.assertEqual(from_record["domain_half_m"], 100.0)
        with mock.patch.dict(os.environ, {"MESH_DOMAIN_HALF": "100", "MANTLE_GRADE": ""}):
            derived = ident.recipe_identity(ROOT, backend="mantle", offset=1)
        self.assertEqual(derived["basis"], "derived_from_current_backend")
        self.assertEqual(derived["sha256"], from_record["sha256"])
        with mock.patch.dict(os.environ, {"MESH_DOMAIN_HALF": "60"}):
            self.assertNotEqual(ident.recipe_identity(ROOT, backend="mantle", offset=1)["sha256"], derived["sha256"])
        self.assertNotEqual(ident.recipe_identity(ROOT, backend="mantle", offset=0)["sha256"], derived["sha256"])

    def test_unknown_or_conflicting_mantle_recipe_never_matches(self):
        archived = recipe.recipe_record(ROOT, 1, "100")
        conflict = ident.recipe_identity(ROOT, backend="mantle", offset=0, archived_record=archived)
        self.assertIsNone(conflict["sha256"])
        self.assertIn("conflicts", conflict["unknown"][0])
        snappy_record = {"mesh_refinement_level_offset": 0, "effective_dict_sha256": "a" * 64}
        self.assertIsNone(ident.recipe_identity(ROOT, backend="mantle", offset=0, archived_record=snappy_record)["sha256"])
        self.assertIsNone(ident.recipe_identity(ROOT, backend="mantle", offset=None)["sha256"])
        self.assertIsNone(ident.recipe_identity(ROOT, backend="mantle", offset=-1)["sha256"])
        with tempfile.TemporaryDirectory() as temporary:
            self.assertIsNone(ident.recipe_identity(temporary, backend="mantle", offset=0)["sha256"])

    def test_snappy_recipe_is_unchanged_by_the_mantle_branch(self):
        snappy = ident.recipe_identity(ROOT, offset=0)
        self.assertEqual(snappy["backend"], "snappy")
        self.assertIn("effective_dict_sha256", snappy)
        self.assertNotIn("recipe_sha256", snappy)

    def test_mantle_family_is_never_labelled_with_the_snappy_table(self):
        fingerprint = {"offset": 0, "wall_faces_2d": {"main": 422, "flap": 150}, "conflicts": []}
        self.assertEqual(ident.classify_family(fingerprint)["label"], "B")
        self.assertIsNone(ident.classify_family({**fingerprint, "backend": "mantle"})["label"])
        self.assertIn("snappy meshes", ident.classify_family({**fingerprint, "backend": "mantle"})["reasons"][0])
        with tempfile.TemporaryDirectory() as temporary:
            log = Path(temporary) / "mesh.log"
            log.write_text(MARKER)
            self.assertNotIn("backend", ident.family_fingerprint(mesh_log=log, offset=0))
            self.assertEqual(ident.family_fingerprint(mesh_log=log, offset=0, backend="mantle")["backend"], "mantle")


if __name__ == "__main__":
    unittest.main()
