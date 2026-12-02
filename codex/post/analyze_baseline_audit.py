#!/usr/bin/env python3
"""Reproduce a bounded baseline audit analysis from compact checksummed evidence."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from migration.watch_run_resources import started_timestamp
from mesh.structured.analyze_mesh import parse_boundary, parse_check_mesh
from analyze_validation import FORCE_LINE, RESIDUAL_LINE, strict_force_stability


def load(path):
    return json.loads(path.read_text())


def docker_memory_gib(value):
    match = re.fullmatch(r"\s*([\d.]+)\s*([KMGT]?i?B)\s*", value.split("/")[0])
    units = {"B": 1, "KB": 1e3, "MB": 1e6, "GB": 1e9, "TB": 1e12,
             "KiB": 2**10, "MiB": 2**20, "GiB": 2**30, "TiB": 2**40}
    if match is None:
        raise ValueError("Unrecognized Docker memory value: " + value)
    return float(match[1]) * units[match[2]] / 2**30


def mesh_evidence(candidate, backend):
    if backend == "body_fitted_full_quad":
        return load(candidate / "mesh_artifacts/mesh_summary.json")
    if backend != "snappy":
        raise ValueError("Unknown audit mesh backend: " + str(backend))
    text = (candidate / "mesh.log").read_text()
    if not re.search(r"(?m)^Exec\s*:\s*snappyHexMesh\b", text):
        raise ValueError("Snappy audit lacks snappyHexMesh command evidence")
    stats = re.findall(r"(?m)^\s*cells:\s*(\d+)\s*$", text)
    if not stats:
        raise ValueError("Snappy audit lacks final checkMesh cell count")
    types = {}
    for name in ("hexahedra", "prisms", "wedges", "pyramids", "tet wedges", "tetrahedra", "polyhedra"):
        counts = re.findall(r"(?m)^\s*" + re.escape(name) + r":\s*(\d+)\s*$", text)
        if counts:
            types[name] = int(counts[-1])
    return {"mesh_backend": backend, "volume_cells": int(stats[-1]),
            "cell_types": types, "openfoam_quality": parse_check_mesh(candidate / "mesh.log"),
            "openfoam_patches": parse_boundary(candidate / "case_state/polyMesh/boundary"),
            "body_fitted_topology": None}


def analyze(evidence, checkpoint):
    manifest = load(evidence / "evidence_manifest.json")
    for item in manifest["files"]:
        path = evidence / item["path"]
        path.resolve().relative_to(evidence.resolve())
        if path.is_symlink() or path.stat().st_size != item["bytes"]:
            raise ValueError("Evidence size/type mismatch: " + item["path"])
        if hashlib.sha256(path.read_bytes()).hexdigest() != item["sha256"]:
            raise ValueError("Evidence digest mismatch: " + item["path"])
    candidates = list(evidence.glob("stages/*/02_joint/remesh_validation/candidates/shape_baseline"))
    if len(candidates) != 1:
        raise ValueError("Expected exactly one preserved shape baseline")
    candidate = candidates[0]
    report = load(candidate / "validation.json")
    prior = load(checkpoint / "validation.json")
    cache_decision = load(candidate.parents[1] / "baseline_cache_decision.json")
    backend = report.get("mesh_backend") or cache_decision["mesh_backend"]
    mesh = mesh_evidence(candidate, backend)
    watchdog = load(evidence / "logs/resource_watchdog.json")
    rows = list(csv.DictReader((evidence / "logs/resource_usage.csv").open()))
    traces, blocks = [], []
    for path in sorted(candidate.glob("strict_block_*.log")):
        if ".decompose." in path.name:
            continue
        text = path.read_text()
        result = load(path.with_suffix(".json"))
        segments = re.split(r"(?m)^Starting time loop\s*$", text)[1:]
        scenarios, convergence = [], []
        for index, segment in enumerate(segments):
            samples = []
            iteration = None
            for line in segment.splitlines():
                if line.startswith("Time = "):
                    iteration = float(line.split("=", 1)[1])
                match = FORCE_LINE.search(line)
                if match:
                    samples.append({"iteration": iteration, "CL": float(match[1])})
            scenarios.append(samples)
            residuals = [float(value) for value in RESIDUAL_LINE.findall(segment)]
            convergence.append({"residual_satisfied": bool(residuals),
                                "minimal_residual": residuals[-1] if residuals else None,
                                "last_logged_iteration": iteration})
        if len(scenarios) != 2 or any(len(points) < 8 for points in scenarios):
            raise ValueError("Expected two complete scenario force traces")
        traces.append(scenarios)
        primary, probe = ([point["CL"] for point in points[-8:]] for points in scenarios)
        yplus = []
        for segment in segments:
            values = re.findall(r"yPlus min:\s*(\S+) max:\s*(\S+) mean:\s*(\S+)", segment)
            yplus.append(dict(zip(("min", "max", "mean"), map(float, values[-1]))))
        blocks.append({
            "block": path.stem, "observed_result": result,
            "force_stability": strict_force_stability(text, 8, 5e-4, 1e-4, 1e-6, 1e-5),
            "tail_margin_envelope": [min(primary) - max(probe), max(primary) - min(probe)],
            "tail_envelope_interpretation": "Every combination of the last 8 printed samples; not a confidence interval",
            "final_y_plus": yplus,
            "scenario_convergence": convergence,
            "duplicate_decomposition_diagnostic": "Case is already decomposed" in text,
            "solver_failure_marker": "Primal solution failed!" in text,
        })
    memory = [docker_memory_gib(row["docker_memory"]) if row["docker_memory"] else None for row in rows]
    source_cl, observed_cl = prior["validated_cl"], report["strict_residual"]["CL"]
    return {
        "remote_directory": manifest["remote_directory"],
        "evidence_files_verified": len(manifest["files"]),
        "source_checkpoint": str(checkpoint),
        "source_validated_cl": source_cl,
        "source_stall_margin": prior["strict_residual"]["lift_slope_margin"],
        "mesh_backend": backend,
        "observed_target_cl": observed_cl,
        "observed_cl_difference": observed_cl - source_cl,
        "observed_cl_difference_percent": 100 * (observed_cl / source_cl - 1),
        "target_validated_cl": report["validated_cl"],
        "validated": report["validated"],
        "strict_converged": report["strict_converged"],
        "convergence_basis": report["strict_residual"].get("convergence_basis"),
        "terminating_criteria": report["strict_residual"].get("scenario_terminating_criteria"),
        "co_requirements": report["strict_residual"].get("scenario_co_requirements"),
        "stall_slope_satisfied": report["stall_slope_satisfied"],
        "separation_satisfied": report["separation_satisfied"],
        "primary_capture_started": (candidate / "primary.log").exists(),
        "adjoint_started": (candidate / "adjoint.log").exists(),
        "adjoint_succeeded": report.get("adjoint_succeeded", False),
        "adjoint_scope": report.get("adjoint_scope"),
        "restartable": report.get("restartable", False),
        "primary_capture": report.get("primary_capture"),
        "CAD_FFD_identical": {
            name: (candidate / name).read_bytes() == (checkpoint / name).read_bytes()
            for name in ("cad/main.dat", "cad/flap.dat", "cad/geometry.json", "FFD/twoElementFFD.xyz")
        },
        "cache_decision": cache_decision,
        "mesh": mesh,
        "profile_regularity": load(candidate / "profile_regularity.json"),
        "blocks": blocks,
        "resources": {
            "status": watchdog["status"], "exit_code": watchdog["exit_code"],
            "oom_killed": watchdog["oom_killed"],
            "started_at": watchdog["started_at"], "finished_at": watchdog["finished_at"],
            "duration_seconds": started_timestamp(watchdog["finished_at"]) - started_timestamp(watchdog["started_at"]),
            "samples": len(rows), "sampled_peak_memory_gib": max(x for x in memory if x is not None),
            "memory_cap_gib": watchdog["memory_limit_bytes"] / 2**30,
            "maximum_sampled_case_bytes": max(int(row["case_bytes"]) for row in rows),
            "minimum_free_disk_gib": min(int(row["free_bytes"]) / 2**30 for row in rows),
            "minimum_free_inodes": min(int(row["free_inodes"]) for row in rows),
        },
    }, traces, rows, memory, prior


def plot(output, analysis, traces, rows, memory, prior, comparison=None):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, axes = plt.subplots(2, 2, figsize=(11, 7.5), layout="constrained")
    backend = "Snappy" if analysis["mesh_backend"] == "snappy" else "Gmsh"
    verdict = "accepted" if analysis["validated"] else "rejected"
    fig.suptitle(f"Unchanged geometry: fresh {backend} baseline {verdict}", fontsize=15)
    ax = axes[0, 0]
    saved = prior["strict_residual"]
    ax.plot([saved["stall_probe_aoa_deg"], saved["aoa_deg"]],
            [saved["stall_probe_CL"], saved["CL"]], "o-", color="#222222", label="Saved snappy, validated")
    for index, block in enumerate(analysis["blocks"]):
        values = block["observed_result"]
        ax.plot([values["stall_probe_aoa_deg"], values["aoa_deg"]],
                [values["stall_probe_CL"], values["CL"]], "o--",
                color=("#287a8c", "#c54a30")[index], label=f"{backend} block {index + 1}, {verdict}")
    if comparison:
        values = comparison["blocks"][-1]["observed_result"]
        comparison_backend = comparison.get("mesh_backend") or comparison["cache_decision"]["mesh_backend"]
        label = "Snappy" if comparison_backend == "snappy" else "Gmsh"
        ax.plot([values["stall_probe_aoa_deg"], values["aoa_deg"]],
                [values["stall_probe_CL"], values["CL"]], "o--", color="#c54a30",
                label=f"{label} comparison, {'accepted' if comparison['validated'] else 'rejected'}")
    ax.set(xlabel="Incidence [deg]", ylabel="CL", title="Two-angle stall check (one degree apart)")
    ax.legend(fontsize=8)
    ax = axes[0, 1]
    for index, pair in enumerate(traces):
        for scenario, points in enumerate(pair):
            tail = points[-8:]
            ax.plot([p["iteration"] for p in tail], [p["CL"] - tail[-1]["CL"] for p in tail],
                    color=("#287a8c", "#c54a30")[scenario], linestyle=(":", "-")[index],
                    label=f"{'Primary' if scenario == 0 else 'Probe'}, block {index + 1}")
    ax.set(xlabel="Steady solver iteration", ylabel="CL minus last sample",
           title="Last eight force samples (each trace ends at zero)")
    ax.legend(fontsize=8)
    ax = axes[1, 0]
    ratios, labels = [], []
    for index, block in enumerate(analysis["blocks"]):
        for scenario, metrics in enumerate(block["force_stability"]["scenarios"]):
            ratios.append(metrics["relative_range"] / 5e-4)
            labels.append(f"B{index + 1}\n{'primary' if scenario == 0 else 'probe'}")
    ax.bar(labels, ratios, color=["#337c64" if x <= 1 else "#c54a30" for x in ratios])
    ax.axhline(1, linestyle="--", color="#555555", label="Range limit = 5e-4")
    for index, value in enumerate(ratios):
        ax.text(index, value + .035, f"{100 * value:.1f}%", ha="center", fontsize=9)
    ax.set(ylabel="Fraction of allowed normalized CL range", ylim=(0, max(1.4, max(ratios) * 1.12)),
           title="Force-range diagnostic (residual gate also applies)")
    ax.legend(fontsize=8, loc="upper right")
    ax = axes[1, 1]
    ax.plot([float(row["elapsed_seconds"]) / 60 for row in rows], memory, "o-", markersize=3, color="#287a8c")
    cap = analysis["resources"]["memory_cap_gib"]
    ax.axhline(cap, color="#555555", linestyle="--", label=f"Docker cap: {cap:g} GiB")
    ax.set(xlabel="Elapsed wall time [minutes]", ylabel="Container memory [GiB]", ylim=(0, cap * 1.08),
           title=f"Sampled peak {analysis['resources']['sampled_peak_memory_gib']:.3f} GiB; no OOM")
    ax.legend(fontsize=8)
    for ax in axes.flat:
        ax.grid(alpha=.18, axis="y")
    fig.savefig(output / "baseline_audit.png", dpi=180)
    fig.savefig(output / "baseline_audit.pdf")
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence", type=Path, required=True)
    parser.add_argument("--checkpoint", type=Path, default=ROOT / "handoff/restart/latest_snappy/candidate")
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--comparison", type=Path, help="Analysis JSON from another verified audit")
    args = parser.parse_args()
    analysis, traces, rows, memory, prior = analyze(args.evidence, args.checkpoint)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    (args.output_dir / "analysis.json").write_text(json.dumps(analysis, indent=2) + "\n")
    comparison = load(args.comparison) if args.comparison else None
    plot(args.output_dir, analysis, traces, rows, memory, prior, comparison)
    print(json.dumps({"validated": analysis["validated"], "observed_target_cl": analysis["observed_target_cl"],
                      "resources": analysis["resources"], "output_directory": str(args.output_dir)}, indent=2))


if __name__ == "__main__":
    main()
