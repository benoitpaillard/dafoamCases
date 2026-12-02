#!/usr/bin/env python3
"""Check the SSH tar fetch used for the snappy control bundle without any network."""
import tempfile
import unittest
from pathlib import Path

from package_handoff import fetch_tar, snappy_control_remote, SNAPPY_CONTROL

LOCAL = ["bash", "-c"]  # stands in for ["ssh", ..., host]: the command is one shell string


class FetchTarTests(unittest.TestCase):
    def test_fetches_files_and_directories(self):
        with tempfile.TemporaryDirectory() as source, tempfile.TemporaryDirectory() as out:
            (Path(source) / "d/sub").mkdir(parents=True)
            (Path(source) / "d/sub/a.gz").write_bytes(b"aaa")
            (Path(source) / "r.json").write_text("{}")
            (Path(source) / "skip.log").write_text("x")
            count = fetch_tar(LOCAL, source, ["d", "r.json"], out)
            self.assertEqual(count, 2)
            self.assertEqual((Path(out) / "d/sub/a.gz").read_bytes(), b"aaa")
            self.assertFalse((Path(out) / "skip.log").exists())

    def test_missing_remote_path_fails(self):
        with tempfile.TemporaryDirectory() as source, tempfile.TemporaryDirectory() as out:
            with self.assertRaisesRegex(RuntimeError, "Remote tar failed"):
                fetch_tar(LOCAL, source, ["absent.json"], out)

    def test_escaping_member_is_rejected(self):
        with tempfile.TemporaryDirectory() as source, tempfile.TemporaryDirectory() as out:
            (Path(source) / "in").mkdir()
            (Path(source) / "in/f").write_text("x")
            # The shell string is ignored ($0); the prefix itself emits an archive
            # whose member name climbs out of the destination.
            command = ["bash", "-c", f"tar -C {source}/in -cf - --transform='s,^,../,' f"]
            with self.assertRaisesRegex(RuntimeError, "Unsafe"):
                fetch_tar(command, source, ["f"], out)

    def test_symlink_member_is_rejected(self):
        with tempfile.TemporaryDirectory() as source, tempfile.TemporaryDirectory() as out:
            (Path(source) / "link").symlink_to("/etc/passwd")
            with self.assertRaisesRegex(RuntimeError, "Unsupported"):
                fetch_tar(LOCAL, source, ["link"], out)

    def test_remote_directories_come_from_registry(self):
        registry = {"hosts": {"h": {"seed_paths": {SNAPPY_CONTROL: "/r/remesh_validation/candidates/shape_baseline/case_state"}}}}
        candidate, stage = snappy_control_remote(registry, "h")
        self.assertEqual(str(candidate), "/r/remesh_validation/candidates/shape_baseline")
        self.assertEqual(str(stage), "/r/remesh_validation")
        with self.assertRaises(RuntimeError):
            snappy_control_remote({"hosts": {"h": {}}}, "h")


if __name__ == "__main__":
    unittest.main()
