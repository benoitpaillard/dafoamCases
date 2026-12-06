#!/usr/bin/env python3
"""Let both scenarios' adjoints rename the shared primal solution folder without colliding.

Both MPhys scenarios (high lift and the stall probe) share one DAFoam solver and one case
directory, but each ``DAFoamSolver`` component keeps its own ``solution_counter`` (starting at 1).
At the first adjoint of each scenario, ``mphys_dafoam.DAFoamSolver.solve_linear`` calls
``PYDAFOAM.renameSolution(counter)``, which moves the latest time folder (>= 1) to
``"%g" % (counter / 1e4)``. The second scenario finds ``0.0001`` already present and DAFoam raises
"already exists, moving failed!" (pilot_totals, December 5, 2026, incompressible Mantle +1).

The rename only names post-processing folders, but its ``renamed`` flag also triggers the
preconditioner rebuild for that adjoint. ``install`` wraps ``renameSolution``: when the target
already exists, the latest folder is moved to the next free name ``(counter + k/10) / 1e4``
(k = 1..9, never an integer counter name) and the call reports ``renamed = True`` exactly as an
uncontested rename would; when the
latest folder is already gone (cached latest time), nothing is moved and ``renamed = True`` is
still reported. Every other case runs the original unchanged.
"""

from __future__ import annotations

import functools
import os
import shutil

MARKER = "_rename_guard"


def free_target(check_path, sol_index, exists=os.path.isdir):
    """First free fallback name for ``sol_index`` (None when all nine are taken)."""
    for k in range(1, 10):
        name = "%g" % ((sol_index + k / 10.0) / 1e4)
        if not exists(os.path.join(check_path, name)):
            return name
    return None


def install(pydafoam_class):
    original = pydafoam_class.renameSolution
    if getattr(original, MARKER, False):
        return original

    @functools.wraps(original)
    def renameSolution(self, solIndex):
        root = os.getcwd()
        check_path = os.path.join(root, "processor%d" % self.comm.rank) if self.parallel else root
        latest = self.solver.getLatestTime()
        primary = os.path.join(check_path, "%g" % (solIndex / 1e4))
        if latest < 1.0 or not os.path.isdir(primary):
            return original(self, solIndex)
        target = free_target(check_path, solIndex)
        src = os.path.join(check_path, "%g" % latest)
        if target is None:
            return original(self, solIndex)  # keep DAFoam's own error path
        if not os.path.isdir(src):
            # DAFoam's latest time can be a cached value whose folder the other scenario already
            # renamed; nothing is left to move, but this adjoint still needs its PC rebuild.
            print("rename_guard: %s exists and time %g is gone; nothing moved" % (primary, latest), flush=True)
            return "%g" % latest, True
        print("rename_guard: %s exists; moving time %g to %s" % (primary, latest, target), flush=True)
        shutil.move(src, os.path.join(check_path, target))
        return target, True

    setattr(renameSolution, MARKER, True)
    pydafoam_class.renameSolution = renameSolution
    return renameSolution
