#!/usr/bin/env python3
"""Create the immutable analytic-profile reference used by all remesh cycles."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from cad.generate_geometry import (
    BASELINE_FLAP_ANGLE_DEG,
    BASELINE_FLAP_ORIGIN,
    naca4,
    regularize_trailing_edge,
    transform,
    write_dat,
)


def sha256(path: Path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    output = args.output_dir
    output.mkdir(parents=True, exist_ok=True)

    main_profile = transform(
        naca4("2412", closed_te=False),
        chord=0.80,
        origin=(0.0, 0.0),
        angle_deg=0.0,
    )
    flap_profile = transform(
        naca4("2412", closed_te=False),
        chord=0.32,
        origin=BASELINE_FLAP_ORIGIN,
        angle_deg=BASELINE_FLAP_ANGLE_DEG,
    )
    main_profile, _, _ = regularize_trailing_edge(
        main_profile, 0.80, (0.0, 0.0), 0.0
    )
    flap_profile, _, _ = regularize_trailing_edge(
        flap_profile,
        0.32,
        BASELINE_FLAP_ORIGIN,
        BASELINE_FLAP_ANGLE_DEG,
    )
    write_dat(output / "main.dat", main_profile, "NACA2412_main_c0.80")
    write_dat(output / "flap.dat", flap_profile, "two_element_flap")
    manifest = {
        "schema_version": 1,
        "kind": "analytic_cumulative_fairness_reference",
        "main_profile": "NACA2412",
        "main_chord_m": 0.80,
        "flap_profile": "NACA2412",
        "flap_chord_m": 0.32,
        "flap_origin_m": list(BASELINE_FLAP_ORIGIN),
        "flap_angle_deg": BASELINE_FLAP_ANGLE_DEG,
        "main_sha256": sha256(output / "main.dat"),
        "flap_sha256": sha256(output / "flap.dat"),
    }
    (output / "reference.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(manifest), flush=True)


if __name__ == "__main__":
    main()
