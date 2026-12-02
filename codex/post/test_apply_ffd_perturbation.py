#!/usr/bin/env python3
"""Check the task 3.1 perturbation packages and their pre-launch hook (no CFD)."""
import importlib.util
import json
import shutil
import tempfile
import unittest
from pathlib import Path

import make_ffd_perturbation as maker

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("apply_ffd_perturbation", ROOT / "migration/apply_ffd_perturbation.py")
hook = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hook)

BASE = ROOT / "handoff/restart/latest_snappy/candidate"
PACKAGES = ROOT / "perturbations"
PLUS = PACKAGES / "topology_perturb_main_p3mm"
MINUS = PACKAGES / "topology_perturb_main_m3mm"
ADJOINT = ROOT / ("logs/analysis/snappy_control_20261005/evidence/stages/current_joint_run_20260901T091641Z/"
                  "02_joint/remesh_validation/candidates/shape_baseline/adjoint.log")


def copy_case_files(source, destination):
    for name in hook.FILES:
        (destination / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source / name, destination / name)


@unittest.skipUnless(BASE.is_dir() and PLUS.is_dir() and MINUS.is_dir(), "packages/handoff not present")
class PerturbationPackageTests(unittest.TestCase):
    def test_packages_are_exact_mirrors_of_one_control_point(self):
        plus = json.loads((PLUS / "perturbation.json").read_text())
        minus = json.loads((MINUS / "perturbation.json").read_text())
        self.assertEqual(plus["base"]["digests"], maker.digests(BASE))
        self.assertEqual(plus["base"]["digests"], minus["base"]["digests"])
        self.assertEqual((plus["design_variable"], plus["index"]), (minus["design_variable"], minus["index"]))
        self.assertEqual(plus["delta_m"], -minus["delta_m"])
        self.assertEqual(plus["delta_m"], 0.003)
        self.assertEqual(len(plus["moved_ffd_control_points_ijk"]), 2)  # one (i, j) point, both span layers
        for package, record in ((PLUS, plus), (MINUS, minus)):
            self.assertEqual(maker.digests(package), record["perturbed_digests"])
            self.assertFalse(record["ffd_lattice_changed"])
            self.assertTrue(record["profile_regularity"]["passed"])
            prediction = record["adjoint_prediction"]
            self.assertAlmostEqual(prediction["predicted_delta_cl"],
                                   prediction["gradient_component"] * record["delta_m"], places=15)
        # Only the main profile and its metadata differ from the checkpoint.
        self.assertEqual(plus["perturbed_digests"]["cad/flap.dat"], plus["base"]["digests"]["cad/flap.dat"])
        self.assertEqual(plus["perturbed_digests"]["FFD/twoElementFFD.xyz"],
                         plus["base"]["digests"]["FFD/twoElementFFD.xyz"])

    def test_packages_are_fixed_points_of_the_mesher_geometry_step(self):
        # Since November 11, 2026 the geometry step writes separated FFD boxes (no surface point inside both;
        # findings section 26), so a remesh regenerates the packages' pre-separation lattice and the FFD
        # envelope in geometry.json. The profiles themselves must stay fixed points.
        with tempfile.TemporaryDirectory() as directory:
            for package in (PLUS, MINUS):
                work = Path(directory) / package.name
                self.assertTrue(maker.canonicalise(package / "cad", work))
                regenerated, packaged = maker.digests(work), maker.digests(package)
                for name in ("cad/main.dat", "cad/flap.dat"):
                    self.assertEqual(regenerated[name], packaged[name])
                envelope = json.loads((work / "cad/geometry.json").read_text())["ffd_envelope"]
                self.assertEqual(envelope["cross_membership"],
                                 {"flap_points_in_main_box": 0, "main_points_in_flap_box": 0})
                self.assertNotEqual(regenerated["FFD/twoElementFFD.xyz"], packaged["FFD/twoElementFFD.xyz"])

    def test_cumulative_shape_reference_is_carried_not_reset(self):
        base = json.loads((BASE / "cad/geometry.json").read_text())
        for package in (PLUS, MINUS):
            geometry = json.loads((package / "cad/geometry.json").read_text())
            local = json.loads((package / "deformation.json").read_text())["local_ratios"]
            for name, key in (("main_thickness_ratio", "mainThickness"), ("main_volume_ratio", "mainVolume")):
                expected = [a * b for a, b in zip(base["shape_reference"][name], local[key])]
                self.assertEqual(geometry["shape_reference"][name], expected)
            for name in ("flap_thickness_ratio", "flap_volume_ratio"):
                self.assertEqual(geometry["shape_reference"][name], base["shape_reference"][name])
            self.assertEqual(geometry["optimization_lineage"][:-1], base["optimization_lineage"])

    @unittest.skipUnless(ADJOINT.is_file(), "October 5 adjoint log not present")
    def test_adjoint_gradient_parse(self):
        gradient = maker.adjoint_gradient(ADJOINT, "mainShape")
        self.assertEqual(gradient.size, 14)
        self.assertAlmostEqual(gradient[10], 1.16638868)
        self.assertAlmostEqual(gradient[12], -1.82030548)


@unittest.skipUnless(BASE.is_dir() and PLUS.is_dir(), "packages/handoff not present")
class PreLaunchHookTests(unittest.TestCase):
    def make_case(self, root):
        case = root / "case"
        copy_case_files(BASE, case)
        base = case / "stages/run/02_joint/base"
        copy_case_files(BASE, base)
        (case / "stages/run/01_joint/base").mkdir(parents=True)  # older cycle must be ignored
        (case / "logs").mkdir()
        (case / "logs/staged_run_dir").write_text("stages/run\n")
        shutil.copytree(PLUS, case / "perturbations/p")
        return case, base

    def test_applies_to_root_and_latest_recovery_base(self):
        with tempfile.TemporaryDirectory() as directory:
            case, base = self.make_case(Path(directory))
            result = hook.apply(case, case / "perturbations/p", case / "logs/pre_launch_hook.json")
            expected = json.loads((PLUS / "perturbation.json").read_text())["perturbed_digests"]
            self.assertEqual(hook.digests(case), expected)
            self.assertEqual(hook.digests(base), expected)
            self.assertEqual(result["targets"], {"case_root": ".", "recovery_base": "stages/run/02_joint/base"})
            saved = json.loads((case / "logs/pre_launch_hook.json").read_text())
            self.assertEqual(saved["perturbation"]["delta_m"], 0.003)

    def test_refuses_a_target_that_is_not_the_checkpoint(self):
        with tempfile.TemporaryDirectory() as directory:
            case, base = self.make_case(Path(directory))
            (case / "cad/main.dat").write_text("edited\n")
            with self.assertRaises(SystemExit):
                hook.apply(case, case / "perturbations/p", case / "logs/pre_launch_hook.json")
            self.assertEqual(hook.digests(base), maker.digests(BASE))  # nothing copied
            self.assertFalse((case / "logs/pre_launch_hook.json").exists())

    def test_refuses_a_tampered_package(self):
        with tempfile.TemporaryDirectory() as directory:
            case, _ = self.make_case(Path(directory))
            with (case / "perturbations/p/cad/main.dat").open("a") as stream:
                stream.write("0 0\n")
            with self.assertRaises(SystemExit):
                hook.apply(case, case / "perturbations/p", case / "logs/pre_launch_hook.json")
            self.assertEqual(hook.digests(case), maker.digests(BASE))


if __name__ == "__main__":
    unittest.main()
