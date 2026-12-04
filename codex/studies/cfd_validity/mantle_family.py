#!/usr/bin/env python3
"""Mantle mesh of the Oct 5 geometry at a refinement offset k (reference domain).

Reuses studies/mesh_study/mesh_mantle.py (upstream Mantle sources untouched).
Offset k scales every near-body size by 2**-k, as the snappy offset does:
wall cell (LMAX + k), first layer cell, layer stack, wake band and the size
gradient. The far field (0.25 m, LMIN) and the domain are unchanged.

Usage: python mantle_family.py CASE --offset K [--grade 0.18]
Needs HOME such that $HOME/meshers/sources/mantle/proto2d holds sfhm2d_v7.py,
and studies/mesh_study importable (common.py, geometry/).
"""
import argparse
import json
import sys
from pathlib import Path

p = argparse.ArgumentParser()
p.add_argument("case")
p.add_argument("--offset", type=int, required=True)
p.add_argument("--grade", type=float, default=0.18)
p.add_argument("--gridres", type=float, default=12)
p.add_argument("--mesh-study", default=str(Path(__file__).resolve().parents[1] / "mesh_study"))
a = p.parse_args()

sys.path.insert(0, a.mesh_study)
import common as c  # noqa: E402

k = a.offset
f = 2.0 ** -k
c.H_WALL = c.BASE / 2 ** (6 + k)
c.H_WAKE = c.BASE / 2 ** (3 + k)
c.FIRST_CELL = 0.00075 * f
c.LAYER_TOTAL = c.FIRST_CELL * sum(c.GROWTH ** i for i in range(c.N_LAYERS))

import mesh_mantle  # noqa: E402  (computes LMIN/LMAX from the patched constants)

record = {"offset": k, "size_factor": f, "H_WALL": c.H_WALL, "H_WAKE": c.H_WAKE, "FIRST_CELL": c.FIRST_CELL,
          "LAYER_TOTAL": c.LAYER_TOTAL, "grade": a.grade * f, "gridres": a.gridres,
          "LMIN": mesh_mantle.LMIN, "LMAX": mesh_mantle.LMAX}
print("mantle_family:", json.dumps(record), file=sys.stderr)
Path(a.case).mkdir(parents=True, exist_ok=True)
(Path(a.case) / "mantle_family.json").write_text(json.dumps(record, indent=1) + "\n")
sys.argv = ["mesh_mantle.py", a.case, "--grade", repr(a.grade * f), "--gridres", repr(a.gridres)]
mesh_mantle.main()
