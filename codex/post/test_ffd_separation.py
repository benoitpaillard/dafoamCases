#!/usr/bin/env python3
"""Regression tests: no embedded surface point may lie inside both FFD boxes."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import numpy as np

from cad import generate_geometry as gg

ROOT = Path(__file__).resolve().parents[1]
SEED_CAD = ROOT / "handoff" / "restart" / "latest_snappy" / "candidate" / "cad"
SEED_FFD = ROOT / "handoff" / "restart" / "latest_snappy" / "candidate" / "FFD" / "twoElementFFD.xyz"


def read_plot3d(path):
    tokens = Path(path).read_text().split()
    count = int(tokens[0])
    dims = [tuple(int(v) for v in tokens[1 + 3 * b:4 + 3 * b]) for b in range(count)]
    position, blocks = 1 + 3 * count, []
    for ni, nj, nk in dims:
        n = ni * nj * nk
        values = np.array(tokens[position:position + 3 * n], dtype=float)
        position += 3 * n
        blocks.append(values.reshape(3, nk, nj, ni).transpose(3, 2, 1, 0))
    return blocks


def footprint_contains(block, points):
    """Exact membership in a lattice footprint with straight edges (point-in-polygon, z ignored)."""
    polygon = np.vstack([block[:, 0, 0, :2], block[::-1, 1, 0, :2]])
    x, y = points[:, 0], points[:, 1]
    inside = np.zeros(len(points), dtype=bool)
    for (x1, y1), (x2, y2) in zip(polygon, np.roll(polygon, -1, axis=0)):
        crosses = (y1 > y) != (y2 > y)
        with np.errstate(divide="ignore", invalid="ignore"):
            x_cross = x1 + (y - y1) * (x2 - x1) / (y2 - y1)
        inside ^= crosses & (x < x_cross)
    return inside


def profiles(cad_dir):
    return (np.loadtxt(cad_dir / "main.dat", skiprows=1), np.loadtxt(cad_dir / "flap.dat", skiprows=1),
            json.loads((cad_dir / "geometry.json").read_text()))


class FFDSeparationTests(unittest.TestCase):
    def assert_separated(self, blocks, main, flap):
        main_box, flap_box = blocks
        self.assertTrue(np.all(footprint_contains(main_box, main)))
        self.assertTrue(np.all(footprint_contains(flap_box, flap)))
        self.assertFalse(np.any(footprint_contains(main_box, flap)))
        self.assertFalse(np.any(footprint_contains(flap_box, main)))
        for block in blocks:
            for j in range(2):
                edge = block[:, j, 0, :2]
                cross = np.cross(edge[1:] - edge[0], edge[-1] - edge[0])
                np.testing.assert_allclose(cross, 0.0, atol=1e-12)  # collinear: exact straight B-spline edge

    @unittest.skipUnless(SEED_CAD.is_dir(), "seed checkpoint CAD not present")
    def test_pinned_seed_ffd_overlaps_and_regenerated_ffd_separates(self):
        main, flap, metadata = profiles(SEED_CAD)
        old_main, old_flap = read_plot3d(SEED_FFD)
        self.assertGreater(int(np.sum(footprint_contains(old_flap, main))), 0)
        self.assertGreater(int(np.sum(footprint_contains(old_main, flap))), 0)
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / "twoElementFFD.xyz"
            envelope = gg.ffd_only(SEED_CAD, output)
            blocks = read_plot3d(output)
        self.assertEqual([b.shape for b in blocks], [(8, 2, 2, 3), (6, 2, 2, 3)])
        self.assertEqual(envelope["cross_membership"], {"flap_points_in_main_box": 0, "main_points_in_flap_box": 0})
        self.assertGreaterEqual(envelope["flap_separation"]["achieved_clearance_m"],
                                envelope["flap_separation"]["required_clearance_m"])
        self.assert_separated(blocks, main, flap)

    def test_analytic_baseline_geometry_separates(self):
        main = gg.transform(gg.naca4("2412", closed_te=False), chord=0.80, origin=(0.0, 0.0), angle_deg=0.0)
        flap = gg.transform(gg.naca4("2412", closed_te=False), chord=0.32, origin=gg.BASELINE_FLAP_ORIGIN,
                            angle_deg=gg.BASELINE_FLAP_ANGLE_DEG)
        blocks, envelope = gg.build_ffd(main, flap, {"chord_m": 0.80, "origin_m": [0.0, 0.0], "angle_deg": 0.0},
                                        {"chord_m": 0.32, "origin_m": list(gg.BASELINE_FLAP_ORIGIN),
                                         "angle_deg": gg.BASELINE_FLAP_ANGLE_DEG})
        self.assertFalse(any(envelope["cross_membership"].values()))
        self.assert_separated(blocks, main, flap)

    def test_interpenetrating_elements_are_refused(self):
        main = gg.transform(gg.naca4("2412", closed_te=False), chord=0.80, origin=(0.0, 0.0), angle_deg=0.0)
        flap = gg.transform(gg.naca4("2412", closed_te=False), chord=0.32, origin=(0.70, 0.0), angle_deg=0.0)
        with self.assertRaises(RuntimeError):
            gg.build_ffd(main, flap, {"chord_m": 0.80, "origin_m": [0.0, 0.0], "angle_deg": 0.0},
                         {"chord_m": 0.32, "origin_m": [0.70, 0.0], "angle_deg": 0.0})


if __name__ == "__main__":
    unittest.main()
