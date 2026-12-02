#!/usr/bin/env python3
"""Verify a portable bundle, inspect it, or explicitly restore a restart state."""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LEGACY_DEFAULT = "latest_snappy"


def verify_bundle(bundle):
    bundle = bundle.resolve()
    manifest = json.loads((bundle / "manifest.json").read_text(encoding="utf-8"))
    if manifest.get("schema_version") != 1:
        raise ValueError("Unsupported handoff schema")
    for item in manifest["files"]:
        relative = Path(item["path"])
        if relative.is_absolute() or ".." in relative.parts:
            raise ValueError(f"Unsafe bundle entry: {relative}")
        path = bundle / relative
        path.resolve().relative_to(bundle)
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"Missing or non-regular bundle file: {relative}")
        if path.stat().st_size != item["bytes"]:
            raise ValueError(f"Size mismatch: {relative}")
        if hashlib.sha256(path.read_bytes()).hexdigest() != item["sha256"]:
            raise ValueError(f"Checksum mismatch: {relative}")
    return manifest


def write_json(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def sha256_file(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def mesh_digest(path):
    """Same definition as validation_recovery.content_digest for a directory."""
    value = hashlib.sha256()
    for item in sorted(candidate for candidate in Path(path).rglob("*") if candidate.is_file()):
        value.update(str(item.relative_to(path)).encode())
        value.update(item.read_bytes())
    return value.hexdigest()


def verify_restored(target, entry):
    """Compare restored mesh/fields with digests recorded in the bundle manifest, if any."""
    result = {}
    if entry.get("mesh_digest"):
        actual = mesh_digest(target / "constant/polyMesh")
        if actual != entry["mesh_digest"]:
            raise RuntimeError(f"Restored mesh digest {actual} differs from the manifest")
        result["mesh_digest"] = actual
    for name, expected in (entry.get("primary_fields") or {}).items():
        path = target / "0" / f"{name}.gz"
        if not path.is_file():
            path = path.with_suffix("")
        if not path.is_file() or sha256_file(path) != expected:
            raise RuntimeError(f"Restored field {name} differs from the manifest")
        result.setdefault("primary_fields", {})[name] = expected
    return result


def restore(bundle, manifest, checkpoint_name, recovery, replace, target_root=None):
    target_root = Path(target_root).resolve() if target_root else ROOT
    # Legacy manifests store ROOT-relative paths; newer ones state "bundle".
    base = bundle.resolve() if manifest.get("paths_relative_to") == "bundle" else ROOT
    if checkpoint_name not in manifest["checkpoints"]:
        raise ValueError(f"Bundle has no checkpoint {checkpoint_name!r}; available: "
                         + ", ".join(manifest["checkpoints"]))
    if target_root == ROOT:
        try:
            names = subprocess.run(["docker", "ps", "--format", "{{.Names}}"],
                                   check=True, capture_output=True, text=True, timeout=10)
        except (OSError, subprocess.SubprocessError) as error:
            raise RuntimeError("A functional Docker Engine is required before restoring; "
                               "cannot safely check for an active solve.") from error
        if "dafoam-two-element-maxlift" in names.stdout.splitlines():
            raise RuntimeError("Refusing to replace state while the optimizer is running")
    if recovery and (checkpoint_name != "latest_snappy" or "latest_run_id" not in manifest):
        raise ValueError("Recovery inputs belong to the latest_snappy geometry")
    entry = manifest["checkpoints"][checkpoint_name]
    report_path = base / entry["report"]
    report_path.resolve().relative_to(bundle.resolve())
    report = json.loads(report_path.read_text())
    candidate = base / report["selected_candidate_dir"]
    candidate.resolve().relative_to(bundle.resolve())
    pairs = [(candidate / "cad" / name, target_root / "cad" / name)
             for name in ("main.dat", "flap.dat", "geometry.json")]
    pairs.extend([
        (candidate / "FFD/twoElementFFD.xyz", target_root / "FFD/twoElementFFD.xyz"),
        (candidate / "case_state/polyMesh", target_root / "constant/polyMesh"),
        (candidate / "case_state/0", target_root / "0"),
    ])
    artifacts = candidate / "mesh_artifacts"
    optional_destinations = [target_root / "logs/body_fitted_mesh_current",
                             target_root / "logs/active_mesh_summary.json"]
    if artifacts.exists():
        pairs.append((artifacts, optional_destinations[0]))
        summary = artifacts / "mesh_summary.json"
        if summary.exists():
            pairs.append((summary, optional_destinations[1]))
    if recovery:
        run_id = manifest["latest_run_id"]
        if Path(run_id).name != run_id:
            raise ValueError("Unsafe run ID")
        pairs.append((bundle / "recovery" / run_id, target_root / "stages" / run_id))
    generated = [target_root / "logs/validated_result.json", target_root / "logs/active_mesh_backend.txt"]
    if recovery:
        generated.extend([target_root / "logs/staged_run_dir", target_root / "logs/staged_status.txt"])
    destinations = list(dict.fromkeys([target for _, target in pairs] + generated
                                     + optional_destinations))
    conflicts = [path for path in destinations if path.exists()]
    if conflicts and not replace:
        raise RuntimeError("Working state already exists; use --replace-working-state "
                           "to back it up first: "
                           + ", ".join(str(p.relative_to(target_root)) for p in conflicts))
    for source, _ in pairs:
        if not source.exists():
            raise RuntimeError(f"Restore input is missing: {source}")
    backup = target_root / "stages/migration_backups" / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    for target in conflicts:
        destination = backup / target.relative_to(target_root)
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(target), str(destination))
    for source, target in pairs:
        target.parent.mkdir(parents=True, exist_ok=True)
        if source.is_dir():
            shutil.copytree(source, target)
        else:
            shutil.copy2(source, target)
    write_json(target_root / "logs/validated_result.json", report)
    (target_root / "logs/active_mesh_backend.txt").write_text(entry["mesh_backend"] + "\n")
    if recovery:
        (target_root / "logs/staged_run_dir").write_text("stages/" + manifest["latest_run_id"] + "\n")
        (target_root / "logs/staged_status.txt").write_text("restored interrupted cycle; no solve launched\n")
    return {"restored": checkpoint_name, "target_root": str(target_root),
            "recovery_inputs_restored": recovery,
            "verified_against_manifest": verify_restored(target_root, entry),
            "backup": str(backup) if conflicts else None, "simulation_launched": False}


def default_checkpoint(manifest):
    names = list(manifest["checkpoints"])
    if LEGACY_DEFAULT in names:
        return LEGACY_DEFAULT
    if len(names) == 1:
        return names[0]
    raise ValueError("Select one checkpoint with --checkpoint: " + ", ".join(names))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, default=ROOT / "handoff")
    parser.add_argument("--checkpoint", default=None,
                        help="Checkpoint name from the selected bundle's manifest (default: "
                             "latest_snappy, or the only checkpoint; e.g. snappy_control_20261005 "
                             "with --bundle handoff_<date>)")
    parser.add_argument("--restore", action="store_true",
                        help="Explicitly copy checkpoint CAD, FFD, mesh and high_lift fields into the working case")
    parser.add_argument("--recovery", action="store_true",
                        help="Also materialize the interrupted cycle into stages/ (requires --restore)")
    parser.add_argument("--target-root", type=Path, default=None,
                        help="Restore into this directory instead of the working case (round-trip "
                             "checks); skips the active-solve check since the case is not touched")
    parser.add_argument("--replace-working-state", action="store_true",
                        help="Move conflicting working inputs into a timestamped backup instead of refusing")
    args = parser.parse_args()
    if (args.recovery or args.replace_working_state) and not args.restore:
        parser.error("--recovery and --replace-working-state require --restore")
    if args.target_root and not args.restore:
        parser.error("--target-root requires --restore")
    manifest = verify_bundle(args.bundle)
    summary = {"verified_files": len(manifest["files"]), "bytes": manifest["total_bytes"],
               "checkpoints": manifest["checkpoints"],
               "latest_failure": manifest.get("latest_failure")}
    if args.restore:
        try:
            checkpoint = args.checkpoint or default_checkpoint(manifest)
        except ValueError as error:
            parser.error(str(error))
        summary["restore"] = restore(args.bundle, manifest, checkpoint, args.recovery,
                                      args.replace_working_state, args.target_root)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
