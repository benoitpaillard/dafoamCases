import os
import tempfile
import unittest

import rename_guard


class Comm:
    rank = 0


class FakeSolverCore:
    def __init__(self, latest):
        self.latest = latest

    def getLatestTime(self):
        return self.latest


class FakeDAFoam:
    """Mirrors PYDAFOAM.renameSolution for a serial case."""

    def __init__(self, latest):
        self.comm, self.parallel, self.solver = Comm(), False, FakeSolverCore(latest)

    def renameSolution(self, solIndex):
        latest = self.solver.getLatestTime()
        if latest < 1.0:
            return latest, False
        dst = "%g" % (solIndex / 1e4)
        if os.path.isdir(dst):
            raise RuntimeError("%s already exists, moving failed!" % dst)
        os.rename("%g" % latest, dst)
        return dst, True


class RenameGuardTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cwd = os.getcwd()
        os.chdir(self.tmp.name)
        self.cls = type("D", (FakeDAFoam,), {})
        rename_guard.install(self.cls)

    def tearDown(self):
        os.chdir(self.cwd)
        self.tmp.cleanup()

    def test_second_scenario_gets_a_free_name(self):
        os.mkdir("3522")
        self.assertEqual(self.cls(3522).renameSolution(1), ("0.0001", True))
        os.mkdir("3522")  # rewritten before the probe adjoint
        self.assertEqual(self.cls(3522).renameSolution(1), ("0.00011", True))
        self.assertTrue(os.path.isdir("0.0001") and os.path.isdir("0.00011"))
        self.assertFalse(os.path.isdir("3522"))

    def test_uncontested_and_small_times_use_original(self):
        self.assertEqual(self.cls(0.0001).renameSolution(1), (0.0001, False))
        os.mkdir("4000")
        self.assertEqual(self.cls(4000).renameSolution(2), ("0.0002", True))

    def test_cached_latest_time_without_folder(self):
        os.mkdir("3522")
        self.cls(3522).renameSolution(1)
        self.assertEqual(self.cls(3522).renameSolution(1), ("3522", True))

    def test_install_is_idempotent(self):
        first = self.cls.renameSolution
        rename_guard.install(self.cls)
        self.assertIs(self.cls.renameSolution, first)


if __name__ == "__main__":
    unittest.main()
