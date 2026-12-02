#!/usr/bin/env python3
"""Regression tests for fresh-mesh trust-window decisions."""

from __future__ import annotations

import unittest
import json
import tempfile
from pathlib import Path

from model_agreement import agreement_decision, update_radius, validation_points


class ModelAgreementTests(unittest.TestCase):
    def point(self, predicted, actual, base=3.0):
        predicted_gain = predicted - base
        actual_gain = actual - base
        return {
            "candidate": "test",
            "validated_cl": actual,
            "predicted_gain": predicted_gain,
            "actual_gain": actual_gain,
            "agreement_ratio": actual_gain / predicted_gain,
        }

    def test_false_gain_shrinks_window(self):
        result = agreement_decision(
            [self.point(3.2, 2.95)], 3.0, 0.002, 0.10, 0.75
        )
        self.assertEqual(result["decision"], "shrink")

    def test_good_gain_expands_window(self):
        result = agreement_decision(
            [self.point(3.2, 3.18)], 3.0, 0.002, 0.10, 0.75
        )
        self.assertEqual(result["decision"], "expand")

    def test_radius_limits_are_hard(self):
        self.assertEqual(update_radius(1.0, "shrink", 0.75, 4.0, 0.5, 1.5), 0.75)
        self.assertEqual(update_radius(3.0, "expand", 0.5, 4.0, 0.5, 1.5), 4.0)

    def test_hybrid_gains_use_each_backends_baseline(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "candidate").mkdir()
            (root / "candidate/validation.json").write_text(json.dumps({
                "restartable": True, "optimizer_cl": 3.44, "validated_cl": 3.30,
            }))
            points = validation_points(root, base_cl=3.28, exploration_base_cl=3.40)
            self.assertAlmostEqual(points[0]["predicted_gain"], 0.04)
            self.assertAlmostEqual(points[0]["actual_gain"], 0.02)
            self.assertAlmostEqual(points[0]["agreement_ratio"], 0.5)
            result = agreement_decision(points, 3.28, 0.002, 0.10, 0.75)
            self.assertEqual(result["decision"], "keep")


if __name__ == "__main__":
    unittest.main()
