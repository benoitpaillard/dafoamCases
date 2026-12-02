#!/usr/bin/env python3
"""Check the snappy refinement-offset generator against the real template."""
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from mesh.snappy_refinement import build, parse_offset, shift_levels  # noqa: E402

TEMPLATE = ROOT / "system/snappyHexMeshDict"
BLOCK = ROOT / "system/blockMeshDict"


def levels(text):
    return (re.findall(r'file\s+"[^"]+";\s*level\s+(\d+)', text),
            re.findall(r"level\s*\(\s*(\d+)\s+(\d+)\s*\)", text),
            re.findall(r"levels\s*\(\(\s*\S+\s+(\d+)\s*\)\)", text))


class SnappyRefinementTests(unittest.TestCase):
    def test_offset_zero_keeps_template_and_writes_no_dict(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "dict"
            record = build(TEMPLATE, 0, output, BLOCK)
            self.assertFalse(output.exists())
            self.assertIsNone(record["effective_dict"])
            self.assertEqual(record["effective_dict_sha256"], record["template_sha256"])
            self.assertEqual(record["levels"]["surfaces"]["main"]["effective"], [5, 6])
            self.assertEqual(record["background_spacing_m"], [0.25, 0.25])
            self.assertAlmostEqual(record["nominal_finest_surface_cell_m"], 0.25 / 64)

    def test_every_level_shifts_and_nothing_else_changes(self):
        template = TEMPLATE.read_text()
        base = levels(template)
        for offset in (-1, 1):
            text, effective = shift_levels(template, offset)
            shifted = levels(text)
            self.assertEqual([int(v) + offset for v in base[0]], [int(v) for v in shifted[0]])
            self.assertEqual([(int(a) + offset, int(b) + offset) for a, b in base[1]],
                             [(int(a), int(b)) for a, b in shifted[1]])
            self.assertEqual([int(v) + offset for v in base[2]], [int(v) for v in shifted[2]])
            strip = lambda s: re.sub(r"\d+", "#", s)  # noqa: E731
            self.assertEqual(strip(text), strip(template))
            # Layer controls and the blockMesh background are untouched.
            block = lambda s: s[s.index("addLayersControls"):]  # noqa: E731
            self.assertEqual(block(text), block(template))
            self.assertEqual(effective["regions"]["wake"]["effective"], 3 + offset)

    def test_generated_dict_is_recorded(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "dict"
            record = build(TEMPLATE, 1, output, BLOCK)
            self.assertTrue(output.is_file())
            self.assertIn("MESH_REFINEMENT_LEVEL_OFFSET=1", output.read_text().splitlines()[0])
            self.assertEqual(record["cell_size_factor"], 0.5)
            self.assertAlmostEqual(record["nominal_finest_surface_cell_m"], 0.25 / 128)
            json.dumps(record)

    def test_bad_inputs_are_refused(self):
        for value in ("2", "-2", "x", "", "0.5"):
            with self.assertRaises(ValueError):
                parse_offset(value)
        self.assertEqual(parse_offset("+1"), 1)
        template = TEMPLATE.read_text()
        with self.assertRaisesRegex(ValueError, "relativeSizes"):
            shift_levels(template.replace("relativeSizes true;", "relativeSizes false;"), 1)
        with self.assertRaisesRegex(ValueError, "Unexpected refinement entries"):
            shift_levels(template.replace("wake { mode inside;", "wake { mode distance;", 1)
                         .replace("levels ((1e15 3))", "levels ((0.1 3) (0.2 2))"), 1)
        with self.assertRaisesRegex(ValueError, "outside"):
            shift_levels(template.replace("levels ((1e15 3))", "levels ((1e15 0))"), -1)


if __name__ == "__main__":
    unittest.main()
