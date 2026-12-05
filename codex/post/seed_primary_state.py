#!/usr/bin/env python3
"""Seed the root case from an explicitly identified primary checkpoint.

The baseline-only audit maps its strict solve from the root ``constant/polyMesh``
and ``0/``. ``restore_handoff.py`` fills those from the immutable bundle's
``latest_snappy`` checkpoint; this helper replaces them with another verified
primary ``case_state`` (for example the October 5 control on jony3) so that a
later control starts from the explicitly selected reference instead of its
older predecessor. It never launches a solve.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
from datetime import datetime, timezone
from pathlib import Path

import flow_model
from validation_recovery import content_digest

ROOT = Path(__file__).resolve().parents[1]
# Compressible set (all archived checkpoints before December 2026); an
# incompressible state needs flow_model.seed_fields("incompressible").
REQUIRED_FIELDS = ("U", "p", "T", "nuTilda", "nut", "alphat")


def verify_seed_state(state_dir, record=None, expected_model=None):
    """Check a primary ``case_state`` against a restart-checkpoint record.

    Returns the verification summary, or raises ``ValueError`` when the state
    is incomplete, belongs to another flow model than ``expected_model`` (when
    given), or does not match the record's mesh digest or field hashes.
    """
    state_dir = Path(state_dir)
    mesh_dir = state_dir / "polyMesh"
    fields_dir = state_dir / "0"
    if not mesh_dir.is_dir() or not fields_dir.is_dir():
        raise ValueError(f"Seed state needs polyMesh and 0 directories: {state_dir}")
    model = flow_model.fields_model(fields_dir)
    if expected_model is not None and model != expected_model:
        raise ValueError(f"Seed state belongs to the {model} flow model, FLOW_MODEL={expected_model}; "
                         "a seed never crosses flow models")
    required = flow_model.seed_fields(model) if model == "incompressible" else REQUIRED_FIELDS
    missing = [name for name in required
               if not (fields_dir / f"{name}.gz").is_file()
               and not (fields_dir / name).is_file()]
    if missing:
        raise ValueError("Seed state is missing primary fields: " + ", ".join(missing))
    summary = {"state_dir": str(state_dir), "mesh_digest": content_digest(mesh_dir),
               "flow_model": model, "fields": {}, "record_verified": False}
    for item in sorted(fields_dir.iterdir()):
        if item.is_file():
            summary["fields"][item.name] = {
                "bytes": item.stat().st_size,
                "sha256": hashlib.sha256(item.read_bytes()).hexdigest()}
    if record is None:
        return summary
    expected_mesh = record.get("mesh_digest")
    if expected_mesh and expected_mesh != summary["mesh_digest"]:
        raise ValueError("Seed mesh digest does not match the checkpoint record")
    for name, entry in record.get("primary_fields", {}).items():
        file_name = Path(entry["path"]).name
        actual = summary["fields"].get(file_name)
        if actual is None:
            raise ValueError(f"Checkpoint record field is absent from the seed state: {file_name}")
        if actual["sha256"] != entry["sha256"] or actual["bytes"] != entry["bytes"]:
            raise ValueError(f"Seed field does not match the checkpoint record: {file_name}")
    summary["record_verified"] = True
    summary["record_validated_cl"] = record.get("validated_cl")
    summary["record_aoa_deg"] = record.get("aoa_deg")
    summary["record_mesh_backend"] = record.get("mesh_backend")
    return summary


def seed_mesh_compatibility(summary, record, refinement_offset=0, allow_mismatch=False):
    """Compare the seed's mesh family with the requested validation mesh.

    The seed's mesh digest identifies a mesh generated at the record's
    refinement offset (absent: 0, the reference recipe). A validation run at
    another ``MESH_REFINEMENT_LEVEL_OFFSET`` remeshes at a different
    resolution, so its mesh can never match that digest and the seed fields
    are only interpolated (mapFields) onto it: a mapped initial condition,
    not a same-mesh restart. That is refused unless ``allow_mismatch`` is
    set deliberately, in which case the mismatch is recorded instead.
    """
    refinement_offset = int(refinement_offset)
    seed_offset = int((record or {}).get("mesh_refinement_level_offset", 0))
    mismatch = refinement_offset != seed_offset
    result = {
        "seed_mesh_digest": summary["mesh_digest"],
        "seed_mesh_refinement_level_offset": seed_offset,
        "requested_mesh_refinement_level_offset": refinement_offset,
        "mesh_family_matches_seed": not mismatch,
        "mismatch_allowed": bool(allow_mismatch),
        "status": "match" if not mismatch else ("mismatch_recorded" if allow_mismatch else "mismatch_refused"),
    }
    if mismatch:
        result["consequence"] = (
            "the fresh validation mesh is generated at a different refinement level, so its digest cannot match "
            "the seed; seed fields are mapped by mapFields cellPointInterpolate onto it (initial condition only). "
            "The mapped high-lift solve is an angle-change solve and must reach the residual criterion; the result "
            "is not a reproduction of the seed checkpoint and its CL belongs to its own mesh family")
        if not allow_mismatch:
            raise ValueError(
                f"Seed mesh was generated at refinement offset {seed_offset} but MESH_REFINEMENT_LEVEL_OFFSET="
                f"{refinement_offset}; set AUDIT_ALLOW_SEED_MESH_MISMATCH=1 to map the seed deliberately")
    return result


def seed_root_case(state_dir, case_dir=ROOT, record=None, refinement_offset=0, allow_mismatch=False,
                   expected_model=None):
    """Replace root ``constant/polyMesh`` and ``0`` with the verified seed."""
    case_dir = Path(case_dir)
    summary = verify_seed_state(state_dir, record, expected_model)
    summary["mesh_refinement"] = seed_mesh_compatibility(summary, record, refinement_offset, allow_mismatch)
    state_dir = Path(state_dir)
    replaced = {}
    for source, target in ((state_dir / "polyMesh", case_dir / "constant/polyMesh"),
                           (state_dir / "0", case_dir / "0")):
        replaced[str(target.relative_to(case_dir))] = content_digest(target)
        if target.exists():
            shutil.rmtree(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(source, target)
    summary["replaced_root_digests"] = replaced
    summary["seeded_at"] = datetime.now(timezone.utc).isoformat()
    summary["simulation_launched"] = False
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state-dir", type=Path, required=True,
                        help="primary case_state directory holding polyMesh and 0")
    parser.add_argument("--record", type=Path,
                        help="restart_checkpoint.json whose mesh digest and field hashes must match")
    parser.add_argument("--case-dir", type=Path, default=ROOT)
    parser.add_argument("--output", type=Path,
                        help="write the verification/seed summary as JSON")
    parser.add_argument("--mesh-refinement-offset", type=int, choices=(-1, 0, 1), default=0,
                        help="MESH_REFINEMENT_LEVEL_OFFSET of the validation mesh the seed will be mapped onto")
    parser.add_argument("--allow-mesh-mismatch", action="store_true",
                        help="record, instead of refusing, a seed generated at another refinement offset")
    parser.add_argument("--flow-model", choices=sorted(flow_model.MODELS),
                        help="flow model the seed must belong to (default: $FLOW_MODEL when set; otherwise "
                             "unchecked here and enforced by runScript.py before any solve)")
    args = parser.parse_args()
    record = json.loads(args.record.read_text()) if args.record else None
    try:
        expected = args.flow_model or (flow_model.selected() if os.environ.get("FLOW_MODEL") else None)
        summary = seed_root_case(args.state_dir, args.case_dir, record,
                                 args.mesh_refinement_offset, args.allow_mesh_mismatch, expected)
    except ValueError as error:
        raise SystemExit(str(error)) from None
    text = json.dumps(summary, indent=2) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text)
    print(text, end="")


if __name__ == "__main__":
    main()
