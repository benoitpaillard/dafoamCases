#!/usr/bin/env python3
"""Check primary-checkpoint seeding without touching the working CFD case."""
import hashlib
import tempfile
import unittest
from pathlib import Path

from seed_primary_state import REQUIRED_FIELDS, seed_root_case, verify_seed_state
from validation_recovery import content_digest


class SeedPrimaryStateTests(unittest.TestCase):
    def make_state(self, root, fields=REQUIRED_FIELDS, mesh=b"points\n"):
        state = root / "case_state"
        (state / "polyMesh").mkdir(parents=True)
        (state / "polyMesh/points").write_bytes(mesh)
        (state / "0").mkdir()
        record = {"mesh_digest": content_digest(state / "polyMesh"), "primary_fields": {},
                  "validated_cl": 3.3946931488, "aoa_deg": 14.82286084, "mesh_backend": "snappy"}
        for name in fields:
            data = f"{name} field\n".encode()
            (state / "0" / f"{name}.gz").write_bytes(data)
            record["primary_fields"][name] = {
                "path": f"stages/x/case_state/0/{name}.gz", "bytes": len(data),
                "sha256": hashlib.sha256(data).hexdigest()}
        return state, record

    def make_case(self, root):
        case = root / "case"
        (case / "constant/polyMesh").mkdir(parents=True)
        (case / "constant/polyMesh/points").write_bytes(b"old points\n")
        (case / "0").mkdir()
        (case / "0/U.gz").write_bytes(b"old U\n")
        return case

    def test_verified_seed_replaces_root_state(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            state, record = self.make_state(root)
            case = self.make_case(root)
            summary = seed_root_case(state, case, record)
            self.assertTrue(summary["record_verified"])
            self.assertFalse(summary["simulation_launched"])
            self.assertEqual((case / "constant/polyMesh/points").read_bytes(), b"points\n")
            self.assertEqual((case / "0/U.gz").read_bytes(), b"U field\n")
            self.assertEqual(content_digest(case / "constant/polyMesh"), record["mesh_digest"])
            self.assertEqual(summary["record_validated_cl"], 3.3946931488)

    def test_field_mismatch_is_rejected_before_copying(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            state, record = self.make_state(root)
            case = self.make_case(root)
            (state / "0/U.gz").write_bytes(b"tampered\n")
            with self.assertRaisesRegex(ValueError, "does not match"):
                seed_root_case(state, case, record)
            self.assertEqual((case / "0/U.gz").read_bytes(), b"old U\n")

    def test_mesh_mismatch_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            state, record = self.make_state(root)
            record["mesh_digest"] = "0" * 64
            with self.assertRaisesRegex(ValueError, "mesh digest"):
                verify_seed_state(state, record)

    def test_refinement_offset_mismatch_is_refused_before_copying(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            state, record = self.make_state(root)
            case = self.make_case(root)
            with self.assertRaisesRegex(ValueError, "AUDIT_ALLOW_SEED_MESH_MISMATCH"):
                seed_root_case(state, case, record, refinement_offset=1)
            self.assertEqual((case / "0/U.gz").read_bytes(), b"old U\n")

    def test_allowed_refinement_mismatch_is_recorded_and_seed_still_verified(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            state, record = self.make_state(root)
            case = self.make_case(root)
            summary = seed_root_case(state, case, record, refinement_offset=-1, allow_mismatch=True)
            refinement = summary["mesh_refinement"]
            self.assertTrue(summary["record_verified"])
            self.assertEqual(refinement["status"], "mismatch_recorded")
            self.assertFalse(refinement["mesh_family_matches_seed"])
            self.assertEqual(refinement["seed_mesh_refinement_level_offset"], 0)
            self.assertEqual(refinement["requested_mesh_refinement_level_offset"], -1)
            self.assertIn("mapFields", refinement["consequence"])
            record["mesh_digest"] = "0" * 64
            with self.assertRaisesRegex(ValueError, "mesh digest"):
                seed_root_case(state, case, record, refinement_offset=-1, allow_mismatch=True)
            self.assertEqual(seed_root_case(state, case, dict(record, mesh_digest=content_digest(state / "polyMesh")))
                             ["mesh_refinement"]["status"], "match")

    def test_incomplete_state_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            state, _ = self.make_state(root, fields=("U", "p"))
            with self.assertRaisesRegex(ValueError, "missing primary fields"):
                verify_seed_state(state)

    def test_unrecorded_state_is_summarized_without_verification(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            state, _ = self.make_state(root)
            summary = verify_seed_state(state)
            self.assertFalse(summary["record_verified"])
            self.assertEqual(set(summary["fields"]), {f"{n}.gz" for n in REQUIRED_FIELDS})

    def test_flow_model_decides_the_required_fields_and_never_crosses(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            state, _ = self.make_state(root, fields=("U", "nuTilda", "nut"))
            (state / "0/p").write_text("FoamFile { class volScalarField; }\ndimensions [0 2 -2 0 0 0 0];\n")
            summary = verify_seed_state(state, expected_model="incompressible")
            self.assertEqual(summary["flow_model"], "incompressible")
            with self.assertRaisesRegex(ValueError, "never crosses flow models"):
                verify_seed_state(state, expected_model="compressible")
            compressible, _ = self.make_state(root / "c")
            self.assertEqual(verify_seed_state(compressible)["flow_model"], "compressible")
            with self.assertRaisesRegex(ValueError, "never crosses flow models"):
                verify_seed_state(compressible, expected_model="incompressible")


if __name__ == "__main__":
    unittest.main()
