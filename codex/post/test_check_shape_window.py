#!/usr/bin/env python3

import unittest

from check_shape_window import active_components, parse_selection


class ShapeWindowTests(unittest.TestCase):
    def test_parses_directional_probe_identifier(self):
        self.assertEqual(
            parse_selection("probe_3_-0.125"),
            (3, -0.125, "probe"),
        )

    def test_parses_interpolation_identifier(self):
        self.assertEqual(
            parse_selection("interpolation_12_0.0078125"),
            (12, 0.0078125, "interpolation"),
        )

    def test_fractional_probe_is_not_at_full_shape_bound(self):
        self.assertEqual(
            active_components([-0.125, 0.125], [-1.0, -1.0], [1.0, 1.0], 0.01),
            [],
        )

    def test_full_optimizer_step_reports_bound(self):
        self.assertEqual(
            active_components([-1.0, 0.4], [-1.0, -1.0], [1.0, 1.0], 0.01),
            [0],
        )


if __name__ == "__main__":
    unittest.main()
