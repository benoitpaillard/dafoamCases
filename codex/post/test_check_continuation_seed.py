#!/usr/bin/env python3
"""Check the continuation seed-consistency gate on a small synthetic case."""
import gzip
import hashlib
import json
import math
import shutil
import tempfile
import unittest
from pathlib import Path

from check_continuation_seed import check_continuation_seed
from check_profile_regularity import analyze
from validation_recovery import content_digest

ROOT = Path(__file__).resolve().parents[1]
HANDOFF_CANDIDATE = ROOT / "handoff/restart/latest_snappy/candidate"
REFERENCE = ROOT / "reference/analytic_cad"
STAGE = "stages/run/02_joint/remesh_validation"
CANDIDATE = f"{STAGE}/candidates/shape_baseline"
FIELDS = ("U", "p", "T", "nuTilda", "nut", "alphat")


class ContinuationSeedTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        base = Path(self.directory.name)
        self.source, self.case = base / "source", base / "case"
        aoa = json.loads((HANDOFF_CANDIDATE / "cad/geometry.json").read_text())["operating_aoa_deg"]
        candidate = self.source / CANDIDATE
        shutil.copytree(HANDOFF_CANDIDATE / "cad", candidate / "cad")
        shutil.copytree(HANDOFF_CANDIDATE / "FFD", candidate / "FFD")
        (candidate / "case_state/polyMesh").mkdir(parents=True)
        (candidate / "case_state/polyMesh/points").write_bytes(b"points\n")
        (candidate / "case_state/0").mkdir()
        u = math.radians(aoa)
        for name in FIELDS:
            text = f"{name}\n" + (f"inlet {{ inletValue uniform ({50 * math.cos(u)} {50 * math.sin(u)} 0); }}\n"
                                  if name == "U" else "")
            with gzip.open(candidate / f"case_state/0/{name}.gz", "wt") as stream:
                stream.write(text)
        regularity = analyze(candidate / "cad/main.dat", candidate / "cad/flap.dat", 5.0, 0.02,
                             REFERENCE / "main.dat", REFERENCE / "flap.dat", 3.5, 0.05, 7)
        (candidate / "profile_regularity.json").write_text(json.dumps(regularity))
        mesh_digest = content_digest(candidate / "case_state/polyMesh")
        report = {"validated": True, "restartable": True, "adjoint_succeeded": True,
                  "strict_converged": True, "validation_tier": "full", "mesh_backend": "snappy",
                  "adjoint_scope": "high_lift.aero_post.CL objective", "validated_cl": 3.3946931488,
                  "strict_residual": {"CL": 3.3946931488, "aoa_deg": aoa, "field_scenario": "high_lift"},
                  "mesh_provenance": {"mesh_digest": mesh_digest}, "selected_candidate_dir": CANDIDATE}
        (self.source / STAGE / "validation.json").write_text(json.dumps(report, indent=2))
        self.record = {
            "remote_directory": str(self.source), "candidate_directory": CANDIDATE,
            "selected_validation_report": f"{STAGE}/validation.json", "mesh_backend": "snappy",
            "validated_cl": 3.3946931488, "aoa_deg": aoa, "restartable": True,
            "adjoint_scope": "high_lift.aero_post.CL objective", "mesh_digest": mesh_digest,
            "fairness_reference": "reference/analytic_cad", "primary_fields": {}}
        for name in FIELDS:
            path = candidate / f"case_state/0/{name}.gz"
            self.record["primary_fields"][name] = {
                "path": str(path.relative_to(self.source)), "bytes": path.stat().st_size,
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
        # The seeded case: same stage copy, report, root state and CAD/FFD.
        shutil.copytree(self.source / STAGE, self.case / STAGE)
        (self.case / "logs").mkdir()
        shutil.copy(self.source / STAGE / "validation.json", self.case / "logs/validated_result.json")
        (self.case / "logs/active_mesh_backend.txt").write_text("snappy\n")
        shutil.copytree(candidate / "case_state/polyMesh", self.case / "constant/polyMesh")
        shutil.copytree(candidate / "case_state/0", self.case / "0")
        shutil.copytree(candidate / "cad", self.case / "cad")
        shutil.copytree(candidate / "FFD", self.case / "FFD")
        shutil.copytree(REFERENCE, self.case / "reference/analytic_cad")

    def tearDown(self):
        self.directory.cleanup()

    def run_check(self, fairness_root="reference/analytic_cad"):
        return check_continuation_seed(self.case, self.record, self.source, fairness_root,
                                       HANDOFF_CANDIDATE, REFERENCE)

    def test_consistent_seed_passes(self):
        report = self.run_check()
        self.assertTrue(report["consistent"], report["failed_checks"])
        self.assertTrue(report["checks"]["capture_expectation"]["capture_is_same_angle_solve"])
        self.assertTrue(report["checks"]["cumulative_curvature"]["cumulative_not_reset"])
        self.assertFalse(report["simulation_launched"])

    def test_root_field_from_another_state_fails(self):
        with gzip.open(self.case / "0/p.gz", "wt") as stream:
            stream.write("other p\n")
        report = self.run_check()
        self.assertIn("root_fields", report["failed_checks"])
        self.assertEqual(report["checks"]["root_fields"]["mismatched_fields"], ["p"])

    def test_report_from_another_checkpoint_fails(self):
        shutil.copy(HANDOFF_CANDIDATE.parent / "validation.json", self.case / "logs/validated_result.json")
        report = self.run_check()
        for name in ("validated_result_is_selected_report", "report_cl_matches_record", "report_candidate_dir"):
            self.assertIn(name, report["failed_checks"])

    def test_reset_cumulative_metadata_fails(self):
        path = self.case / "cad/geometry.json"
        geometry = json.loads(path.read_text())
        for name, values in geometry["shape_reference"].items():
            geometry["shape_reference"][name] = [1.0] * len(values)
        path.write_text(json.dumps(geometry))
        report = self.run_check()
        self.assertIn("cumulative_shape_metadata", report["failed_checks"])
        self.assertIn("cad_ffd", report["failed_checks"])

    def test_rebased_fairness_reference_fails(self):
        report = self.run_check(fairness_root="cad")
        self.assertEqual(report["failed_checks"], ["fairness_reference"])

    def test_curvature_measured_against_current_cad_fails(self):
        for name in ("main", "flap"):
            shutil.copy(self.case / f"cad/{name}.dat", self.case / f"reference/analytic_cad/{name}.dat")
        report = self.run_check()
        self.assertIn("fairness_reference", report["failed_checks"])
        self.assertIn("cumulative_curvature", report["failed_checks"])

    def test_snappy_seed_cannot_start_a_mantle_continuation(self):
        report = check_continuation_seed(self.case, self.record, self.source, "reference/analytic_cad",
                                         HANDOFF_CANDIDATE, REFERENCE, mesh_backend="mantle")
        self.assertEqual(report["failed_checks"], ["active_mesh_backend", "record", "report_restartable"])

    def test_mantle_seed_passes_only_as_mantle(self):
        for path in (self.source / STAGE / "validation.json", self.case / STAGE / "validation.json"):
            report = json.loads(path.read_text())
            report["mesh_backend"] = "mantle"
            path.write_text(json.dumps(report, indent=2))
        shutil.copy(self.case / STAGE / "validation.json", self.case / "logs/validated_result.json")
        (self.case / "logs/active_mesh_backend.txt").write_text("mantle\n")
        self.record["mesh_backend"] = "mantle"
        mantle = check_continuation_seed(self.case, self.record, self.source, "reference/analytic_cad",
                                         HANDOFF_CANDIDATE, REFERENCE, mesh_backend="mantle")
        self.assertTrue(mantle["consistent"], mantle["failed_checks"])
        self.assertEqual(self.run_check()["failed_checks"], ["active_mesh_backend", "record", "report_restartable"])
        with self.assertRaises(ValueError):
            check_continuation_seed(self.case, self.record, self.source, "reference/analytic_cad",
                                    HANDOFF_CANDIDATE, REFERENCE, mesh_backend="body_fitted_full_quad")



class SeedFlowModelTest(unittest.TestCase):
    def test_flow_model_explicit_and_inferred(self):
        from check_continuation_seed import seed_flow_model
        comp = {"primary_fields": {k: {} for k in ("U", "p", "T", "nuTilda", "nut", "alphat")}}
        inc = {"primary_fields": {k: {} for k in ("U", "p", "nuTilda", "nut")}}
        self.assertEqual(seed_flow_model(comp), "compressible")
        self.assertEqual(seed_flow_model(inc), "incompressible")
        self.assertEqual(seed_flow_model({**inc, "flow_model": "compressible"}), "compressible")

    def test_required_fields_follow_the_model(self):
        import flow_model
        from check_continuation_seed import seed_flow_model
        inc = {"primary_fields": {k: {} for k in ("U", "p", "nuTilda", "nut")}}
        self.assertTrue(set(inc["primary_fields"]) >= set(flow_model.seed_fields(seed_flow_model(inc))))
        broken = {"flow_model": "compressible", "primary_fields": inc["primary_fields"]}
        self.assertFalse(set(broken["primary_fields"]) >= set(flow_model.seed_fields(seed_flow_model(broken))))


if __name__ == "__main__":
    unittest.main()
