#!/usr/bin/env python3
"""Summarize the Gmsh element topology and OpenFOAM quality report."""

from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from pathlib import Path


ELEMENT_NAMES = {
    1: "line",
    2: "triangle",
    3: "quadrilateral",
    4: "tetrahedron",
    5: "hexahedron",
    6: "prism",
    7: "pyramid",
    15: "point",
}
VOLUME_TYPES = {4, 5, 6, 7}
FLOAT_PATTERN = r"([+\-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+\-]?\d+)?)"


def parse_msh(path: Path) -> tuple[dict[str, int], list[str]]:
    counts: Counter[str] = Counter()
    physical_names: list[str] = []
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    index = 0
    while index < len(lines):
        if lines[index] == "$PhysicalNames":
            count = int(lines[index + 1])
            for row in lines[index + 2 : index + 2 + count]:
                match = re.match(r'\s*\d+\s+\d+\s+"(.*)"\s*$', row)
                if match:
                    physical_names.append(match.group(1))
            index += count + 2
        elif lines[index] == "$Elements":
            count = int(lines[index + 1])
            for row in lines[index + 2 : index + 2 + count]:
                fields = row.split()
                element_type = int(fields[1])
                counts[ELEMENT_NAMES.get(element_type, f"type_{element_type}")] += 1
                if element_type in VOLUME_TYPES:
                    counts["volume_cells"] += 1
                    if element_type != 5:
                        counts["non_hexahedral_volume_cells"] += 1
            index += count + 2
        index += 1
    return dict(counts), sorted(physical_names)


def capture_float(pattern: str, text: str) -> float | None:
    matches = re.findall(pattern, text, flags=re.MULTILINE)
    return float(matches[-1]) if matches else None


def parse_check_mesh(path: Path) -> dict[str, object]:
    text = path.read_text(encoding="utf-8", errors="replace") if path.exists() else ""
    fluid_zone = re.search(
        r"(?m)^\s*fluid\s+(\d+)\s+\d+\s+" + FLOAT_PATTERN,
        text,
    )
    return {
        "raw_mesh_ok": "Mesh OK." in text and "Failed" not in text,
        "max_aspect_ratio": capture_float(
            r"Max aspect ratio\s*[:=]\s*" + FLOAT_PATTERN, text
        ),
        "max_non_orthogonality_deg": capture_float(
            r"Mesh non-orthogonality Max:\s*" + FLOAT_PATTERN, text
        ),
        "max_skewness": capture_float(r"Max skewness\s*=\s*" + FLOAT_PATTERN, text),
        "minimum_volume_m3": capture_float(r"Min volume\s*=\s*" + FLOAT_PATTERN, text),
        "failed_checks": int(capture_float(r"Failed (\d+) mesh checks", text) or 0),
        "fluid_cell_zone_cells": int(fluid_zone.group(1)) if fluid_zone else None,
    }


def parse_boundary(path: Path) -> dict[str, dict[str, object]]:
    """Read the patch types and face counts from an OpenFOAM boundary file."""
    text = path.read_text(encoding="utf-8", errors="replace") if path.exists() else ""
    patches: dict[str, dict[str, object]] = {}
    for name in ("inout", "main", "flap", "sym", "defaultFaces"):
        block = re.search(
            rf"(?ms)^\s*{re.escape(name)}\s*$\s*\{{(.*?)^\s*\}}",
            text,
        )
        if not block:
            continue
        patch_type = re.search(r"\btype\s+([^;\s]+)\s*;", block.group(1))
        n_faces = re.search(r"\bnFaces\s+(\d+)\s*;", block.group(1))
        patches[name] = {
            "type": patch_type.group(1) if patch_type else None,
            "nFaces": int(n_faces.group(1)) if n_faces else None,
        }
    return patches


def parse_body_fitted_topology(
    generator_path: Path, merge_path: Path
) -> tuple[dict[str, object], list[str]]:
    generator = json.loads(generator_path.read_text(encoding="utf-8"))
    merged = json.loads(merge_path.read_text(encoding="utf-8"))
    topology = generator.get("topology", {})
    errors: list[str] = []
    if generator.get("generator") != "two_continuous_body_fitted_ogrids_v1":
        errors.append("generator metadata is not the body-fitted O-grid schema")
    if int(topology.get("structured_zones", 0)) != 2:
        errors.append("body-fitted topology must contain exactly two structured zones")
    if not topology.get("periodic_circumferential"):
        errors.append("body-fitted zones are not periodic in the circumferential direction")
    if not topology.get("conformal_outer_core_interface") or not merged.get("conformal"):
        errors.append("O-grid/core interfaces are not conformal")
    if topology.get("overset") or topology.get("ami") or merged.get("overset") or merged.get("ami"):
        errors.append("body-fitted topology unexpectedly uses overset or AMI interfaces")
    wall_intervals = generator.get("wall_intervals", {})
    matches = merged.get("interface_node_matches", {})
    wall_edges = merged.get("wall_edges", {})
    circumferential_refinement = int(merged.get("circumferential_refinement", 1))
    for name in ("main", "flap"):
        expected = int(wall_intervals.get(name, 0)) * circumferential_refinement
        if expected <= 0:
            errors.append(f"body-fitted {name} zone has no wall intervals")
        if int(matches.get(name, -1)) != expected:
            errors.append(f"{name} O-grid/core interface node count does not match")
        if int(wall_edges.get(name, -1)) != expected:
            errors.append(f"{name} wall edge count does not match its structured zone")
    return (
        {
            "generator": generator.get("generator"),
            **topology,
            "radial_cells": generator.get("radial_cells"),
            "wall_intervals": wall_intervals,
            "outer_ring_clearance_m": generator.get("outer_ring_clearance_m"),
            "minimum_first_cell_height_m": generator.get("minimum_first_cell_height_m"),
            "interface_node_matches": matches,
            "circumferential_refinement": circumferential_refinement,
            "structured_quad_cells": merged.get("structured_quad_cells"),
            "outer_core_cells": merged.get("outer_core_cells"),
            "total_2d_cells": merged.get("total_2d_cells"),
        },
        errors,
    )


def parse_multiblock_topology(
    geo_path: Path, metadata_path: Path
) -> tuple[dict[str, object], list[str]]:
    errors: list[str] = []
    geo = geo_path.read_text(encoding="utf-8", errors="replace")
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    fixed = metadata.get("fixed_topology", {})
    plane_surfaces = len(re.findall(r"(?m)^Plane Surface\(", geo))
    transfinite_surfaces = len(re.findall(r"(?m)^Transfinite Surface\s*\{", geo))
    recombined_surfaces = len(re.findall(r"(?m)^Recombine Surface\s*\{", geo))
    expected_blocks = int(fixed.get("total_transfinite_blocks", 0))
    if metadata.get("generator") != "explicit_transfinite_multiblock_v1":
        errors.append("generator metadata is not the explicit multi-block schema")
    if expected_blocks <= 0:
        errors.append("multi-block metadata contains no blocks")
    if not fixed.get("all_blocks_four_sided"):
        errors.append("multi-block metadata does not guarantee four-sided blocks")
    if not fixed.get("all_blocks_transfinite"):
        errors.append("multi-block metadata does not guarantee transfinite blocks")
    if not fixed.get("dedicated_wake_blocks") or int(fixed.get("wake_blocks", 0)) <= 0:
        errors.append("multi-block topology contains no dedicated wake blocks")
    if not fixed.get("dedicated_slot_blocks") or int(fixed.get("slot_blocks", 0)) <= 0:
        errors.append("multi-block topology contains no dedicated slot blocks")
    if not (
        plane_surfaces
        == transfinite_surfaces
        == recombined_surfaces
        == expected_blocks
    ):
        errors.append(
            "explicit block declaration counts disagree: "
            f"plane={plane_surfaces}, transfinite={transfinite_surfaces}, "
            f"recombined={recombined_surfaces}, expected={expected_blocks}"
        )
    return (
        {
            "generator": metadata.get("generator"),
            "plane_surfaces": plane_surfaces,
            "transfinite_surfaces": transfinite_surfaces,
            "recombined_surfaces": recombined_surfaces,
            **fixed,
        },
        errors,
    )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--msh", type=Path, required=True)
    parser.add_argument("--check-mesh", type=Path, required=True)
    parser.add_argument("--boundary", type=Path, required=True)
    parser.add_argument("--multiblock-geo", type=Path)
    parser.add_argument("--multiblock-metadata", type=Path)
    parser.add_argument("--body-fitted-metadata", type=Path)
    parser.add_argument("--body-fitted-merge-metadata", type=Path)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--strict-all-hex", action="store_true")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    counts, physical_names = parse_msh(args.msh)
    quality = parse_check_mesh(args.check_mesh)
    openfoam_patches = parse_boundary(args.boundary)
    multiblock_topology: dict[str, object] | None = None
    body_fitted_topology: dict[str, object] | None = None
    config = json.loads(args.config.read_text(encoding="utf-8"))
    limits = config["quality"]
    required_patches = {"front", "back", "inout", "main", "flap", "fluid"}
    errors: list[str] = []
    if bool(args.multiblock_geo) != bool(args.multiblock_metadata):
        errors.append("multi-block geometry and metadata must be supplied together")
    elif args.multiblock_geo and args.multiblock_metadata:
        multiblock_topology, topology_errors = parse_multiblock_topology(
            args.multiblock_geo, args.multiblock_metadata
        )
        errors.extend(topology_errors)
    if bool(args.body_fitted_metadata) != bool(args.body_fitted_merge_metadata):
        errors.append("body-fitted generator and merge metadata must be supplied together")
    elif args.body_fitted_metadata and args.body_fitted_merge_metadata:
        body_fitted_topology, topology_errors = parse_body_fitted_topology(
            args.body_fitted_metadata, args.body_fitted_merge_metadata
        )
        errors.extend(topology_errors)
    missing = sorted(required_patches - set(physical_names))
    if missing:
        errors.append(f"missing physical groups: {', '.join(missing)}")
    expected_patch_types = {
        "inout": "patch",
        "main": "wall",
        "flap": "wall",
        "sym": "symmetry",
    }
    for patch_name, expected_type in expected_patch_types.items():
        patch = openfoam_patches.get(patch_name)
        if patch is None:
            errors.append(f"OpenFOAM boundary is missing patch {patch_name}")
        elif patch.get("type") != expected_type:
            errors.append(
                f"OpenFOAM patch {patch_name} has type {patch.get('type')!r}; "
                f"expected {expected_type!r}"
            )
        if patch is not None and not patch.get("nFaces"):
            errors.append(f"OpenFOAM patch {patch_name} has no faces")
    default_patch = openfoam_patches.get("defaultFaces")
    if default_patch is not None and int(default_patch.get("nFaces") or 0) > 0:
        errors.append(
            f"mesh contains {default_patch['nFaces']} unclassified defaultFaces"
        )
    if counts.get("volume_cells", 0) == 0:
        errors.append("mesh contains no volume cells")
    fluid_zone_cells = quality["fluid_cell_zone_cells"]
    if fluid_zone_cells is None:
        errors.append("checkMesh did not report the required fluid cellZone")
    elif fluid_zone_cells != counts.get("volume_cells", 0):
        errors.append(
            f"fluid cellZone contains {fluid_zone_cells} cells but the mesh contains "
            f"{counts.get('volume_cells', 0)}"
        )
    if args.strict_all_hex and counts.get("non_hexahedral_volume_cells", 0):
        errors.append(
            f"mesh contains {counts['non_hexahedral_volume_cells']} non-hexahedral volume cells"
        )
    if multiblock_topology is not None:
        expected_cells = int(multiblock_topology.get("expected_2d_quadrilaterals", 0))
        actual_cells = int(counts.get("volume_cells", 0))
        if actual_cells != expected_cells:
            errors.append(
                f"extruded cell count {actual_cells} does not match the explicit "
                f"block prediction {expected_cells}"
            )
    if body_fitted_topology is not None:
        expected_cells = int(body_fitted_topology.get("total_2d_cells", 0))
        actual_cells = int(counts.get("volume_cells", 0))
        if expected_cells != actual_cells:
            errors.append(
                f"extruded cell count {actual_cells} does not match body-fitted "
                f"topology prediction {expected_cells}"
            )
        structured_cells = sum(
            int(value)
            for value in (body_fitted_topology.get("structured_quad_cells") or {}).values()
        )
        outer_core_cells = body_fitted_topology.get("outer_core_cells") or {}
        expected_hexahedra = structured_cells + int(
            outer_core_cells.get("quadrilaterals", 0)
        )
        expected_prisms = int(outer_core_cells.get("triangles", 0))
        if expected_hexahedra != int(counts.get("hexahedron", 0)):
            errors.append(
                "hexahedron count does not match O-grid plus quadrilateral-core cells"
            )
        if expected_prisms != int(counts.get("prism", 0)):
            errors.append("prism count does not match triangular outer-core cells")
    aspect_ratio = quality["max_aspect_ratio"]
    if aspect_ratio is None:
        errors.append("checkMesh did not report maximum aspect ratio")
    elif aspect_ratio > float(limits["max_aspect_ratio"]):
        errors.append(f"maximum aspect ratio {aspect_ratio:g} exceeds configured limit")
    non_ortho = quality["max_non_orthogonality_deg"]
    if non_ortho is not None and non_ortho > float(limits["max_non_orthogonality_deg"]):
        errors.append(f"maximum non-orthogonality {non_ortho:g} exceeds configured limit")
    skewness = quality["max_skewness"]
    if skewness is not None and skewness > float(limits["max_skewness"]):
        errors.append(f"maximum skewness {skewness:g} exceeds configured limit")
    minimum_volume = quality["minimum_volume_m3"]
    if minimum_volume is not None and minimum_volume < float(limits["minimum_volume_m3"]):
        errors.append(f"minimum volume {minimum_volume:g} is below configured limit")

    result = {
        "valid": not errors,
        "errors": errors,
        "physical_names": physical_names,
        "gmsh_elements": counts,
        "openfoam_patches": openfoam_patches,
        "multiblock_topology": multiblock_topology,
        "body_fitted_topology": body_fitted_topology,
        "openfoam_quality": quality,
        "quality_limits": limits,
    }
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))
    if errors:
        raise SystemExit(2)


if __name__ == "__main__":
    main()
