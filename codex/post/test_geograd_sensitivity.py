#!/usr/bin/env python3
"""Regression tests for the two-surface GeoGrad sensitivity correction."""

from __future__ import annotations

import unittest

import numpy as np

from geograd_sensitivity import MARKER, install


class _DVGeo:
    def __init__(self, sens):
        self.sens = sens  # per-surface dI/dx contribution, by design variable


class _ShippedConstraint:
    """Mimics the shipped pyGeo bug: the surface-2 block assigns over the surface-1 block."""

    def __init__(self, dvgeo1, dvgeo2):
        self.name = "slotGeoGrad"
        self.DVGeo1, self.DVGeo2 = dvgeo1, dvgeo2

    def evalFunctionsSens(self, funcsSens, config=None):
        ks, perim = {}, {}
        if self.DVGeo1 is not None:
            for key, value in self.DVGeo1.sens["surface1"].items():
                ks[key] = np.array(value)
                perim[key] = 2.0 * np.array(value)
        if self.DVGeo2 is not None:
            for key, value in self.DVGeo2.sens["surface2"].items():
                ks[key] = np.array(value)
                perim[key] = 2.0 * np.array(value)
        funcsSens[self.name + "_KS"] = ks
        funcsSens[self.name + "_perim"] = perim


class GeoGradSensitivityTests(unittest.TestCase):
    def setUp(self):
        self.cls = type("Constraint", (_ShippedConstraint,), {})
        shared = _DVGeo({
            "surface1": {"mainShape": [[1.0, 2.0]], "flapShape": [[0.0, 0.0]]},
            "surface2": {"mainShape": [[0.0, 0.0]], "flapShape": [[3.0, 4.0]]},
        })
        self.shared = shared

    def test_shipped_behaviour_loses_surface_one(self):
        funcs = {}
        self.cls(self.shared, self.shared).evalFunctionsSens(funcs)
        np.testing.assert_array_equal(funcs["slotGeoGrad_KS"]["mainShape"], [[0.0, 0.0]])

    def test_install_sums_both_surfaces_for_a_shared_dvgeo(self):
        self.assertTrue(install(self.cls))
        funcs = {}
        self.cls(self.shared, self.shared).evalFunctionsSens(funcs)
        np.testing.assert_array_equal(funcs["slotGeoGrad_KS"]["mainShape"], [[1.0, 2.0]])
        np.testing.assert_array_equal(funcs["slotGeoGrad_KS"]["flapShape"], [[3.0, 4.0]])
        np.testing.assert_array_equal(funcs["slotGeoGrad_perim"]["mainShape"], [[2.0, 4.0]])

    def test_install_is_idempotent_and_restores_dvgeo_references(self):
        self.assertTrue(install(self.cls))
        self.assertFalse(install(self.cls))
        self.assertTrue(getattr(self.cls.evalFunctionsSens, MARKER))
        constraint = self.cls(self.shared, self.shared)
        constraint.evalFunctionsSens({})
        self.assertIs(constraint.DVGeo1, self.shared)
        self.assertIs(constraint.DVGeo2, self.shared)

    def test_single_dvgeo_uses_the_shipped_method(self):
        install(self.cls)
        funcs = {}
        self.cls(self.shared, None).evalFunctionsSens(funcs)
        np.testing.assert_array_equal(funcs["slotGeoGrad_KS"]["mainShape"], [[1.0, 2.0]])

    def test_separate_dvgeos_take_the_union_of_design_variables(self):
        install(self.cls)
        first = _DVGeo({"surface1": {"a": [[1.0]]}})
        second = _DVGeo({"surface2": {"b": [[5.0]]}})
        funcs = {}
        self.cls(first, second).evalFunctionsSens(funcs)
        self.assertEqual(sorted(funcs["slotGeoGrad_KS"]), ["a", "b"])


if __name__ == "__main__":
    unittest.main()
