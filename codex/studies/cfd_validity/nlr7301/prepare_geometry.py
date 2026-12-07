#!/usr/bin/env python3
"""NLR7301 (ECARP nominal, 2.6 % gap, 20 deg flap) profiles in the mesh_study convention.

mesh_study/common.profiles() expects, per element, a header line then a closed counter-clockwise
polyline whose last->first segment is the blunt trailing edge. The ECARP files (data/, copied from
the multifoil project validation data, MIT licence, see data/SOURCE.md) are clockwise: they are
reversed, nothing else is changed (no scaling, no smoothing; clean chord 1 = reference chord).
Usage: prepare_geometry.py OUTPUT_GEOMETRY_DIR
"""
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent


def signed_area(xy):
    x, y = xy[:, 0], xy[:, 1]
    return 0.5 * float(np.sum(x * np.roll(y, -1) - np.roll(x, -1) * y))


def main():
    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    for name, src in (("main", "NLR7301MainECARP.dat"), ("flap", "NLR7301FlapECARP.dat")):
        xy = np.loadtxt(HERE / "data" / src, skiprows=1)
        if signed_area(xy) < 0:
            xy = xy[::-1]
        assert signed_area(xy) > 0 and np.all(np.linalg.norm(np.diff(xy, axis=0), axis=1) > 1e-9)
        assert np.linalg.norm(xy[0] - xy[-1]) < 2e-3, "blunt TE expected between first and last point"
        np.savetxt(out / f"{name}.dat", xy, fmt="%.12e", header=f"NLR7301_{name}_ECARP_ccw", comments="")
        print(name, len(xy), "points, area %.6f, x %.4f..%.4f" % (signed_area(xy), xy[:, 0].min(), xy[:, 0].max()))


if __name__ == "__main__":
    main()
