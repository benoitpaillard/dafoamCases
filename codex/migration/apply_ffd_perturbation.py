#!/usr/bin/env python3
"""Pre-launch hook: apply a packaged CAD/FFD perturbation to a seeded snapshot.

    PRE_LAUNCH_HOOK="migration/apply_ffd_perturbation.py perturbations/<label>"

Run by migration/launch_baseline_audit.sh after the handoff restore and the
primary-seed overlay, before ./launch.sh. Standard library only (host side).

The package is written by post/make_ffd_perturbation.py. Its files must match
the recorded perturbed digests, and both targets must still hold exactly the
recorded base (checkpoint) CAD/FFD before anything is copied:

* the case root ``cad/`` and ``FFD/``;
* the recovery cycle's ``base/`` (latest ``NN_joint`` under logs/staged_run_dir,
  as in resume_interrupted_validation.sh), which robust validation copies over
  the root before meshing, so the validated "baseline" becomes the perturbed
  shape. Seeded mesh/fields are not touched: validation maps them onto the
  fresh snappy mesh of the perturbed CAD.

Writes logs/pre_launch_hook.json (the launcher requires it) and fails closed.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

FILES = ("cad/main.dat", "cad/flap.dat", "cad/geometry.json", "FFD/twoElementFFD.xyz")


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def digests(root: Path) -> dict:
    return {name: sha256(root / name) if (root / name).is_file() else None for name in FILES}


def recovery_base(case: Path) -> Path:
    run_dir = os.environ.get("RECOVERY_RUN_DIR") or (case / "logs/staged_run_dir").read_text().strip()
    run_dir = Path(run_dir) if Path(run_dir).is_absolute() else case / run_dir
    cycle = os.environ.get("RECOVERY_CYCLE_DIR")
    if cycle:
        cycle_dir = Path(cycle) if Path(cycle).is_absolute() else case / cycle
    else:
        cycles = sorted(p for p in run_dir.glob("[0-9][0-9]_joint") if p.is_dir())
        if not cycles:
            raise SystemExit(f"No NN_joint cycle under {run_dir}")
        cycle_dir = cycles[-1]
    return cycle_dir / "base"


def apply(case: Path, package: Path, output: Path) -> dict:
    record = json.loads((package / "perturbation.json").read_text(encoding="utf-8"))
    expected_base = record["base"]["digests"]
    expected_new = record["perturbed_digests"]
    if digests(package) != expected_new:
        raise SystemExit(f"Package files do not match perturbation.json digests: {package}")
    targets = {"case_root": case, "recovery_base": recovery_base(case)}
    before = {name: digests(path) for name, path in targets.items()}
    for name, found in before.items():
        if found != expected_base:
            bad = [f for f in FILES if found[f] != expected_base[f]]
            raise SystemExit(f"{name} ({targets[name]}) is not the recorded checkpoint base: {bad}")
    for path in targets.values():
        for name in FILES:
            shutil.copyfile(package / name, path / name)
    after = {name: digests(path) for name, path in targets.items()}
    if any(found != expected_new for found in after.values()):
        raise SystemExit("Copied CAD/FFD do not match the perturbed digests")
    result = {
        "hook": "migration/apply_ffd_perturbation.py",
        "applied_utc": datetime.now(timezone.utc).isoformat(),
        "package": os.path.relpath(package, case),
        "targets": {name: str(path.relative_to(case)) for name, path in targets.items()},
        "digests_before": before, "digests_after": after,
        "perturbation": record,
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("package", type=Path)
    parser.add_argument("--case-dir", type=Path, default=Path.cwd())
    parser.add_argument("--output", type=Path, default=Path("logs/pre_launch_hook.json"))
    args = parser.parse_args(argv)
    case = args.case_dir.resolve()
    package = (case / args.package).resolve() if not args.package.is_absolute() else args.package
    output = args.output if args.output.is_absolute() else case / args.output
    result = apply(case, package, output)
    p = result["perturbation"]
    print(f"Applied {p['design_variable']}[{p['index']}] = {p['delta_m']:+g} m from {result['package']} "
          f"to {', '.join(result['targets'].values())}.")


if __name__ == "__main__":
    sys.exit(main())
