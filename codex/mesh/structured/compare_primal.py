#!/usr/bin/env python3
"""Compare a structured-mesh primary result with the active validated design."""

from __future__ import annotations

import argparse
import json
from pathlib import Path


def load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def active_reference(root: Path) -> tuple[float | None, str | None]:
    pointer = root / "logs" / "staged_run_dir"
    if not pointer.is_file():
        return None, None
    run = Path(pointer.read_text(encoding="utf-8").strip())
    if not run.is_absolute():
        run = root / run
    candidates = sorted(run.glob("[0-9][0-9]_joint/remesh_validation/validation.json"))
    for path in reversed(candidates):
        try:
            value = load_json(path).get("validated_cl")
        except (OSError, json.JSONDecodeError):
            continue
        if value is not None:
            return float(value), str(path.relative_to(root))
    return None, None


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--primary", type=Path, required=True)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--mesh-summary", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--agreement-tolerance", type=float, default=0.10)
    parser.add_argument("--branch-floor", type=float, default=3.0)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    primary = load_json(args.primary)
    mesh = load_json(args.mesh_summary)
    reference_cl, reference_source = active_reference(args.root)
    structured_cl = float(primary["CL"])
    delta = structured_cl - reference_cl if reference_cl is not None else None
    result = {
        "structured_cl": structured_cl,
        "structured_cd": float(primary["CD"]),
        "aoa_deg": float(primary["aoa_deg"]),
        "reference_cl": reference_cl,
        "reference_source": reference_source,
        "delta_cl": delta,
        "absolute_delta_cl": abs(delta) if delta is not None else None,
        "agreement_tolerance": args.agreement_tolerance,
        "same_high_lift_branch": structured_cl >= args.branch_floor,
        "within_initial_mesh_agreement_tolerance": (
            abs(delta) <= args.agreement_tolerance if delta is not None else None
        ),
        "structured_cells": mesh.get("gmsh_elements", {}).get("volume_cells"),
        "structured_mesh_valid": bool(mesh.get("valid", False)),
    }
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))
    if not result["same_high_lift_branch"]:
        raise SystemExit("Structured solve fell off the high-lift branch")


if __name__ == "__main__":
    main()
