#!/usr/bin/env python3
"""Regression tests for history-specific design-variable decoding."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import numpy as np

from design_scaling import design_variable_scales, optimizer_to_physical


class DesignScalingTests(unittest.TestCase):
    def test_archived_settings_override_defaults_for_every_design_family(self):
        with tempfile.TemporaryDirectory() as temporary:
            cycle = Path(temporary)
            history = cycle / "OptView.hst"
            history.touch()
            (cycle / "optimizer_settings.json").write_text(
                json.dumps(
                    {
                        "design_variable_scalers": {
                            "aoa": 0.2,
                            "flap_rotation": 0.25,
                            "flap_translation": 80.0,
                            "main_shape": 16.0,
                            "flap_shape": 32.0,
                        }
                    }
                ),
                encoding="utf-8",
            )
            scales = design_variable_scales(history, root=cycle)
            record = {
                "xuser": {
                    "patchV": np.array([2.4]),
                    "flapRotation": np.array([1.0]),
                    "flapTranslation": np.array([0.8, -1.6]),
                    "mainShape": np.full(14, 0.032),
                    "flapShape": np.full(10, -0.064),
                }
            }
            np.testing.assert_allclose(
                optimizer_to_physical(record, "patchV", scales), [12.0]
            )
            np.testing.assert_allclose(
                optimizer_to_physical(record, "flapRotation", scales), [4.0]
            )
            np.testing.assert_allclose(
                optimizer_to_physical(record, "flapTranslation", scales), [0.01, -0.02]
            )
            np.testing.assert_allclose(
                optimizer_to_physical(record, "mainShape", scales), np.full(14, 0.002)
            )
            np.testing.assert_allclose(
                optimizer_to_physical(record, "flapShape", scales), np.full(10, -0.002)
            )

    def test_invalid_archived_scaler_fails_instead_of_silently_corrupting_geometry(self):
        with tempfile.TemporaryDirectory() as temporary:
            cycle = Path(temporary)
            history = cycle / "OptView.hst"
            history.touch()
            (cycle / "optimizer_settings.json").write_text(
                json.dumps({"design_variable_scalers": {"aoa": 0.2}}),
                encoding="utf-8",
            )
            with self.assertRaises(RuntimeError):
                design_variable_scales(history, root=cycle)


if __name__ == "__main__":
    unittest.main()
