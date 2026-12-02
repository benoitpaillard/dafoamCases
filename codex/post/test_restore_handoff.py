#!/usr/bin/env python3
"""Check integrity verification without touching the working CFD case."""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from restore_handoff import default_checkpoint, mesh_digest, restore, verify_bundle


class VerifyBundleTests(unittest.TestCase):
    def make_bundle(self, root, entry="evidence/result.json"):
        data = b'{"validated_cl": 3.39}\n'
        path = root / "evidence/result.json"
        path.parent.mkdir()
        path.write_bytes(data)
        (root / "manifest.json").write_text(json.dumps({
            "schema_version": 1,
            "files": [{"path": entry, "bytes": len(data),
                       "sha256": hashlib.sha256(data).hexdigest()}],
        }))
        return path

    def test_intact_bundle(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.make_bundle(root)
            self.assertEqual(len(verify_bundle(root)["files"]), 1)

    def test_modified_payload(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = self.make_bundle(root)
            path.write_bytes(path.read_bytes().replace(b'3.39', b'9.99'))
            with self.assertRaisesRegex(ValueError, "Checksum mismatch"):
                verify_bundle(root)

    def test_missing_payload(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = self.make_bundle(root)
            path.unlink()
            with self.assertRaisesRegex(ValueError, "Missing"):
                verify_bundle(root)

    def test_parent_path_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.make_bundle(root, "../outside.json")
            with self.assertRaisesRegex(ValueError, "Unsafe"):
                verify_bundle(root)


class NewBundleRestoreTests(unittest.TestCase):
    """A handoff_<date>/ style bundle: bundle-relative paths, digest-checked restore."""

    def make_bundle(self, root, field_hash=None):
        candidate = root / "restart/ck/candidate"
        files = {"cad/main.dat": b"m", "cad/flap.dat": b"f", "cad/geometry.json": b"{}",
                 "FFD/twoElementFFD.xyz": b"x", "case_state/polyMesh/points.gz": b"pts",
                 "case_state/polyMesh/sets/a.gz": b"s", "case_state/0/U.gz": b"uu"}
        for name, data in files.items():
            (candidate / name).parent.mkdir(parents=True, exist_ok=True)
            (candidate / name).write_bytes(data)
        (root / "restart/ck/validation.json").write_text(json.dumps(
            {"validated_cl": 3.3, "selected_candidate_dir": "restart/ck/candidate"}))
        entry = {"report": "restart/ck/validation.json", "mesh_backend": "snappy",
                 "mesh_digest": mesh_digest(candidate / "case_state/polyMesh"),
                 "primary_fields": {"U": field_hash or hashlib.sha256(b"uu").hexdigest()}}
        return {"schema_version": 1, "paths_relative_to": "bundle", "checkpoints": {"ck": entry}}

    def test_restore_into_target_root_and_digest_check(self):
        with tempfile.TemporaryDirectory() as bundle_dir, tempfile.TemporaryDirectory() as target_dir:
            bundle, target = Path(bundle_dir), Path(target_dir)
            manifest = self.make_bundle(bundle)
            self.assertEqual(default_checkpoint(manifest), "ck")
            result = restore(bundle, manifest, "ck", False, False, target)
            self.assertEqual(result["verified_against_manifest"]["mesh_digest"],
                             manifest["checkpoints"]["ck"]["mesh_digest"])
            self.assertEqual((target / "0/U.gz").read_bytes(), b"uu")
            self.assertEqual((target / "constant/polyMesh/sets/a.gz").read_bytes(), b"s")
            self.assertEqual((target / "logs/active_mesh_backend.txt").read_text(), "snappy\n")
            with self.assertRaisesRegex(RuntimeError, "already exists"):
                restore(bundle, manifest, "ck", False, False, target)

    def test_field_hash_mismatch_is_reported(self):
        with tempfile.TemporaryDirectory() as bundle_dir, tempfile.TemporaryDirectory() as target_dir:
            manifest = self.make_bundle(Path(bundle_dir), field_hash="0" * 64)
            with self.assertRaisesRegex(RuntimeError, "field U"):
                restore(Path(bundle_dir), manifest, "ck", False, False, Path(target_dir))

    def test_unknown_checkpoint_and_recovery_are_rejected(self):
        with tempfile.TemporaryDirectory() as bundle_dir, tempfile.TemporaryDirectory() as target_dir:
            manifest = self.make_bundle(Path(bundle_dir))
            with self.assertRaisesRegex(ValueError, "no checkpoint"):
                restore(Path(bundle_dir), manifest, "latest_snappy", False, False, Path(target_dir))
            with self.assertRaisesRegex(ValueError, "Recovery"):
                restore(Path(bundle_dir), manifest, "ck", True, False, Path(target_dir))


if __name__ == "__main__":
    unittest.main()
