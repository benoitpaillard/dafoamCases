#!/usr/bin/env python3
"""Fast regression tests for fresh-mesh restartability policy."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
ANALYZER = ROOT / "post" / "analyze_validation.py"


def evaluate(*, cold_stable=False, strict=True, separation=0.20, margin=0.05):
    with tempfile.TemporaryDirectory() as directory:
        base = Path(directory)
        cold_log = base / "cold.log"
        cold_result = base / "cold.json"
        strict_log = base / "strict.log"
        strict_result = base / "strict.json"
        output = base / "validation.json"

        marker = (
            "Functions max std 0.001 satisfied the prescribed tolerance 0.002\n"
            if cold_stable
            else ""
        )
        cold_log.write_text(
            "CL: 3.0 final: 3.0 std: 0.01 slope: 2e-5\n" + marker,
            encoding="utf-8",
        )
        state = {
            "CL": 3.0,
            "CD": 0.3,
            "main_separation": separation,
            "flap_separation": separation,
            "main_separation_limit": 0.30,
            "flap_separation_limit": 0.30,
            "lift_slope_margin": margin,
            "lift_slope_margin_limit": 0.0,
        }
        cold_result.write_text(json.dumps(state), encoding="utf-8")
        command = [
            sys.executable,
            str(ANALYZER),
            "--cold-log",
            str(cold_log),
            "--cold-result",
            str(cold_result),
            "--iteration",
            "test",
            "--optimizer-cl",
            "3.0",
            "--output",
            str(output),
        ]
        if strict:
            strict_log.write_text(
                "Minimal residual 9.0e-8 satisfied the prescribed tolerance 1e-7\n",
                encoding="utf-8",
            )
            strict_result.write_text(json.dumps(state), encoding="utf-8")
            command.extend(
                [
                    "--strict-log",
                    str(strict_log),
                    "--strict-result",
                    str(strict_result),
                ]
            )
        subprocess.run(command, check=True, stdout=subprocess.DEVNULL)
        return json.loads(output.read_text(encoding="utf-8"))


def main():
    bounded_unsteady = evaluate(cold_stable=False)
    assert bounded_unsteady["validated"], bounded_unsteady
    assert not bounded_unsteady["cold_force_stable"], bounded_unsteady

    post_stall = evaluate(margin=-0.01)
    assert not post_stall["validated"], post_stall
    assert not post_stall["stall_slope_satisfied"], post_stall

    catastrophic = evaluate(separation=0.31)
    assert not catastrophic["validated"], catastrophic
    assert not catastrophic["separation_satisfied"], catastrophic

    no_strict = evaluate(strict=False)
    assert not no_strict["validated"], no_strict
    assert not no_strict["strict_converged"], no_strict
    print("validation policy regression tests passed")


if __name__ == "__main__":
    main()
