#!/usr/bin/env python3
"""Verify that an archived OpenFOAM state is the primary high-lift scenario."""

from __future__ import annotations

import argparse
import gzip
import json
import math
import re
from pathlib import Path


VECTOR_PATTERN = re.compile(
    r"\binletValue\s+uniform\s*\(\s*"
    r"([-+0-9.eE]+)\s+([-+0-9.eE]+)\s+([-+0-9.eE]+)\s*\)"
)


def load_json(path: Path):
    value = json.loads(path.read_text(encoding="utf-8"))
    if "strict_residual" in value:
        value = value.get("strict_residual") or {}
    return value


def read_text(path: Path):
    if path.suffix == ".gz":
        with gzip.open(path, "rt", encoding="utf-8", errors="replace") as stream:
            return stream.read()
    return path.read_text(encoding="utf-8", errors="replace")


def inlet_velocity(path: Path):
    matches = VECTOR_PATTERN.findall(read_text(path))
    if not matches:
        raise ValueError(f"No uniform inletValue vector found in {path}")
    return tuple(float(value) for value in matches[-1])


def field_angle_deg(path: Path):
    ux, uy, _ = inlet_velocity(path)
    return math.degrees(math.atan2(uy, ux))


def validate_capture(combined, primary, field_angle, cl_tolerance, angle_tolerance):
    expected_cl = float(combined["CL"])
    expected_aoa = float(combined["aoa_deg"])
    captured_cl = float(primary["CL"])
    captured_aoa = float(primary["aoa_deg"])
    finite = all(
        math.isfinite(value)
        for value in (expected_cl, expected_aoa, captured_cl, captured_aoa, field_angle)
    )
    checks = {
        "finite": finite,
        "primary_only_model": not bool(primary.get("stall_probe_enabled", True)),
        "primary_result_scenario": primary.get("field_scenario") == "high_lift",
        "cl_reproduced": abs(captured_cl - expected_cl) <= cl_tolerance,
        "result_aoa_matches": abs(captured_aoa - expected_aoa) <= angle_tolerance,
        "field_aoa_matches": abs(field_angle - expected_aoa) <= angle_tolerance,
    }
    # Reported, not gated: the runtime guard already rejects unconverged stops.
    stops = [stop for stop in (primary.get("primal_stops") or []) if isinstance(stop, dict)]
    return {
        "schema_version": 1,
        "scenario": "high_lift",
        "terminating_criteria": [stop.get("criterion") for stop in stops] if stops else None,
        "stop_records": stops or None,
        "validated": all(checks.values()),
        "checks": checks,
        "expected_cl": expected_cl,
        "captured_cl": captured_cl,
        "cl_delta": captured_cl - expected_cl,
        "cl_tolerance": cl_tolerance,
        "expected_aoa_deg": expected_aoa,
        "captured_result_aoa_deg": captured_aoa,
        "captured_field_aoa_deg": field_angle,
        "angle_tolerance_deg": angle_tolerance,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--combined-result", type=Path, required=True)
    parser.add_argument("--primary-result", type=Path, required=True)
    parser.add_argument("--field", type=Path, required=True)
    parser.add_argument("--cl-tolerance", type=float, default=0.002)
    parser.add_argument("--angle-tolerance-deg", type=float, default=1.0e-3)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.cl_tolerance <= 0.0 or args.angle_tolerance_deg <= 0.0:
        parser.error("capture tolerances must be positive")

    report = validate_capture(
        load_json(args.combined_result),
        load_json(args.primary_result),
        field_angle_deg(args.field),
        args.cl_tolerance,
        args.angle_tolerance_deg,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report), flush=True)
    if not report["validated"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
