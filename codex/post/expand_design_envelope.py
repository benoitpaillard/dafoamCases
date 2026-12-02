#!/usr/bin/env python3
"""Expand global AOA/flap bounds when the validated CAD reaches them."""

from __future__ import annotations

import argparse
import json
from pathlib import Path


def expanded(value, current_limit, hard_limit, step, tolerance):
    active = value >= current_limit - tolerance
    new_limit = min(hard_limit, current_limit + step) if active else current_limit
    return active, new_limit, new_limit > current_limit


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--metadata", type=Path, required=True)
    parser.add_argument("--aoa-max", type=float, required=True)
    parser.add_argument("--aoa-hard-max", type=float, required=True)
    parser.add_argument("--aoa-step", type=float, default=2.0)
    parser.add_argument("--flap-max", type=float, required=True)
    parser.add_argument("--flap-hard-max", type=float, required=True)
    parser.add_argument("--flap-step", type=float, default=10.0)
    parser.add_argument("--tolerance", type=float, default=0.25)
    args = parser.parse_args()

    metadata = json.loads(args.metadata.read_text(encoding="utf-8"))
    aoa = float(metadata["operating_aoa_deg"])
    flap_deflection = -float(metadata["flap"]["angle_deg"])
    aoa_active, aoa_max, aoa_expanded = expanded(
        aoa, args.aoa_max, args.aoa_hard_max, args.aoa_step, args.tolerance
    )
    flap_active, flap_max, flap_expanded = expanded(
        flap_deflection,
        args.flap_max,
        args.flap_hard_max,
        args.flap_step,
        args.tolerance,
    )
    print(
        json.dumps(
            {
                "aoa_deg": aoa,
                "aoa_upper_active": aoa_active,
                "aoa_max": aoa_max,
                "aoa_expanded": aoa_expanded,
                "flap_deflection_deg": flap_deflection,
                "flap_upper_active": flap_active,
                "flap_max": flap_max,
                "flap_expanded": flap_expanded,
                "envelope_expanded": aoa_expanded or flap_expanded,
            }
        )
    )


if __name__ == "__main__":
    main()
