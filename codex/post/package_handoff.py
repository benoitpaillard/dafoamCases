#!/usr/bin/env python3
"""Curate portable CFD evidence/checkpoints; do not export live caches or secrets."""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import platform
import shlex
import shutil
import subprocess
import sys
import tarfile
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "migration"))
sys.path.insert(0, str(ROOT / "post"))
IMAGE = "dafoam/opt-packages:v5.1.0-geograd-stallguard-gmsh"
RUN_ID = "current_joint_run_20260901T091641Z"
LATEST_REPORT = ROOT / "stages" / RUN_ID / "01_joint/remesh_validation/validation.json"
BODY_REPORT = ROOT / "checkpoints/best_validated_cl_3p297745_20260830/validation.json"


def copy(source, destination):
    if not source.exists():
        return
    destination.parent.mkdir(parents=True, exist_ok=True)
    if source.is_dir():
        shutil.copytree(source, destination)
    else:
        shutil.copy2(source, destination)


def write_json(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def capture(arguments):
    return subprocess.run(arguments, check=True, capture_output=True, text=True,
                          timeout=60).stdout.strip()


def selected_checkpoint(report_path, destination, backend, output):
    report = json.loads(report_path.read_text())
    if not report.get("restartable") or not report.get("adjoint_succeeded"):
        raise RuntimeError(f"Not restartable: {report_path}")
    original_candidate = report["selected_candidate_dir"]
    selected = ROOT / original_candidate
    for directory in ("cad", "FFD", "case_state", "mesh_artifacts"):
        copy(selected / directory, destination / "candidate" / directory)
    for filename in (
        "validation.json", "strict.json", "primary.json", "primary_capture.json",
        "profile_regularity.json", "mesh.log", "strict.log", "primary.log", "adjoint.log",
    ):
        copy(selected / filename, destination / "candidate" / filename)
    for required in ("cad/main.dat", "cad/flap.dat", "cad/geometry.json",
                     "FFD/twoElementFFD.xyz", "case_state/polyMesh/boundary",
                     "case_state/0"):
        if not (destination / "candidate" / required).exists():
            raise RuntimeError(f"Incomplete portable checkpoint: {required}")
    report["selected_candidate_dir"] = str((destination / "candidate").relative_to(ROOT))
    report["migration_provenance"] = {
        "original_report": str(report_path.relative_to(ROOT)),
        "original_candidate": original_candidate,
        "mesh_backend_verified_from_source_log": backend,
        "note": "Restartable on its archived mesh; not a cross-mesh accuracy certificate.",
    }
    write_json(destination / "validation.json", report)
    return {"report": str((destination / "validation.json").relative_to(ROOT)),
            "validated_cl": report["validated_cl"], "mesh_backend": backend,
            "restartable": True, "adjoint_scope": report.get("adjoint_scope"),
            "original_report": str(report_path.relative_to(ROOT))}


def collect_stage_evidence(output):
    # All remaining histories, candidate reports/CAD and FFD debug snapshots
    # are small. Volume meshes/flow states are copied only for the two
    # explicitly selected restart checkpoints and the recovery baseline.
    for run in sorted((ROOT / "stages").iterdir()):
        if not run.is_dir():
            continue
        for source in sorted(run.rglob("*")):
            if not source.is_file():
                continue
            relative = source.relative_to(run)
            parts = relative.parts
            forbidden = {"case_state", "scenario_states", "constant", "0", "system"}
            if forbidden.intersection(parts):
                continue
            include = source.suffix in {".json", ".csv", ".hst"}
            include |= source.name == "opt_Uno.txt"
            include |= source.suffix in {".dat", ".xyz"} and any(
                directory in parts for directory in ("cad", "FFD", "ffd_snapshots")
            )
            if include:
                copy(source, output / "evidence/stages" / run.name / relative)


def collect_recovery(output, checkpoint_report):
    source_run = ROOT / "stages" / RUN_ID
    dest_run = output / "recovery" / RUN_ID
    copy(source_run / "00_initial/fairness_reference",
         dest_run / "00_initial/fairness_reference")
    write_json(dest_run / "00_initial/pre_restart/validated_result.json",
               json.loads(checkpoint_report.read_text()))
    cycle = source_run / "02_joint"
    dest = dest_run / "02_joint"
    for item in ("base", "baseline.json", "baseline_primary_state", "OptView.hst",
                 "opt_Uno.txt", "ffd_snapshots", "optimizer_settings.json",
                 "lift_convergence.json", "lift_convergence_stop.json",
                 "optimizer_watchdog.json", "planned_optimizer_exit.json"):
        copy(cycle / item, dest / item)


SNAPPY_CONTROL = "snappy_control_20261005"
# What the restart checkpoint takes from the remote shape_baseline candidate.
# Decomposition logs, scenario_states and cold_start_seed are left out.
SNAPPY_CONTROL_ITEMS = (
    "cad", "FFD", "case_state/polyMesh", "case_state/0",
    "validation.json", "strict.json", "primary.json", "primary_capture.json",
    "profile_regularity.json", "mesh.log", "mesh_provenance.json",
    "strict.log", "primary.log", "adjoint.log",
)
REQUIRED_SNAPPY_CONTROL_FILES = (
    "cad/main.dat", "cad/flap.dat", "cad/geometry.json", "FFD/twoElementFFD.xyz",
    "case_state/polyMesh/boundary", "case_state/polyMesh/points.gz",
    "case_state/polyMesh/faces.gz", "case_state/polyMesh/owner.gz",
    "case_state/polyMesh/neighbour.gz", "validation.json", "strict.json",
    "primary.json", "primary_capture.json", "mesh.log", "mesh_provenance.json",
    "adjoint.log",
)


def sha256_file(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def fetch_tar(command_prefix, remote_directory, names, destination):
    """Stream selected paths of a remote directory into destination.

    `command_prefix` runs one shell string (["ssh", ..., target] or, in tests,
    ["bash", "-c"]). The stream is parsed member by member: only regular files
    and directories with relative, non-escaping names are written.
    """
    remote = (f"cd {shlex.quote(str(remote_directory))} && tar -cf - -- "
              + " ".join(shlex.quote(name) for name in names))
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=True)
    process = subprocess.Popen([*command_prefix, remote], stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE)
    count = 0
    unreadable = None
    try:
        with tarfile.open(fileobj=process.stdout, mode="r|") as archive:
            for member in archive:
                relative = Path(member.name)
                if relative.is_absolute() or ".." in relative.parts:
                    raise RuntimeError(f"Unsafe remote tar member: {member.name}")
                target = destination / relative
                if member.isdir():
                    target.mkdir(parents=True, exist_ok=True)
                elif member.isreg():
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with archive.extractfile(member) as source, target.open("wb") as sink:
                        shutil.copyfileobj(source, sink)
                    count += 1
                else:
                    raise RuntimeError(f"Unsupported remote tar member: {member.name}")
    except tarfile.ReadError as error:  # ssh/tar died before a valid stream: report its stderr
        unreadable = error
    except BaseException:
        process.kill()
        raise
    finally:
        process.stdout.close()
        error = process.stderr.read().decode(errors="replace")
        process.stderr.close()
        process.wait()
    if process.returncode != 0:
        raise RuntimeError(f"Remote tar failed ({process.returncode}): {error.strip()[-400:]}")
    if unreadable:
        raise RuntimeError(f"Unreadable remote tar stream: {unreadable}")
    return count


def snappy_control_remote(registry, host):
    """Remote candidate and stage-report directories from the host registry."""
    seeds = registry["hosts"][host].get("seed_paths", {})
    if SNAPPY_CONTROL not in seeds:
        raise RuntimeError(f"{host} has no seed_paths entry for {SNAPPY_CONTROL}")
    candidate = Path(seeds[SNAPPY_CONTROL]).parent  # .../candidates/shape_baseline
    return candidate, candidate.parent.parent  # remesh_validation holds the stage report


def build_snappy_control(command_prefix, remote_candidate, remote_stage, record, staging):
    """Fetch, verify against the restart record and lay out the checkpoint in staging."""
    from validation_recovery import content_digest

    fetched = staging / "fetched"
    fetch_tar(command_prefix, remote_candidate, SNAPPY_CONTROL_ITEMS, fetched)
    fetch_tar(command_prefix, remote_stage, ["validation.json"], staging / "fetched_stage")
    for required in REQUIRED_SNAPPY_CONTROL_FILES:
        if not (fetched / required).is_file():
            raise RuntimeError(f"Incomplete remote checkpoint: {required}")
    digest = content_digest(fetched / "case_state/polyMesh")
    if digest != record["mesh_digest"]:
        raise RuntimeError(f"Mesh digest {digest} differs from the restart record")
    primary_fields = {}
    for name, entry in record["primary_fields"].items():
        path = fetched / "case_state/0" / Path(entry["path"]).name
        if not path.is_file() or path.stat().st_size != entry["bytes"] \
                or sha256_file(path) != entry["sha256"]:
            raise RuntimeError(f"Field {name} differs from the restart record")
        primary_fields[name] = entry["sha256"]
    stage_report = json.loads((staging / "fetched_stage/validation.json").read_text())
    if not stage_report.get("restartable") or not stage_report.get("adjoint_succeeded"):
        raise RuntimeError("Remote stage report is not restartable with a completed adjoint")
    if stage_report["validated_cl"] != record["validated_cl"]:
        raise RuntimeError("Remote validated CL differs from the restart record")
    checkpoint = staging / "bundle" / "restart" / SNAPPY_CONTROL
    shutil.copytree(fetched, checkpoint / "candidate")
    original_candidate = stage_report["selected_candidate_dir"]
    relative_candidate = Path("restart") / SNAPPY_CONTROL / "candidate"
    stage_report["selected_candidate_dir"] = str(relative_candidate)
    stage_report["migration_provenance"] = {
        "original_report": f"{remote_stage}/validation.json",
        "original_candidate": original_candidate,
        "remote_candidate_directory": str(remote_candidate),
        "mesh_backend_verified_from_source_log": record["mesh_backend"],
        "note": "Restartable on its archived mesh; not a cross-mesh accuracy certificate.",
    }
    write_json(checkpoint / "validation.json", stage_report)
    return {
        "report": str(Path("restart") / SNAPPY_CONTROL / "validation.json"),
        "validated_cl": stage_report["validated_cl"],
        "mesh_backend": record["mesh_backend"], "restartable": True,
        "adjoint_scope": stage_report.get("adjoint_scope"),
        "mesh_digest": digest, "primary_fields": primary_fields,
        "aoa_deg": record.get("aoa_deg"),
        "original_report": f"{remote_stage}/validation.json",
        "source_record": "logs/analysis/snappy_control_20261005/restart_checkpoint.json",
    }


def write_snappy_control_manifest(bundle, checkpoint, host):
    files = []
    for path in sorted(bundle.rglob("*")):
        if path.is_file():
            files.append({"path": str(path.relative_to(bundle)), "bytes": path.stat().st_size,
                          "sha256": sha256_file(path)})
    manifest = {
        "schema_version": 1,
        "paths_relative_to": "bundle",
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "source_revision": capture(["git", "rev-parse", "HEAD"]),
        "source_branch": capture(["git", "branch", "--show-current"]),
        "source_host": host,
        "image": IMAGE,
        "checkpoints": {SNAPPY_CONTROL: checkpoint},
        "scope": "Single restart checkpoint: the October 5 snappy control (CL 3.3946931488). "
                 "Baseline reproduction; no optimization gain or independent accuracy claim.",
        "excluded": ["Docker image layers", "processor decompositions", "scenario_states",
                     "cold_start_seed", "decomposition logs", "coloring caches", "credentials"],
        "files": files,
        "total_bytes": sum(item["bytes"] for item in files),
    }
    write_json(bundle / "manifest.json", manifest)
    return manifest


def package_snappy_control(output, host, command_prefix=None, registry=None):
    from solver_hosts import load_registry, ssh_args

    registry = registry or load_registry()
    remote_candidate, remote_stage = snappy_control_remote(registry, host)
    if command_prefix is None:
        command_prefix = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=30",
                          *ssh_args(registry, host)]
    record = json.loads((ROOT / registry["seeds"][SNAPPY_CONTROL]["record"]).read_text())
    output.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=f".{output.name}.staging.", dir=output.parent))
    try:
        checkpoint = build_snappy_control(command_prefix, remote_candidate, remote_stage,
                                          record, staging)
        manifest = write_snappy_control_manifest(staging / "bundle", checkpoint, host)
        (staging / "bundle").rename(output)
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    return manifest


def collect_environment(image):
    inspect = json.loads(capture(["docker", "image", "inspect", image]))[0]
    result = {
        "image": {key: inspect.get(key) for key in
                  ("Id", "Created", "RepoTags", "RepoDigests", "Architecture", "Os", "Size")},
        "solver": json.loads(capture([
            "docker", "run", "--rm", "--network", "none", "--user", "dafoamuser",
            "--volume", f"{ROOT}:/work:ro", image, "bash", "-lc",
            "source /home/dafoamuser/dafoam/loadDAFoam.sh >/dev/null 2>&1; "
            "python /work/post/inspect_solver_environment.py",
        ])),
        "host": {"python": sys.version, "platform": platform.platform(),
                 "machine": platform.machine(), "dashboard_packages": {}},
    }
    for package in ("numpy", "scipy", "plotly", "matplotlib", "pyvista", "vtk"):
        try:
            result["host"]["dashboard_packages"][package] = importlib.metadata.version(package)
        except importlib.metadata.PackageNotFoundError:
            result["host"]["dashboard_packages"][package] = None
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "handoff")
    parser.add_argument("--image", default=IMAGE)
    parser.add_argument("--snappy-control", action="store_true",
                        help=f"Build a new handoff_<date>/ bundle holding only the {SNAPPY_CONTROL} "
                             "restart checkpoint, fetched over SSH from the solver host "
                             "(no Docker, no local stages needed)")
    parser.add_argument("--host", default=None,
                        help="Solver host holding the snapshot (default: reference_host of migration/hosts.json)")
    args = parser.parse_args()
    if args.snappy_control:
        from solver_hosts import load_registry
        host = args.host or load_registry()["reference_host"]
        today = datetime.now(timezone.utc).strftime("%Y%m%d")
        output = (args.output if args.output != ROOT / "handoff" else ROOT / f"handoff_{today}").resolve()
        output.relative_to(ROOT)
        if output.exists():
            parser.error(f"Refusing to overwrite an existing bundle: {output}")
        manifest = package_snappy_control(output, host)
        print(json.dumps({"output": str(output), "files": len(manifest["files"]),
                          "bytes": manifest["total_bytes"],
                          "checkpoints": manifest["checkpoints"]}, indent=2))
        return
    output = args.output.resolve()
    output.relative_to(ROOT)
    if output.exists():
        parser.error(f"Refusing to overwrite an existing bundle: {output}")
    if "dafoam-two-element-maxlift" in capture([
        "docker", "ps", "--format", "{{.Names}}"
    ]).splitlines():
        parser.error("Stop the optimizer before snapshotting its evidence.")
    output.mkdir(parents=True)
    checkpoints = {
        "latest_snappy": selected_checkpoint(
            LATEST_REPORT, output / "restart/latest_snappy", "snappy", output),
        "body_fitted_20260830": selected_checkpoint(
            BODY_REPORT, output / "restart/body_fitted_20260830",
            "body_fitted_full_quad", output),
    }
    copy(ROOT / "checkpoints/history_summaries", output / "evidence/history_summaries")
    collect_stage_evidence(output)
    collect_recovery(output, output / "restart/latest_snappy/validation.json")
    for source in sorted((ROOT / "logs/incidents").rglob("*")):
        if source.is_file():
            copy(source, output / "evidence/incidents" / source.relative_to(ROOT / "logs/incidents"))
    log = ROOT / "logs/pipeline.log"
    copy(log, output / "evidence/latest_recovery_pipeline.log")
    for filename in ("active_mesh_backend.txt", "active_mesh_summary.json",
                     "optimizer_settings.json", "optimal_mpi_ranks",
                     "optimization_progress.csv", "dashboard_screenshot.png"):
        copy(ROOT / "logs" / filename, output / "evidence/runtime_snapshot" / filename)
    write_json(output / "environment.json", collect_environment(args.image))
    state = json.loads(capture(["docker", "inspect", "dafoam-two-element-maxlift"]))[0]["State"]
    files = []
    for path in sorted(output.rglob("*")):
        if path.is_file():
            files.append({"path": str(path.relative_to(output)),
                          "bytes": path.stat().st_size,
                          "sha256": hashlib.sha256(path.read_bytes()).hexdigest()})
    manifest = {
        "schema_version": 1,
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "source_revision_before_handoff_commit": capture(["git", "rev-parse", "HEAD"]),
        "source_branch": capture(["git", "branch", "--show-current"]),
        "latest_run_id": RUN_ID,
        "checkpoints": checkpoints,
        "latest_container_state": {key: state.get(key) for key in
                                   ("Status", "ExitCode", "OOMKilled", "StartedAt", "FinishedAt", "Error")},
        "latest_failure": "OpenFOAM reports no room on device / exhausted quota; recovery not completed.",
        "known_provenance_issue": "Hybrid recovery reused a snappy-origin baseline; verify mesh-backend cache identity before trusting cross-mesh lift.",
        "excluded": ["Docker image layers", "processor decompositions", "most solver time fields",
                     "coloring caches", "large mesh intermediates", "PID files", "credentials"],
        "files": files,
        "total_bytes": sum(item["bytes"] for item in files),
    }
    write_json(output / "manifest.json", manifest)
    print(json.dumps({"output": str(output), "files": len(files),
                      "bytes": manifest["total_bytes"], "checkpoints": checkpoints}, indent=2))


if __name__ == "__main__":
    main()
