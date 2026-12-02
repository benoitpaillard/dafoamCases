#!/usr/bin/env python3
"""Incrementally render one dashboard snapshot for every structured mesh run."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
RUN_ROOT = ROOT / "structured_mesh" / "runs"
OUTPUT_ROOT = ROOT / "logs" / "structured_mesh_snapshots"
RENDERER = ROOT / "mesh" / "structured" / "render_mesh.py"
BODY_FITTED_RENDERER = ROOT / "mesh" / "structured" / "render_body_fitted_mesh.py"


def main() -> None:
    OUTPUT_ROOT.mkdir(parents=True, exist_ok=True)
    entries = []
    for run in sorted(RUN_ROOT.glob("*")) if RUN_ROOT.is_dir() else []:
        if not run.is_dir():
            continue
        metadata_path = run / "case" / "generator_metadata.json"
        metadata = {}
        try:
            metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            pass
        body_fitted = metadata.get("generator") == "two_continuous_body_fitted_ogrids_v1"
        source = run / "case" / (
            "two_element_body_fitted_2d.msh"
            if body_fitted
            else "two_element_structured.msh"
        )
        output = OUTPUT_ROOT / f"{run.name}.png"
        error = None
        if source.is_file():
            current = output.is_file() and output.stat().st_mtime_ns >= source.stat().st_mtime_ns
            if not current:
                title = (
                    "Explicit transfinite multi-block mesh"
                    if metadata.get("generator") == "explicit_transfinite_multiblock_v1"
                    else "Recombined all-quad prototype"
                )
                command = [
                    "python3",
                    str(BODY_FITTED_RENDERER if body_fitted else RENDERER),
                    "--msh",
                    str(source),
                    "--output",
                    str(output),
                ]
                if not body_fitted:
                    command.extend(("--title", title))
                result = subprocess.run(
                    command,
                    check=False,
                    capture_output=True,
                    text=True,
                )
                if result.returncode != 0:
                    error = (result.stderr or result.stdout).strip()
        entries.append(
            {
                "run": str(run.relative_to(ROOT)),
                "snapshot": (
                    str(output.relative_to(ROOT / "logs")) if output.is_file() else None
                ),
                "source_available": source.is_file(),
                "error": error,
            }
        )
    manifest = {"schema_version": 1, "steps": entries}
    target = OUTPUT_ROOT / "manifest.json"
    temporary = target.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    temporary.replace(target)
    print(json.dumps({"steps": len(entries), "snapshots": sum(bool(x["snapshot"]) for x in entries)}))


if __name__ == "__main__":
    main()
