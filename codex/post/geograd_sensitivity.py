#!/usr/bin/env python3
"""Correct pyGeo GeoGrad (TriangulatedSurfaceConstraint) sensitivities when both surfaces move.

In the solver image's pyGeo (``pygeo/constraints/areaConstraint.py``),
``TriangulatedSurfaceConstraint.evalFunctionsSens`` assigns the surface-2 contribution over the surface-1
contribution (``tmpTotalKS[key] = ...`` in both blocks) when both surfaces have a DVGeo. runScript.py
embeds the main and flap GeoGrad prisms in the same DVGeo, so the slot KS/perimeter totals lost every
main-element term: the slot KS total was identically zero for all mainShape variables while the value
changed (T09; confirmed against central finite differences by the November 11, 2026 chain check).

The correction evaluates each surface alone with the shipped method and sums the dictionaries per design
variable. It is exact whether or not a future pyGeo accumulates internally, because each single-surface
evaluation is then unchanged.
"""

from __future__ import annotations

import numpy as np

MARKER = "_accumulates_both_surfaces"


def accumulating_sensitivities(original):
    """Return an ``evalFunctionsSens`` that adds the surface-1 and surface-2 contributions."""

    def evalFunctionsSens(self, funcsSens, config=None):
        if self.DVGeo1 is None or self.DVGeo2 is None:
            return original(self, funcsSens, config)
        dvgeo1, dvgeo2 = self.DVGeo1, self.DVGeo2
        parts = []
        try:
            for keep_first in (True, False):
                self.DVGeo1, self.DVGeo2 = (dvgeo1, None) if keep_first else (None, dvgeo2)
                part = {}
                original(self, part, config)
                parts.append(part)
        finally:
            self.DVGeo1, self.DVGeo2 = dvgeo1, dvgeo2
        for name in (self.name + "_KS", self.name + "_perim"):
            total = {}
            for part in parts:
                for key, value in part.get(name, {}).items():
                    total[key] = total[key] + value if key in total else np.array(value, copy=True)
            funcsSens[name] = total
        return None

    setattr(evalFunctionsSens, MARKER, True)
    evalFunctionsSens.__doc__ = original.__doc__
    return evalFunctionsSens


def install(constraint_class) -> bool:
    """Patch ``constraint_class.evalFunctionsSens`` once; return True if it was patched now."""
    current = constraint_class.evalFunctionsSens
    if getattr(current, MARKER, False):
        return False
    constraint_class.evalFunctionsSens = accumulating_sensitivities(current)
    return True
