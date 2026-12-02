#!/usr/bin/env python3

import gzip
import math
import tempfile
import unittest
from pathlib import Path

from validate_primary_capture import field_angle_deg, validate_capture


class PrimaryCaptureTests(unittest.TestCase):
    def test_reads_compressed_openfoam_inlet_angle(self):
        angle = 14.5756094743
        vector = (50.0 * math.cos(math.radians(angle)), 50.0 * math.sin(math.radians(angle)))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "U.gz"
            with gzip.open(path, "wt") as stream:
                stream.write(
                    "inletValue uniform "
                    f"({vector[0]:.12g} {vector[1]:.12g} 0);\n"
                )
            self.assertAlmostEqual(field_angle_deg(path), angle, places=8)

    def test_accepts_primary_only_matching_capture(self):
        combined = {"CL": 4.07445, "aoa_deg": 14.5756}
        primary = {
            "CL": 4.07440,
            "aoa_deg": 14.5756,
            "field_scenario": "high_lift",
            "stall_probe_enabled": False,
        }
        report = validate_capture(combined, primary, 14.5756, 0.002, 1.0e-3)
        self.assertTrue(report["validated"])

    def test_primary_report_records_the_terminating_criterion(self):
        combined = {"CL": 4.07445, "aoa_deg": 14.5756}
        primary = {"CL": 4.0744, "aoa_deg": 14.5756, "field_scenario": "high_lift",
                   "stall_probe_enabled": False,
                   "primal_stops": [{"criterion": "residual", "accepted": True, "iteration": 3767}]}
        report = validate_capture(combined, primary, 14.5756, 0.002, 1.0e-3)
        self.assertEqual(report["terminating_criteria"], ["residual"])
        self.assertEqual(report["stop_records"][0]["iteration"], 3767)
        primary.pop("primal_stops")
        self.assertIsNone(validate_capture(combined, primary, 14.5756, 0.002, 1.0e-3)["terminating_criteria"])

    def test_rejects_probe_field(self):
        combined = {"CL": 4.07445, "aoa_deg": 14.5756}
        primary = {
            "CL": 4.07445,
            "aoa_deg": 14.5756,
            "field_scenario": "high_lift",
            "stall_probe_enabled": False,
        }
        report = validate_capture(combined, primary, 13.5756, 0.002, 1.0e-3)
        self.assertFalse(report["validated"])
        self.assertFalse(report["checks"]["field_aoa_matches"])


if __name__ == "__main__":
    unittest.main()
