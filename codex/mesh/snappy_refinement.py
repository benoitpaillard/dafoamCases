#!/usr/bin/env python3
"""Shift the snappy refinement levels for a mesh-refinement study.

``MESH_REFINEMENT_LEVEL_OFFSET`` (-1, 0 or +1) shifts every explicit feature
edge level, every ``refinementSurfaces`` (min max) level and every
``refinementRegions`` level of ``system/snappyHexMeshDict`` by the same
integer. The blockMesh background (0.25 m cells) is unchanged, so level-0
far-field cells stay identical and each refined zone changes its cell size by
2**-offset.

Layers scale consistently without editing them: the template uses
``relativeSizes true``, so ``finalLayerThickness``/``minThickness`` are
fractions of the local surface cell and ``nSurfaceLayers``/``expansionRatio``
are dimensionless. The layer stack, first-layer height and therefore y+ scale
by 2**-offset together with the surface cells (a self-similar family).
``nCellsBetweenLevels`` counts cells, so the transition buffers scale too.
The generator refuses a template without ``relativeSizes true``.

Offset 0 writes no dictionary: the mesher then reads the unchanged template,
so the reference mesh recipe stays byte-identical. The record (JSON) states
the effective levels and hashes either way.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path

ALLOWED_OFFSETS = (-1, 0, 1)
FEATURE = re.compile(r'(\{\s*file\s+"(?P<name>[^"]+)";\s*level\s+)(?P<level>\d+)(;\s*\})')
SURFACE = re.compile(r'(?P<name>\w+)(\s*\{\s*level\s*\(\s*)(?P<min>\d+)(\s+)(?P<max>\d+)(\s*\))')
REGION = re.compile(r'(?P<name>\w+)(\s*\{\s*mode\s+\w+;\s*levels\s*\(\(\s*[0-9.eE+-]+\s+)(?P<level>\d+)(\s*\)\))')
EXPECTED = {"features": 2, "surfaces": 2, "regions": 2}
LAYER_POLICY = (
    "self_similar_relative: relativeSizes=true, so nSurfaceLayers, expansionRatio, finalLayerThickness and "
    "minThickness are unchanged relative values; absolute layer thickness, first-cell height and y+ scale by "
    "2**-offset with the surface cells")


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def parse_offset(value) -> int:
    try:
        offset = int(str(value).strip())
    except ValueError:
        raise ValueError(f"MESH_REFINEMENT_LEVEL_OFFSET must be -1, 0 or 1; got {value!r}") from None
    if offset not in ALLOWED_OFFSETS or str(value).strip() not in ("-1", "0", "1", "+1"):
        raise ValueError(f"MESH_REFINEMENT_LEVEL_OFFSET must be -1, 0 or 1; got {value!r}")
    return offset


def background_spacing(block_text: str):
    """Return (dx, dy) of the single-block background mesh, or None."""
    vertices = re.search(r"vertices\s*\((.*?)\);", block_text, re.S)
    cells = re.search(r"hex\s*\([^)]*\)\s*\(\s*(\d+)\s+(\d+)\s+\d+\s*\)", block_text)
    if not vertices or not cells:
        return None
    points = [tuple(float(v) for v in p.split()) for p in re.findall(r"\(([^()]*)\)", vertices.group(1))]
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    return ((max(xs) - min(xs)) / int(cells.group(1)), (max(ys) - min(ys)) / int(cells.group(2)))


def shift_levels(template: str, offset: int):
    """Return (text, effective levels) with every refinement level shifted."""
    if not re.search(r"\brelativeSizes\s+true\s*;", template):
        raise ValueError("Layer scaling relies on 'relativeSizes true' in addLayersControls")
    castellated = re.search(r"castellatedMeshControls\s*\{", template)
    snap = re.search(r"\nsnapControls\s*\{", template)
    if not castellated or not snap:
        raise ValueError("castellatedMeshControls/snapControls blocks not found")
    head, body, tail = template[:castellated.end()], template[castellated.end():snap.start()], template[snap.start():]
    levels = {"features": {}, "surfaces": {}, "regions": {}}

    def checked(level: int) -> int:
        shifted = level + offset
        if shifted < 0 or shifted > 10:
            raise ValueError(f"Shifted refinement level {shifted} is outside 0..10")
        return shifted

    def feature(m):
        new = checked(int(m["level"]))
        levels["features"][m["name"]] = {"template": int(m["level"]), "effective": new}
        return f"{m.group(1)}{new}{m.group(4)}"

    def surface(m):
        lo, hi = checked(int(m["min"])), checked(int(m["max"]))
        levels["surfaces"][m["name"]] = {"template": [int(m["min"]), int(m["max"])], "effective": [lo, hi]}
        return f"{m['name']}{m.group(2)}{lo}{m.group(4)}{hi}{m.group(6)}"

    def region(m):
        new = checked(int(m["level"]))
        levels["regions"][m["name"]] = {"template": int(m["level"]), "effective": new}
        return f"{m['name']}{m.group(2)}{new}{m.group(4)}"

    body, n_features = FEATURE.subn(feature, body)
    body, n_surfaces = SURFACE.subn(surface, body)
    body, n_regions = REGION.subn(region, body)
    counts = {"features": n_features, "surfaces": n_surfaces, "regions": n_regions}
    if counts != EXPECTED:
        raise ValueError(f"Unexpected refinement entries {counts}; expected {EXPECTED}. Update the generator.")
    return head + body + tail, levels


def build(template_path: Path, offset: int, output_path: Path, block_path: Path | None = None) -> dict:
    template = template_path.read_text()
    text, levels = shift_levels(template, offset)
    record = {
        "schema_version": 1,
        "mesh_refinement_level_offset": offset,
        "template": str(template_path), "template_sha256": sha256(template),
        "effective_dict": None, "effective_dict_sha256": sha256(template),
        "levels": levels,
        "block_mesh": "unchanged (background cells and level-0 far field identical at every offset)",
        "layer_policy": LAYER_POLICY,
        "cell_size_factor": 2.0 ** -offset,
    }
    if block_path is not None and block_path.is_file():
        spacing = background_spacing(block_path.read_text())
        if spacing:
            finest = max(v["effective"][1] for v in levels["surfaces"].values())
            record["background_spacing_m"] = list(spacing)
            record["nominal_finest_surface_cell_m"] = spacing[0] / 2 ** finest
    if offset != 0:
        header = (f"// Generated by mesh/snappy_refinement.py from {template_path.name} "
                  f"(sha256 {record['template_sha256']}) with MESH_REFINEMENT_LEVEL_OFFSET={offset}.\n")
        text = header + text
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(text)
        record["effective_dict"] = str(output_path)
        record["effective_dict_sha256"] = sha256(text)
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--offset", required=True, help="-1, 0 or 1")
    parser.add_argument("--template", type=Path, default=Path("system/snappyHexMeshDict"))
    parser.add_argument("--block-mesh-dict", type=Path, default=Path("system/blockMeshDict"))
    parser.add_argument("--output", type=Path, default=Path("logs/mesh_refinement/snappyHexMeshDict"))
    parser.add_argument("--record", type=Path, default=Path("logs/mesh_refinement.json"))
    args = parser.parse_args()
    record = build(args.template, parse_offset(args.offset), args.output, args.block_mesh_dict)
    args.record.parent.mkdir(parents=True, exist_ok=True)
    args.record.write_text(json.dumps(record, indent=2) + "\n")
    print(record["effective_dict"] or args.template)


if __name__ == "__main__":
    main()
