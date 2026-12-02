#!/usr/bin/env python3
"""Bounded study contract and solver-host side of the topology study launcher.

This module is stdlib-only and Python 3.8 compatible: the local launcher
pipes it to ``python3 -`` on the selected host before the source snapshot
exists (lease, preflight) and the detached driver runs the snapshot's copy.

    study.py validate        --root R --study S [--seed-record NAME=PATH]
    study.py lease-scan      --runs-root D
    study.py lease-acquire   --runs-root D --label L --study-sha256 H --remote-directory P --host N
    study.py lease-release   --runs-root D --label L
    study.py verify-source   --root R --expect-tree-sha256 H [--expect-payload-sha256 H]
    study.py start           --root R --study S --label L --runs-root D --memory-cap-gib N [--seed-state P] [--resume]
    study.py run             --root R --study S --label L --runs-root D --memory-cap-gib N [--seed-state P] [--resume]
    study.py status          --root R [--label L]
    study.py unit-stop       --root R --label L
    study.py list-evidence   --root R --study S
    study.py read-tail       --root R --path P --lines N

Every subcommand prints one JSON document. Nothing here deletes a checkpoint,
workdir or attempt. A case runs in an isolated copy of the verified snapshot,
its status is written atomically, and a finished case is reused only when its
input hash and evidence hashes still match.
"""

from __future__ import annotations

import argparse
import fnmatch
import hashlib
import importlib.util
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

SCHEMA_VERSION = 1
MONITOR_RELATIVE_PATH = "logs/study_monitor.json"
LAUNCH_MARKER = "logs/study_launch.json"
RESOURCES_PATH = "logs/study_resources.json"
EVENTS_PATH = "logs/study_events.jsonl"
DRIVER_LOCK = "logs/study_driver.lock"
SNAPSHOT_MANIFEST = "logs/source_snapshot.json"
PAYLOAD_SHA = "logs/source_payload.sha256"
SEED_RECORD_REMOTE = "logs/seed_checkpoint_record.json"
STUDY_DIR = "study"
LEASE_DIRNAME = ".topology_study_lease"
LEASE_STALE_DIRNAME = ".topology_study_lease_history"

EXIT_OK, EXIT_DIAGNOSTIC, EXIT_FAILED, EXIT_REFUSED = 0, 4, 5, 6
EXIT_RESOURCE, EXIT_OOM, EXIT_UNIT_STOPPED = 124, 137, 143

STARTING, MONITORING, FINISHED, RESOURCE_STOPPED = "starting", "monitoring", "finished", "resource_stopped"
TERMINAL_STATES = (FINISHED, RESOURCE_STOPPED)

# Provisional engineering ceilings on the declared case count per role. They
# bound a manifest's own max_cases; they are not scientific limits.
ROLE_CEILINGS = {
    "derivatives": 64, "mesh_sweep": 48, "paired_cfd": 24, "controller_pilot": 12,
    "repeated_cycles": 24, "refinement": 12, "branch": 24, "multistart": 12,
    "template": 4,  # dry-run only; never launched
}
DRY_RUN_ONLY_ROLES = ("template",)
CASE_KINDS = ("stage", "command")
ALLOWED_STAGES = ("mesh", "setup", "geometry", "primal", "totals", "check", "optimize", "validate-best", "staged",
                  "staged-fresh", "joint-remesh-fresh", "joint-remesh-continue", "joint-remesh-recover",
                  "joint-validation-recover", "staged-resume", "tune-resume")
CASE_STATUSES = ("pending", "running", "complete", "rejected", "failed")
STATUS_TRANSITIONS = {"pending": {"running"}, "running": {"running", "complete", "rejected", "failed"},
                      "failed": {"running"}, "complete": set(), "rejected": set()}
EVIDENCE_KINDS = ("json", "csv", "log_tail", "plot", "manifest", "text")
EVIDENCE_EXTENSIONS = (".json", ".jsonl", ".csv", ".log", ".txt", ".md", ".png", ".svg", ".sha256")
COLLECT_MAX_FILE_BYTES = 8 * 2**20
COLLECT_MAX_TOTAL_BYTES = 64 * 2**20
# Variables the launcher or driver sets; a case may not override them.
PINNED_ENV = frozenset({
    "DAFOAM_IMAGE", "DAFOAM_CONTAINER_NAME", "DAFOAM_MEMORY_LIMIT", "DAFOAM_MEMORY_SWAP_LIMIT", "DAFOAM_SHM_SIZE",
    "N_PROCS", "MPI_BIND_TO_CORES", "OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS",
    "PROFILE_FAIRNESS_ROOT_DIR", "AUTO_DASHBOARD", "PRIMAL_ITERATION_CAP", "HOME", "PATH", "PYTHONPATH"})
# Mutable working-case locations are never an acceptable checkpoint source.
WORKING_CASE_ROOTS = ("0", "constant", "system", "postProcessing", "CAD", "FFD", "stages", "processor")
TOP_KEYS = {"schema_version", "name", "version", "role", "description", "declared_case_count", "limits", "policy",
            "image", "seed", "checkpoints", "recipe", "pinned_files", "resources", "retries", "per_solve_cap",
            "stop_conditions", "phases", "cases", "evidence_outputs"}
REQUIRED_TOP_KEYS = TOP_KEYS - {"description"}
CASE_KEYS = {"id", "phase", "kind", "stage", "argv", "env", "prepare", "checkpoint", "depends_on", "wall_seconds",
             "max_attempts", "solver", "iteration_cap", "diagnostic_cap", "diagnostic_exit_codes", "outputs",
             "produces_checkpoint", "description"}
RESOURCE_KEYS = {"ranks", "mpi_bind_to_cores", "omp_threads", "memory_cap_gib", "min_memory_gib",
                 "min_available_ram_gib", "swap", "shm_gib", "min_free_disk_gib", "min_free_inodes",
                 "max_snapshot_gib", "max_study_gib", "job_budget_seconds", "solver_budget_seconds",
                 "overhead_seconds", "poll_seconds"}

ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,47}$")
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
LABEL_RE = re.compile(r"^[A-Za-z0-9_-]{1,80}$")
ENV_NAME_RE = re.compile(r"^[A-Z_][A-Z0-9_]*$")
ENV_VALUE_RE = re.compile(r"^[A-Za-z0-9_./:=,+@%{}-]*$")
WORD_RE = re.compile(r"^[A-Za-z0-9_./=:+,@%{}-]+$")
SHA_RE = re.compile(r"^[0-9a-f]{64}$")
PLACEHOLDERS = frozenset({"seed_state", "seed_record", "checkpoint_dir", "case_id", "attempt"})


class StudyError(Exception):
    """A refusal that must fail closed; ``code`` is the process exit code."""

    def __init__(self, message, code=EXIT_REFUSED, details=None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


class ManifestError(StudyError):
    def __init__(self, problems):
        super().__init__("Invalid study manifest: " + "; ".join(problems[:6]) +
                         (f" (+{len(problems) - 6} more)" if len(problems) > 6 else ""), 2, {"problems": problems})
        self.problems = problems


class RestartMismatch(StudyError):
    pass


class DockerStateUnknown(StudyError):
    """Docker could not establish whether the identified container exists."""


class LeaseHeld(StudyError):
    pass


# ---------------------------------------------------------------- basic I/O

def canonical_json(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def utc_iso(epoch=None):
    moment = datetime.fromtimestamp(epoch, timezone.utc) if epoch is not None else datetime.now(timezone.utc)
    return moment.isoformat()


def read_json(path):
    return json.loads(Path(path).read_text())


def _fsync_directory(directory):
    try:
        descriptor = os.open(str(directory), os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(descriptor)
    except OSError:
        pass
    finally:
        os.close(descriptor)


def atomic_write_text(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp-{uuid.uuid4().hex[:8]}")
    with open(temporary, "w") as stream:
        stream.write(text)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, path)
    _fsync_directory(path.parent)


def atomic_write_json(path, data):
    atomic_write_text(path, json.dumps(data, indent=2, sort_keys=True) + "\n")


def create_exclusive_json(path, data):
    """Create ``path`` with complete content or raise FileExistsError (no partial file is ever visible)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.new-{uuid.uuid4().hex[:8]}")
    with open(temporary, "w") as stream:
        stream.write(json.dumps(data, indent=2, sort_keys=True) + "\n")
        stream.flush()
        os.fsync(stream.fileno())
    try:
        os.link(temporary, path)
    finally:
        os.unlink(temporary)
    _fsync_directory(path.parent)


def append_event(root, event):
    path = Path(root) / EVENTS_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a") as stream:
        stream.write(json.dumps({"at": utc_iso(), **event}, sort_keys=True) + "\n")
        stream.flush()
        os.fsync(stream.fileno())


def tree_sha256(files):
    """Digest of (path, sha256) pairs; identical locally and on the host for one snapshot manifest."""
    lines = sorted(f"{entry['sha256']}  {entry['path']}" for entry in files)
    return sha256_bytes("\n".join(lines).encode())


# ----------------------------------------------------------- manifest contract

def _val(item):
    return item["value"] if isinstance(item, dict) and "value" in item else item


def policy_limits(policy):
    """Numbers the launcher pins from the frozen policy (plain or ``{"value": x}`` entries)."""
    numerics, resources = policy.get("numerics", {}), policy.get("resources", {})
    out = {
        "production_cap": _val(numerics.get("production_iteration_cap")),
        "diagnostic_cap": _val(numerics.get("diagnostic_iteration_cap")),
        "ranks": _val(resources.get("mpi_ranks_requested")),
        "memory_cap_max_gib": _val(resources.get("memory_cap_max_gib")),
        "swap_enabled": _val(resources.get("swap_enabled")),
        "shm_gib": _val(resources.get("shared_memory_gib")),
        "min_free_disk_gib": _val(resources.get("min_free_disk_gib")),
        "min_free_inodes": _val(resources.get("min_free_inodes")),
        "max_snapshot_gib": _val(resources.get("max_snapshot_gib")),
    }
    missing = [k for k, v in out.items() if v is None]
    if missing:
        raise StudyError("Frozen policy lacks required entries: " + ", ".join(missing), 2)
    return out


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _is_num(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def safe_relative(path):
    if not isinstance(path, str) or not path or "\\" in path or "\x00" in path:
        return False
    posix = PurePosixPath(path)
    return not posix.is_absolute() and ".." not in posix.parts and "" not in path.split("/")


def _word_problems(word, where):
    if not isinstance(word, str) or not WORD_RE.match(word):
        return [f"{where}: unsafe word {word!r}"]
    problems = []
    if word.startswith("/") or ".." in PurePosixPath(word).parts:
        problems.append(f"{where}: word must be repo-relative: {word!r}")
    for name in re.findall(r"\{([^}]*)\}", word):
        if name not in PLACEHOLDERS:
            problems.append(f"{where}: unknown placeholder {{{name}}}")
    return problems


def _hash_entry_problems(entry, where, keys=("path", "sha256")):
    if not isinstance(entry, dict) or not all(k in entry for k in keys):
        return [f"{where}: needs {', '.join(keys)}"]
    problems = []
    if "path" in keys and not safe_relative(entry["path"]):
        problems.append(f"{where}: unsafe path {entry['path']!r}")
    if not isinstance(entry.get("sha256"), str) or not SHA_RE.match(entry["sha256"]):
        problems.append(f"{where}: sha256 must be 64 lowercase hex digits")
    return problems


def validate_manifest(manifest, root, registry=None, *, policy=None, source_files=None, seed_records=None,
                      study_path=None):
    """Validate schema, declared count, role, budgets and every pinned hash; raise ManifestError listing all problems.

    ``source_files`` maps snapshot path -> sha256 (the snapshot manifest); when given, pinned files must be
    present there with the pinned hash, otherwise the working tree under ``root`` is checked. ``seed_records``
    maps checkpoint name -> an alternative path of its record (the host copy of the seed record).
    """
    root = Path(root)
    problems = []
    if not isinstance(manifest, dict):
        raise ManifestError(["manifest must be a JSON object"])
    unknown = sorted(set(manifest) - TOP_KEYS)
    missing = sorted(REQUIRED_TOP_KEYS - set(manifest))
    if unknown:
        problems.append("unknown top-level keys: " + ", ".join(unknown))
    if missing:
        problems.append("missing top-level keys: " + ", ".join(missing))
    if missing:
        raise ManifestError(problems)
    if manifest["schema_version"] != SCHEMA_VERSION:
        problems.append(f"schema_version must be {SCHEMA_VERSION}")
    if not isinstance(manifest["name"], str) or not NAME_RE.match(manifest["name"]):
        problems.append("name must match " + NAME_RE.pattern)
    if not isinstance(manifest["version"], str) or not manifest["version"]:
        problems.append("version must be a nonempty string")
    role = manifest["role"]
    if role not in ROLE_CEILINGS:
        problems.append(f"unknown role {role!r}; allowed: {', '.join(sorted(ROLE_CEILINGS))}")

    cases = manifest["cases"]
    if not isinstance(cases, list) or not cases:
        raise ManifestError(problems + ["cases must be a nonempty list"])
    limits = manifest["limits"]
    max_cases = limits.get("max_cases") if isinstance(limits, dict) else None
    if not _is_int(max_cases) or max_cases < 1:
        problems.append("limits.max_cases must be a positive integer")
    declared = manifest["declared_case_count"]
    if not _is_int(declared):
        problems.append("declared_case_count must be an integer")
    elif declared != len(cases):
        problems.append(f"declared_case_count {declared} != {len(cases)} listed cases (no silent expansion)")
    if _is_int(max_cases):
        if len(cases) > max_cases:
            problems.append(f"{len(cases)} cases exceed limits.max_cases {max_cases}")
        if role in ROLE_CEILINGS and max_cases > ROLE_CEILINGS[role]:
            problems.append(f"limits.max_cases {max_cases} exceeds the {role} ceiling {ROLE_CEILINGS[role]}")

    # Frozen policy.
    pol = manifest["policy"]
    problems += _hash_entry_problems(pol, "policy")
    limits_from_policy = None
    if isinstance(pol, dict) and not _hash_entry_problems(pol, "policy"):
        if policy is None:
            policy_file = root / pol["path"]
            if source_files is not None:
                if source_files.get(pol["path"]) != pol["sha256"]:
                    problems.append("policy file is not in the source snapshot with the pinned sha256")
            elif not policy_file.is_file() or sha256_file(policy_file) != pol["sha256"]:
                problems.append("policy file missing or its sha256 differs from the pinned value")
            if policy_file.is_file() and sha256_file(policy_file) == pol["sha256"]:
                policy = read_json(policy_file)
        if policy is not None:
            try:
                limits_from_policy = policy_limits(policy)
            except StudyError as exc:
                problems.append(str(exc))
    for prefix in ("logs/", "stages/"):
        for where, entry in (("policy", pol), ("recipe", manifest["recipe"])):
            if isinstance(entry, dict) and str(entry.get("path", "")).startswith(prefix):
                problems.append(f"{where} path must be a snapshot-visible source file, not under {prefix}")

    # Image identity.
    image = manifest["image"]
    if not isinstance(image, dict) or not {"tag", "id"} <= set(image):
        problems.append("image needs tag and id")
    elif registry is not None:
        if image["tag"] != registry.get("image"):
            problems.append(f"image.tag {image['tag']!r} != registry image {registry.get('image')!r}")
        record = root / registry.get("image_id_record", "handoff/environment.json")
        if record.is_file() and read_json(record)["image"]["Id"] != image["id"]:
            problems.append("image.id differs from the recorded handoff solver image ID")
        elif not record.is_file():
            problems.append("handoff solver image record is missing")

    # Recipe (optional) and pinned source files.
    recipe = manifest["recipe"]
    if recipe is not None:
        problems += _hash_entry_problems(recipe, "recipe")
    pinned = manifest["pinned_files"]
    entries = [("recipe", recipe)] if recipe else []
    if not isinstance(pinned, dict):
        problems.append("pinned_files must map path -> sha256")
    else:
        entries += [(f"pinned_files[{k}]", {"path": k, "sha256": v}) for k, v in pinned.items()]
    for where, entry in entries:
        if _hash_entry_problems(entry, where):
            problems += _hash_entry_problems(entry, where)
            continue
        actual = source_files.get(entry["path"]) if source_files is not None else (
            sha256_file(root / entry["path"]) if (root / entry["path"]).is_file() else None)
        if actual != entry["sha256"]:
            problems.append(f"{where}: {entry['path']} sha256 differs from the pinned value or is absent from the source")

    # Checkpoints: only identified, hashed, non-working-case sources.
    checkpoints = manifest["checkpoints"]
    produced = {}
    for case in cases:
        if isinstance(case, dict) and isinstance(case.get("produces_checkpoint"), dict):
            produced[case["produces_checkpoint"].get("name")] = case.get("id")
    case_order = [c.get("id") for c in cases if isinstance(c, dict)]
    if not isinstance(checkpoints, dict) or not checkpoints:
        problems.append("checkpoints must be a nonempty mapping")
        checkpoints = {}
    for name, entry in checkpoints.items():
        where = f"checkpoints[{name}]"
        if not isinstance(entry, dict) or entry.get("source") not in ("registry_seed", "produced"):
            problems.append(f"{where}: source must be registry_seed or produced")
            continue
        if entry["source"] == "registry_seed":
            if registry is None or name not in registry.get("seeds", {}):
                problems.append(f"{where}: unknown checkpoint (not a registered seed)")
                continue
            expected_record = registry["seeds"][name]["record"]
            if entry.get("record") != expected_record:
                problems.append(f"{where}: record must be the registered {expected_record}")
            first = PurePosixPath(str(entry.get("record", ""))).parts[:1]
            if first and (first[0] in WORKING_CASE_ROOTS or first[0].startswith("processor")):
                problems.append(f"{where}: a working-case path is not an acceptable checkpoint record")
            record_path = (seed_records or {}).get(name) or root / expected_record
            if not SHA_RE.match(str(entry.get("record_sha256", ""))):
                problems.append(f"{where}: record_sha256 required")
            elif not Path(record_path).is_file() or sha256_file(record_path) != entry["record_sha256"]:
                problems.append(f"{where}: seed record missing or its sha256 differs from the pinned value")
        else:
            producer = produced.get(name)
            if not producer or entry.get("produced_by") != producer:
                problems.append(f"{where}: produced_by must name the case declaring produces_checkpoint {name!r}")
    seed = manifest["seed"]
    if not isinstance(seed, dict) or seed.get("checkpoint") not in checkpoints \
            or checkpoints.get(seed.get("checkpoint"), {}).get("source") != "registry_seed":
        problems.append("seed.checkpoint must name a registry_seed checkpoint")

    # Resources and budgets.
    resources = manifest["resources"]
    if not isinstance(resources, dict) or set(resources) != RESOURCE_KEYS:
        problems.append("resources must define exactly: " + ", ".join(sorted(RESOURCE_KEYS)))
        resources = {}
    else:
        for key in RESOURCE_KEYS - {"swap", "mpi_bind_to_cores"}:
            if not _is_num(resources[key]) or resources[key] <= 0:
                problems.append(f"resources.{key} must be a positive number")
        if resources["swap"] is not False:
            problems.append("resources.swap must be false (container swap limit equals its memory cap)")
        if resources["mpi_bind_to_cores"] is not True:
            problems.append("resources.mpi_bind_to_cores must be true")
        if resources["omp_threads"] != 1:
            problems.append("resources.omp_threads must be 1")
        if limits_from_policy:
            lp = limits_from_policy
            for key, bound, kind in (("ranks", lp["ranks"], "max"), ("memory_cap_gib", lp["memory_cap_max_gib"], "max"),
                                     ("max_snapshot_gib", lp["max_snapshot_gib"], "max"),
                                     ("min_free_disk_gib", lp["min_free_disk_gib"], "min"),
                                     ("min_free_inodes", lp["min_free_inodes"], "min")):
                if _is_num(resources.get(key)) and ((kind == "max" and resources[key] > bound)
                                                    or (kind == "min" and resources[key] < bound)):
                    problems.append(f"resources.{key} {resources[key]} violates the frozen policy {kind} {bound}")
            if lp["swap_enabled"]:
                problems.append("frozen policy enables swap; the launcher supports only no-swap studies")
            if resources.get("shm_gib") != lp["shm_gib"]:
                problems.append(f"resources.shm_gib must equal the policy shared memory {lp['shm_gib']} GiB")
        if _is_num(resources.get("min_memory_gib")) and _is_num(resources.get("memory_cap_gib")) \
                and resources["min_memory_gib"] > resources["memory_cap_gib"]:
            problems.append("resources.min_memory_gib exceeds memory_cap_gib")
        if _is_num(resources.get("shm_gib")) and _is_num(resources.get("min_memory_gib")) \
                and resources["shm_gib"] >= resources["min_memory_gib"]:
            problems.append("resources.shm_gib must be below min_memory_gib (shared memory counts against the cap)")
    retries = manifest["retries"]
    max_attempts = retries.get("max_attempts_per_case") if isinstance(retries, dict) else None
    if not _is_int(max_attempts) or not 1 <= max_attempts <= 5:
        problems.append("retries.max_attempts_per_case must be an integer in 1..5")
        max_attempts = 1
    cap = manifest["per_solve_cap"]
    if limits_from_policy:
        if not isinstance(cap, dict) or cap.get("production") != limits_from_policy["production_cap"] \
                or cap.get("diagnostic") != limits_from_policy["diagnostic_cap"]:
            problems.append("per_solve_cap must equal the policy production/diagnostic iteration caps")

    # Cases.
    seen = set()
    phase_of = {}
    solver_total = 0
    for index, case in enumerate(cases):
        where = f"cases[{index}]"
        if not isinstance(case, dict):
            problems.append(f"{where}: must be an object")
            continue
        extra = sorted(set(case) - CASE_KEYS)
        if extra:
            problems.append(f"{where}: unknown keys {', '.join(extra)}")
        cid = case.get("id")
        if not isinstance(cid, str) or not ID_RE.match(cid):
            problems.append(f"{where}: id must match {ID_RE.pattern}")
            continue
        where = f"case {cid}"
        if cid in seen:
            problems.append(f"{where}: duplicate id")
        seen.add(cid)
        phase_of[cid] = case.get("phase")
        for key in ("phase", "kind", "wall_seconds", "max_attempts", "solver"):
            if key not in case:
                problems.append(f"{where}: missing {key}")
        kind = case.get("kind")
        if kind == "stage":
            if case.get("stage") not in ALLOWED_STAGES:
                problems.append(f"{where}: stage must be one of the launch.sh stages")
            if "argv" in case:
                problems.append(f"{where}: a stage case takes no argv")
        elif kind == "command":
            argv = case.get("argv")
            if not isinstance(argv, list) or not argv:
                problems.append(f"{where}: command case needs a nonempty argv")
            else:
                for word in argv:
                    problems += _word_problems(word, f"{where}.argv")
            if "stage" in case:
                problems.append(f"{where}: a command case takes no stage")
        elif "kind" in case:
            problems.append(f"{where}: kind must be one of {', '.join(CASE_KINDS)}")
        env = case.get("env", {})
        if not isinstance(env, dict):
            problems.append(f"{where}: env must be an object")
        else:
            for name, value in env.items():
                if not ENV_NAME_RE.match(str(name)) or name in PINNED_ENV:
                    problems.append(f"{where}: env {name!r} is invalid or pinned by the launcher")
                elif not isinstance(value, str) or not ENV_VALUE_RE.match(value):
                    problems.append(f"{where}: env {name} value is not a safe word")
        for number, command in enumerate(case.get("prepare", [])):
            if not isinstance(command, list) or not command or command[0] not in ("python3", "bash"):
                problems.append(f"{where}: prepare[{number}] must be an argv list starting with python3 or bash")
            else:
                for word in command:
                    problems += _word_problems(word, f"{where}.prepare[{number}]")
        checkpoint = case.get("checkpoint")
        if checkpoint is not None:
            if checkpoint not in checkpoints:
                problems.append(f"{where}: unknown checkpoint {checkpoint!r}")
            elif checkpoints[checkpoint].get("source") == "produced":
                producer = checkpoints[checkpoint].get("produced_by")
                if producer not in case_order[:index]:
                    problems.append(f"{where}: checkpoint {checkpoint!r} is produced by a case that does not run earlier")
                elif producer not in case.get("depends_on", []):
                    problems.append(f"{where}: must depend on {producer} which produces checkpoint {checkpoint!r}")
        for dep in case.get("depends_on", []):
            if dep not in case_order[:index]:
                problems.append(f"{where}: depends_on {dep!r} must name an earlier case")
        produces = case.get("produces_checkpoint")
        if produces is not None:
            if not isinstance(produces, dict) or set(produces) != {"name", "path"} or \
                    not str(produces.get("path", "")).startswith("checkpoints/") or not safe_relative(produces.get("path")):
                problems.append(f"{where}: produces_checkpoint needs name and a path under checkpoints/")
        wall = case.get("wall_seconds")
        if not _is_int(wall) or wall <= 0:
            problems.append(f"{where}: wall_seconds must be a positive integer")
        attempts = case.get("max_attempts")
        if not _is_int(attempts) or not 1 <= attempts <= max_attempts:
            problems.append(f"{where}: max_attempts must be in 1..{max_attempts} (retries.max_attempts_per_case)")
        if _is_int(wall) and _is_int(attempts) and wall > 0:
            solver_total += wall * attempts
        solver = case.get("solver")
        cap_value = case.get("iteration_cap")
        if solver is True:
            if not _is_int(cap_value) or cap_value < 1:
                problems.append(f"{where}: a solver case needs an integer iteration_cap")
            elif limits_from_policy:
                production, diagnostic = limits_from_policy["production_cap"], limits_from_policy["diagnostic_cap"]
                if case.get("diagnostic_cap") is True:
                    if cap_value > diagnostic:
                        problems.append(f"{where}: diagnostic iteration_cap {cap_value} exceeds {diagnostic}")
                elif cap_value > production:
                    problems.append(f"{where}: iteration_cap {cap_value} exceeds the production cap {production}; "
                                    "an explicitly recorded diagnostic_cap is required above it")
        elif solver is False:
            if cap_value is not None or case.get("diagnostic_cap"):
                problems.append(f"{where}: a mesh-only case takes no iteration cap")
        elif "solver" in case:
            problems.append(f"{where}: solver must be a boolean")
        codes = case.get("diagnostic_exit_codes", [4])
        if not isinstance(codes, list) or not all(_is_int(c) and 0 < c < 256 for c in codes):
            problems.append(f"{where}: diagnostic_exit_codes must be positive exit codes")
        for output in case.get("outputs", []):
            if not safe_relative(output) or not output.lower().endswith(EVIDENCE_EXTENSIONS):
                problems.append(f"{where}: output {output!r} must be a relative evidence file")

    # Phases and stop conditions.
    phases = manifest["phases"]
    placed = []
    if not isinstance(phases, list) or not phases:
        problems.append("phases must be a nonempty list")
        phases = []
    for phase in phases:
        if not isinstance(phase, dict) or set(phase) != {"name", "cases"} or not isinstance(phase["cases"], list):
            problems.append("each phase needs exactly name and cases")
            continue
        for cid in phase["cases"]:
            placed.append(cid)
            if phase_of.get(cid) != phase["name"]:
                problems.append(f"case {cid} is listed in phase {phase['name']!r} but declares {phase_of.get(cid)!r}")
    if sorted(placed) != sorted(seen) or len(placed) != len(set(placed)):
        problems.append("phases must list every case exactly once")
    elif placed != [c.get("id") for c in cases]:
        problems.append("phase order must match case order")
    phase_names = {p.get("name") for p in phases if isinstance(p, dict)}
    for number, cond in enumerate(manifest["stop_conditions"] if isinstance(manifest["stop_conditions"], list) else [None]):
        where = f"stop_conditions[{number}]"
        if not isinstance(cond, dict) or not {"id", "status_in", "action"} <= set(cond) or cond.get("action") != "stop" \
                or not set(cond) <= {"id", "case", "phase", "status_in", "action"} \
                or ("case" in cond) == ("phase" in cond):
            problems.append(f"{where}: needs id, status_in, action=stop and exactly one of case/phase")
            continue
        if not set(cond["status_in"]) <= {"rejected", "failed"} or not cond["status_in"]:
            problems.append(f"{where}: status_in must be a subset of rejected/failed")
        if cond.get("case") is not None and cond["case"] not in seen:
            problems.append(f"{where}: unknown case")
        if cond.get("phase") is not None and cond["phase"] not in phase_names:
            problems.append(f"{where}: unknown phase")

    # Budget: complete solver time versus the whole job.
    if resources:
        if solver_total > resources["solver_budget_seconds"]:
            problems.append(f"sum of case wall caps x attempts {solver_total}s exceeds solver_budget_seconds "
                            f"{resources['solver_budget_seconds']}")
        if resources["solver_budget_seconds"] + resources["overhead_seconds"] > resources["job_budget_seconds"]:
            problems.append("solver_budget_seconds + overhead_seconds exceed job_budget_seconds")

    # Evidence outputs.
    for number, item in enumerate(manifest["evidence_outputs"] if isinstance(manifest["evidence_outputs"], list) else [None]):
        where = f"evidence_outputs[{number}]"
        if not isinstance(item, dict) or not {"path", "kind", "max_bytes"} <= set(item) \
                or not set(item) <= {"path", "kind", "max_bytes", "tail_lines"}:
            problems.append(f"{where}: needs path, kind, max_bytes (optional tail_lines)")
            continue
        if not safe_relative(item["path"]) or not item["path"].lower().endswith(EVIDENCE_EXTENSIONS):
            problems.append(f"{where}: path must be a relative evidence file or glob with an allowed extension")
        if item["kind"] not in EVIDENCE_KINDS:
            problems.append(f"{where}: kind must be one of {', '.join(EVIDENCE_KINDS)}")
        if not _is_int(item["max_bytes"]) or not 0 < item["max_bytes"] <= COLLECT_MAX_FILE_BYTES:
            problems.append(f"{where}: max_bytes must be in 1..{COLLECT_MAX_FILE_BYTES}")
        if item["kind"] == "log_tail" and not (_is_int(item.get("tail_lines")) and 0 < item["tail_lines"] <= 5000):
            problems.append(f"{where}: log_tail needs tail_lines in 1..5000")
    if study_path is not None and source_files is not None and study_path not in source_files:
        problems.append("the study manifest itself is not part of the source snapshot")
    if problems:
        raise ManifestError(problems)
    return manifest


def load_manifest(path):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError) as exc:
        raise ManifestError([f"cannot read manifest {path}: {exc}"])


def solver_wall_total(manifest):
    return sum(c["wall_seconds"] * c["max_attempts"] for c in manifest["cases"])


def frozen_inputs(manifest, study_sha256, tree_sha, payload_sha=None):
    """Hashes that identify every input of a study; the same on the workstation and on the host."""
    seed = manifest["checkpoints"][manifest["seed"]["checkpoint"]]
    return {"study_sha256": study_sha256, "policy_sha256": manifest["policy"]["sha256"],
            "image_id": manifest["image"]["id"], "seed_checkpoint": manifest["seed"]["checkpoint"],
            "seed_record_sha256": seed["record_sha256"],
            "recipe_sha256": manifest["recipe"]["sha256"] if manifest["recipe"] else None,
            "pinned_files": dict(sorted(manifest["pinned_files"].items())), "source_tree_sha256": tree_sha}


def case_input_hash(frozen, case, dependency_hashes):
    return sha256_bytes(canonical_json({"frozen": frozen, "case": case, "depends_on": dependency_hashes}).encode())


def case_input_hashes(manifest, frozen):
    hashes = {}
    for case in manifest["cases"]:
        hashes[case["id"]] = case_input_hash(frozen, case, {d: hashes[d] for d in sorted(case.get("depends_on", []))})
    return hashes


# ------------------------------------------------------------ system executor

class Result:
    def __init__(self, returncode, stdout="", stderr=""):
        self.returncode, self.stdout, self.stderr = returncode, stdout, stderr


class SystemExecutor:
    """Real host operations. Tests substitute a double with the same methods."""

    def run(self, argv, *, input=None, timeout=None, env=None, cwd=None):
        try:
            done = subprocess.run(argv, input=input, capture_output=True, text=True, timeout=timeout,
                                  env=env, cwd=cwd)
        except FileNotFoundError as exc:
            return Result(127, "", str(exc))
        except subprocess.TimeoutExpired:
            return Result(124, "", "timeout")
        return Result(done.returncode, done.stdout, done.stderr)

    def which(self, name):
        return shutil.which(name)

    def disk_free(self, path):
        stat = os.statvfs(str(path))
        return stat.f_bavail * stat.f_frsize, stat.f_favail

    def tree_bytes(self, path):
        total = 0
        for base, _dirs, names in os.walk(str(path)):
            for name in names:
                try:
                    total += os.lstat(os.path.join(base, name)).st_size
                except OSError:
                    pass
        return total

    def read_text(self, path):
        return Path(path).read_text()

    def now(self):
        return time.time()

    def sleep(self, seconds):
        time.sleep(seconds)

    def hostname(self):
        return os.uname().nodename

    def pid(self):
        return os.getpid()


def docker_state(executor, name):
    """``docker inspect`` State of a named container, or None when it does not exist."""
    result = executor.run(["docker", "inspect", "--format", "{{json .State}}", name], timeout=30)
    if result.returncode != 0:
        if result.returncode == 1 and re.search(r"no such (object|container)", result.stderr, re.I):
            return None
        raise DockerStateUnknown(f"Cannot establish Docker state for {name}: {result.stderr[-200:]}", EXIT_REFUSED)
    try:
        return json.loads(result.stdout)
    except ValueError:
        raise DockerStateUnknown(f"Unparseable docker state for {name}", EXIT_REFUSED)


def unit_state(executor, unit):
    """active | inactive | unknown (systemctl failed to answer; callers fail closed)."""
    result = executor.run(["systemctl", "--user", "is-active", unit], timeout=20)
    text = result.stdout.strip()
    if text in ("active", "activating", "reloading"):
        return "active"
    if text in ("inactive", "failed", "deactivating") or "could not be found" in result.stderr:
        return "inactive"
    return "unknown"


# --------------------------------------------------------------------- monitor

def heartbeat_age(monitor, now):
    stamp = (monitor or {}).get("heartbeat_epoch")
    return None if not _is_num(stamp) else max(0.0, now - stamp)


def classify_run(monitor, unit, age, stale_after):
    """Pure classification used for resume and lease staleness.

    absent | starting | running | terminal | crashed | unknown. Anything uncertain is ``unknown``
    and callers must treat it as live.
    """
    if monitor is None:
        return "absent"
    status = monitor.get("status")
    if status in TERMINAL_STATES:
        return "terminal"
    if unit == "active":
        return "running" if status == MONITORING else "starting"
    if unit == "unknown" or age is None:
        return "unknown"
    return "crashed" if age > stale_after else "unknown"


class Monitor:
    """The remote JSON the task runner polls (logs/study_monitor.json)."""

    def __init__(self, root, executor, label, study_sha256, unit=None, base=None, extra=None):
        self.root, self.ex = Path(root), executor
        self.path = self.root / MONITOR_RELATIVE_PATH
        self.state = dict(base or {})
        self.state.update({"schema_version": 1, "label": label, "case_dir": str(self.root),
                           "study_sha256": study_sha256, "unit": unit, "pid": executor.pid(),
                           "oom_killed": False})
        self.state.setdefault("status", STARTING)
        self.state.setdefault("exit_code", None)
        self.state.setdefault("started_at", utc_iso(executor.now()))
        self.state.setdefault("consumed_seconds", 0.0)
        self.state.update(extra or {})

    def update(self, **fields):
        now = self.ex.now()
        self.state.update(fields)
        self.state["updated_at"] = utc_iso(now)
        self.state["heartbeat_epoch"] = now
        self.state["heartbeat_at"] = utc_iso(now)
        if "oom_killed" in self.state and not isinstance(self.state["oom_killed"], bool):
            raise StudyError("oom_killed must be an explicit boolean", EXIT_FAILED)
        atomic_write_json(self.path, self.state)

    def finish(self, exit_code, status=FINISHED, oom_killed=False, **fields):
        self.update(status=status, exit_code=int(exit_code), oom_killed=bool(oom_killed),
                    finished_at=utc_iso(self.ex.now()), **fields)


def read_monitor(root):
    path = Path(root) / MONITOR_RELATIVE_PATH
    if not path.is_file():
        return None
    try:
        return read_json(path)
    except ValueError:
        return {"status": "unreadable"}


# ---------------------------------------------------------------------- lease

class Lease:
    """One solver job of this case across hosts: a lease directory per host runs_root.

    ``mkdir`` is the atomic step; the lease content is written (atomically) inside it. A stale lease is moved
    to a history directory, never deleted, and only on positive evidence (terminal or crashed run, or an
    expired launch that never created a launch marker). Uncertain evidence keeps the lease.
    """

    LAUNCH_TTL_SECONDS = 3600
    DRIVER_STALE_SECONDS = 900

    def __init__(self, runs_root, executor):
        self.runs_root, self.ex = Path(runs_root), executor
        self.dir = self.runs_root / LEASE_DIRNAME
        self.file = self.dir / "lease.json"
        self.history = self.runs_root / LEASE_STALE_DIRNAME

    def read(self):
        if not self.dir.is_dir():
            return None
        if not self.file.is_file():
            return {"partial": True, "created_epoch": self.dir.stat().st_mtime}
        try:
            return read_json(self.file)
        except ValueError:
            return {"partial": True, "created_epoch": self.file.stat().st_mtime}

    def verdict(self, lease):
        """none | live | stale | unknown for an existing lease."""
        if lease is None:
            return "none", "no lease"
        now = self.ex.now()
        if lease.get("partial"):
            return ("stale", "partial lease older than 120 s") if now - lease["created_epoch"] > 120 \
                else ("live", "lease being created")
        remote = lease.get("remote_directory")
        monitor = read_monitor(remote) if remote else None
        marker = bool(remote) and (Path(remote) / LAUNCH_MARKER).is_file()
        if monitor is None and not marker:
            # Launch in progress or abandoned before the driver was ever started.
            if now > lease.get("expires_epoch", 0):
                return "stale", "launch lease expired before any driver start"
            return "live", "launch in progress"
        unit = unit_state(self.ex, monitor.get("unit")) if monitor and monitor.get("unit") else \
            ("unknown" if monitor else "inactive")
        kind = classify_run(monitor, unit, heartbeat_age(monitor, now), self.DRIVER_STALE_SECONDS)
        if kind == "terminal":
            return "stale", "run reached a terminal monitor state"
        if kind == "crashed":
            return "stale", "driver unit inactive and heartbeat stale"
        if monitor is None and marker:
            return "unknown", "launch marker present but no monitor"
        return ("live", f"run {kind}") if kind in ("running", "starting") else ("unknown", f"run {kind}")

    def scan(self):
        lease = self.read()
        verdict, reason = self.verdict(lease)
        return {"lease": lease, "verdict": verdict, "reason": reason, "runs_root": str(self.runs_root)}

    def _archive(self, lease, reason):
        self.history.mkdir(parents=True, exist_ok=True)
        stamp = utc_iso(self.ex.now()).replace(":", "").replace("+", "_")
        target = self.history / f"{(lease or {}).get('label', 'partial')}-{stamp}-{uuid.uuid4().hex[:6]}"
        os.rename(self.dir, target)
        atomic_write_json(target / "archived.json", {"reason": reason, "at": utc_iso(self.ex.now()), "lease": lease})
        return str(target)

    def acquire(self, label, study_sha256, remote_directory, host, ttl=None):
        reclaimed = None
        for _ in range(2):
            try:
                self.runs_root.mkdir(parents=True, exist_ok=True)
                os.mkdir(self.dir)
            except FileExistsError:
                lease = self.read()
                if lease and lease.get("label") == label and not lease.get("partial"):
                    # The same launch re-entering (resume/reconcile): refresh in place.
                    return self.update(label, phase="launching", remote_directory=remote_directory), reclaimed
                verdict, reason = self.verdict(lease)
                if verdict != "stale":
                    raise LeaseHeld(f"A solver lease is held ({verdict}: {reason}) by "
                                    f"{(lease or {}).get('label', 'an unfinished launch')}",
                                    EXIT_REFUSED, {"holder": lease, "verdict": verdict, "reason": reason})
                reclaimed = {"archived_to": self._archive(lease, reason), "reason": reason, "previous": lease}
                continue
            now = self.ex.now()
            lease = {"schema_version": 1, "label": label, "study_sha256": study_sha256, "host": host,
                     "remote_directory": remote_directory, "phase": "launching", "created_at": utc_iso(now),
                     "created_epoch": now, "updated_at": utc_iso(now),
                     "expires_epoch": now + (ttl or self.LAUNCH_TTL_SECONDS),
                     "owner": {"hostname": self.ex.hostname(), "pid": self.ex.pid()}}
            atomic_write_json(self.file, lease)
            return lease, reclaimed
        raise LeaseHeld("Could not acquire the solver lease", EXIT_REFUSED)

    def update(self, label, **fields):
        lease = self.read()
        if not lease or lease.get("partial") or lease.get("label") != label:
            raise LeaseHeld(f"Lease is not held by {label}", EXIT_REFUSED, {"holder": lease})
        now = self.ex.now()
        lease.update(fields)
        lease["updated_at"] = utc_iso(now)
        if lease.get("phase") == "launching":
            lease["expires_epoch"] = now + self.LAUNCH_TTL_SECONDS
        atomic_write_json(self.file, lease)
        return lease

    def release(self, label, reason="released"):
        lease = self.read()
        if lease is None:
            return {"released": False, "reason": "no lease"}
        if lease.get("partial") or lease.get("label") != label:
            raise LeaseHeld(f"Refusing to release a lease held by {(lease or {}).get('label')}", EXIT_REFUSED,
                            {"holder": lease})
        return {"released": True, "archived_to": self._archive(lease, reason)}


# -------------------------------------------------------------------- progress

class Progress:
    """Per-case status, written atomically; completed cases are immutable."""

    def __init__(self, root):
        self.root = Path(root) / STUDY_DIR / "cases"

    def case_dir(self, cid):
        return self.root / cid

    def attempt_dir(self, cid, attempt):
        return self.case_dir(cid) / f"attempt-{attempt}"

    def status_path(self, cid):
        return self.case_dir(cid) / "status.json"

    def read(self, cid):
        path = self.status_path(cid)
        return read_json(path) if path.is_file() else None

    def create(self, case, input_hash, now):
        record = {"schema_version": 1, "case_id": case["id"], "phase": case["phase"], "input_hash": input_hash,
                  "status": "pending", "max_attempts": case["max_attempts"], "attempts": [], "updated_at": utc_iso(now)}
        try:
            create_exclusive_json(self.status_path(case["id"]), record)
        except FileExistsError:
            existing = self.read(case["id"])
            if existing["input_hash"] != input_hash:
                raise RestartMismatch(f"Case {case['id']} exists with a different input hash; refusing reuse",
                                      EXIT_REFUSED, {"case": case["id"], "recorded": existing["input_hash"],
                                                     "current": input_hash})
            return existing
        return record

    def save(self, record, now):
        cid, new = record["case_id"], record["status"]
        old = self.read(cid)
        if new not in CASE_STATUSES:
            raise StudyError(f"Unknown case status {new!r}", EXIT_FAILED)
        if old is not None and new not in STATUS_TRANSITIONS[old["status"]] and not (new == old["status"] == "running"):
            raise StudyError(f"Illegal status transition for {cid}: {old['status']} -> {new}", EXIT_FAILED)
        if old is not None and old["status"] in ("complete", "rejected"):
            raise StudyError(f"Case {cid} is {old['status']} and immutable", EXIT_FAILED)
        record["updated_at"] = utc_iso(now)
        atomic_write_json(self.status_path(cid), record)
        return record

    def statuses(self, manifest):
        return {c["id"]: (self.read(c["id"]) or {}).get("status", "pending") for c in manifest["cases"]}


def verify_case_evidence(root, record):
    """Re-hash the evidence of the final attempt of a complete/rejected case."""
    attempt = record["attempts"][-1]
    problems = []
    for item in attempt.get("evidence", []):
        path = Path(root) / item["path"]
        if not path.is_file() or sha256_file(path) != item["sha256"]:
            problems.append(item["path"])
    return problems


def checkpoint_tree_digest(path):
    path = Path(path)
    if not path.is_dir():
        raise StudyError(f"Checkpoint directory is missing: {path}", EXIT_REFUSED)
    digest, count, size = hashlib.sha256(), 0, 0
    for base, dirs, names in os.walk(str(path)):
        dirs.sort()
        for name in sorted(names):
            full = os.path.join(base, name)
            rel = os.path.relpath(full, str(path))
            file_hash = sha256_file(full)
            digest.update(f"{file_hash}  {rel}\n".encode())
            count += 1
            size += os.path.getsize(full)
    return {"tree_digest": digest.hexdigest(), "files": count, "bytes": size}


class CheckpointRegistry:
    """Working checkpoints produced by earlier cases; unknown names are refused."""

    def __init__(self, root):
        self.path = Path(root) / STUDY_DIR / "checkpoint_registry.json"

    def read(self):
        return read_json(self.path) if self.path.is_file() else {"schema_version": 1, "checkpoints": {}}

    def register(self, name, entry):
        data = self.read()
        if name in data["checkpoints"] and data["checkpoints"][name]["tree_digest"] != entry["tree_digest"]:
            raise RestartMismatch(f"Checkpoint {name} is already registered with a different digest", EXIT_REFUSED)
        data["checkpoints"][name] = entry
        atomic_write_json(self.path, data)

    def resolve(self, name, root):
        entry = self.read()["checkpoints"].get(name)
        if entry is None:
            raise StudyError(f"Unknown checkpoint {name!r}: not registered by a completed case", EXIT_REFUSED)
        path = Path(root) / entry["path"]
        current = checkpoint_tree_digest(path)
        if current["tree_digest"] != entry["tree_digest"]:
            raise RestartMismatch(f"Checkpoint {name} changed since it was registered (restart mismatch)",
                                  EXIT_REFUSED, {"recorded": entry["tree_digest"], "current": current["tree_digest"]})
        return path


# -------------------------------------------------------- snapshot verification

def verify_source(root, expect_tree=None, expect_payload=None):
    """Re-hash the whole immutable snapshot against its manifest. Raise on any difference."""
    root = Path(root)
    manifest_path = root / SNAPSHOT_MANIFEST
    if not manifest_path.is_file():
        raise StudyError("Source snapshot manifest is missing", EXIT_REFUSED)
    manifest = read_json(manifest_path)
    bad = []
    for entry in manifest["files"]:
        path = root / entry["path"]
        if not path.is_file() or path.stat().st_size != entry["bytes"] or sha256_file(path) != entry["sha256"]:
            bad.append(entry["path"])
    if bad:
        raise StudyError(f"Source snapshot was modified ({len(bad)} files differ, e.g. {bad[:3]})", EXIT_REFUSED,
                         {"changed": bad[:20]})
    tree = tree_sha256(manifest["files"])
    if expect_tree and tree != expect_tree:
        raise StudyError("Source tree digest differs from the recorded launch", EXIT_REFUSED)
    payload = (root / PAYLOAD_SHA).read_text().strip() if (root / PAYLOAD_SHA).is_file() else None
    if expect_payload and payload != expect_payload:
        raise StudyError("Source payload digest differs from the recorded launch", EXIT_REFUSED)
    return {"files": len(manifest["files"]), "tree_sha256": tree, "payload_sha256": payload,
            "source_commit": manifest.get("source_commit"),
            "includes_uncommitted_changes": manifest.get("includes_uncommitted_changes"),
            "bytes": sum(e["bytes"] for e in manifest["files"])}


def snapshot_hash_map(root):
    manifest = read_json(Path(root) / SNAPSHOT_MANIFEST)
    return {e["path"]: e["sha256"] for e in manifest["files"]}, manifest


def materialize_workdir(root, destination):
    """Copy the verified snapshot into a fresh, isolated working directory (never reuse an existing one)."""
    root, destination = Path(root), Path(destination)
    if destination.exists():
        raise StudyError(f"Refusing to reuse an existing workdir: {destination}", EXIT_REFUSED)
    manifest = read_json(root / SNAPSHOT_MANIFEST)
    for entry in manifest["files"]:
        target = destination / entry["path"]
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(root / entry["path"], target)
        if sha256_file(target) != entry["sha256"]:
            raise StudyError(f"Copy verification failed for {entry['path']}", EXIT_FAILED)
    (destination / "logs").mkdir(exist_ok=True)
    shutil.copy2(root / SEED_RECORD_REMOTE, destination / SEED_RECORD_REMOTE)
    return destination


# ------------------------------------------------------------ resources / host

def derive_memory_cap_gib(manifest, memory_cap_gib):
    resources = manifest["resources"]
    if not _is_int(memory_cap_gib) or memory_cap_gib < resources["min_memory_gib"]:
        raise StudyError(f"Selected memory cap {memory_cap_gib} GiB is below the study minimum "
                         f"{resources['min_memory_gib']} GiB", EXIT_REFUSED)
    return min(int(resources["memory_cap_gib"]), int(memory_cap_gib))


def host_preflight(executor, root, manifest, memory_cap_gib, prefix, expected_image):
    """Read-only host facts and every resource check. ``passed`` is the conjunction; nothing is launched."""
    resources = manifest["resources"]
    checks = {}
    tools = ("docker", "systemd-run", "systemctl", "python3", "bash")
    missing = [t for t in tools if not executor.which(t)]
    checks["tools"] = {"passed": not missing, "missing": missing}
    meminfo = {}
    try:
        for line in executor.read_text("/proc/meminfo").splitlines():
            key, _, rest = line.partition(":")
            meminfo[key] = int(rest.split()[0]) * 1024
    except (OSError, ValueError, IndexError):
        pass
    available = meminfo.get("MemAvailable")
    checks["available_ram"] = {"passed": available is not None and available >= resources["min_available_ram_gib"] * 2**30
                               and available >= memory_cap_gib * 2**30,
                               "available_gib": None if available is None else round(available / 2**30, 2),
                               "required_gib": max(resources["min_available_ram_gib"], memory_cap_gib)}
    checks["memory_cap"] = {"passed": resources["min_memory_gib"] <= memory_cap_gib <= resources["memory_cap_gib"],
                            "memory_cap_gib": memory_cap_gib, "swap_limit_gib": memory_cap_gib,
                            "shm_gib": resources["shm_gib"], "container_swap": "disabled (swap limit == memory limit)",
                            "host_swap_total_gib": None if "SwapTotal" not in meminfo
                            else round(meminfo["SwapTotal"] / 2**30, 2)}
    free_bytes, free_inodes = executor.disk_free(root)
    checks["free_disk"] = {"passed": free_bytes >= resources["min_free_disk_gib"] * 2**30,
                           "free_gib": round(free_bytes / 2**30, 2), "required_gib": resources["min_free_disk_gib"]}
    checks["free_inodes"] = {"passed": free_inodes >= resources["min_free_inodes"], "free": free_inodes,
                             "required": resources["min_free_inodes"]}
    cores = 0
    lscpu = executor.run(["lscpu", "-p=Core,Socket"], timeout=20)
    if lscpu.returncode == 0:
        cores = len({line for line in lscpu.stdout.splitlines() if line and not line.startswith("#")})
    checks["physical_cores"] = {"passed": cores >= resources["ranks"], "physical_cores": cores, "ranks": resources["ranks"],
                                "mpi_bind_to_cores": True, "omp_threads": 1}
    image = executor.run(["docker", "image", "inspect", "--format", "{{.Id}}", manifest["image"]["tag"]], timeout=30)
    checks["exact_image"] = {"passed": image.returncode == 0 and image.stdout.strip() == expected_image,
                             "image_id": image.stdout.strip(), "expected": expected_image}
    ps = executor.run(["docker", "ps", "--format", "{{.Names}}"], timeout=30)
    running = [n for n in ps.stdout.split() if n.startswith(prefix)] if ps.returncode == 0 else None
    checks["no_case_container"] = {"passed": running == [], "running": running}
    systemd = executor.run(["systemctl", "--user", "show-environment"], timeout=20)
    checks["user_systemd"] = {"passed": systemd.returncode == 0}
    return {"passed": all(c["passed"] for c in checks.values()), "checks": checks,
            "failed": sorted(k for k, c in checks.items() if not c["passed"]), "host": executor.hostname()}


def container_name(prefix, label, case_id, attempt):
    base = re.sub(r"[^a-z0-9-]+", "-", f"{label}-{case_id}-a{attempt}".lower().replace("_", "-")).strip("-")
    name = f"{prefix}-study-{base}"
    if len(name) > 63:
        name = name[:54] + "-" + sha256_bytes(name.encode())[:8]
    return name


def stage_environment(base_env, manifest, memory_cap_gib, case, name, cap_note=None):
    """Environment for ``launch.sh <stage>``; the launcher-pinned values always win."""
    resources = manifest["resources"]
    env = dict(base_env)
    env.update(case.get("env", {}))
    env.update({"DAFOAM_IMAGE": manifest["image"]["tag"], "DAFOAM_CONTAINER_NAME": name,
                "DAFOAM_MEMORY_LIMIT": f"{memory_cap_gib}g", "DAFOAM_MEMORY_SWAP_LIMIT": f"{memory_cap_gib}g",
                "DAFOAM_SHM_SIZE": f"{int(resources['shm_gib'])}g", "N_PROCS": str(int(resources["ranks"])),
                "MPI_BIND_TO_CORES": "1", "OMP_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1", "MKL_NUM_THREADS": "1",
                "PROFILE_FAIRNESS_ROOT_DIR": "reference/analytic_cad", "AUTO_DASHBOARD": "0"})
    if case.get("solver") and case.get("iteration_cap"):
        env["PRIMAL_ITERATION_CAP"] = str(case["iteration_cap"])
    return env


def command_docker_argv(manifest, memory_cap_gib, case, name, workdir, gid, uid_gid, argv):
    """``docker run`` for a command case: fixed caps, no swap, shm, pinned thread counts, bind of the isolated workdir."""
    resources = manifest["resources"]
    env = {"HOME": "/home/dafoamuser", "MPLCONFIGDIR": "/tmp/matplotlib", "OMP_NUM_THREADS": "1",
           "OPENBLAS_NUM_THREADS": "1", "MKL_NUM_THREADS": "1", "MALLOC_ARENA_MAX": "2", "N_PROCS": str(int(resources["ranks"])),
           "MPI_BIND_TO_CORES": "1", "PROFILE_FAIRNESS_ROOT_DIR": "reference/analytic_cad"}
    env.update(case.get("env", {}))
    if case.get("solver") and case.get("iteration_cap"):
        env["PRIMAL_ITERATION_CAP"] = str(case["iteration_cap"])
    command = ["docker", "run", "-d", "--name", name, "--memory", f"{memory_cap_gib}g",
               "--memory-swap", f"{memory_cap_gib}g", "--shm-size", f"{int(resources['shm_gib'])}g",
               "--user", uid_gid, "--group-add", str(gid), "--volume", f"{workdir}:/work", "--workdir", "/work"]
    for key in sorted(env):
        command += ["--env", f"{key}={env[key]}"]
    command += [manifest["image"]["tag"], "bash", "-lc",
                'set -o pipefail; source /home/dafoamuser/dafoam/loadDAFoam.sh && exec "$@"', "study-case", *argv]
    return command


def substitute(words, values):
    out = []
    for word in words:
        for key, value in values.items():
            word = word.replace("{" + key + "}", str(value))
        if re.search(r"\{[^}]*\}", word):
            raise StudyError(f"Unresolved placeholder in {word!r}", EXIT_REFUSED)
        out.append(word)
    return out


def _load_module(path, name):
    spec = importlib.util.spec_from_file_location(name, str(path))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def watchdog_guard(root):
    """Reuse the existing watchdog's pure limit check instead of re-implementing it."""
    module = _load_module(Path(root) / "migration" / "watch_run_resources.py", "study_watch_run_resources")
    return module.guard_reason


# ---------------------------------------------------------------- the driver

class StudyDriver:
    """Runs the ordered cases of one study on this host, independent of any chat session."""

    def __init__(self, executor, root, manifest, study_path, label, runs_root, memory_cap_gib, seed_state,
                 resume=False, prefix="dafoam-two-element", guard=None, unit=None):
        self.ex, self.root, self.manifest, self.label = executor, Path(root), manifest, label
        self.study_path, self.runs_root, self.seed_state = study_path, runs_root, seed_state
        self.memory_cap_gib, self.resume, self.prefix = memory_cap_gib, resume, prefix
        self.progress = Progress(root)
        self.registry = CheckpointRegistry(root)
        self.guard = guard or watchdog_guard(root)
        source_files, snapshot = snapshot_hash_map(root)
        self.study_sha = source_files[study_path]
        self.frozen = frozen_inputs(manifest, self.study_sha, tree_sha256(snapshot["files"]))
        self.hashes = case_input_hashes(manifest, self.frozen)
        previous = read_monitor(root) or {}
        base = {k: previous[k] for k in ("started_at", "consumed_seconds", "solver_consumed_seconds", "resumes")
                if k in previous} if resume else {}
        self.monitor = Monitor(root, executor, label, self.study_sha, unit=unit, base=base)
        self.monitor.state.setdefault("solver_consumed_seconds", 0.0)
        self.base_consumed = float(self.monitor.state["consumed_seconds"])
        self.base_solver = float(self.monitor.state["solver_consumed_seconds"])
        self.run_start = executor.now()
        self.solver_this_run = 0.0
        self.resource_reason = None
        self.oom = False
        self.limits = manifest["resources"]
        self.stopped_by = None

    # -- accounting and monitor
    def consumed(self):
        return self.base_consumed + (self.ex.now() - self.run_start)

    def solver_consumed(self, extra=0.0):
        return self.base_solver + self.solver_this_run + extra

    def beat(self, solver_elapsed=0.0, **fields):
        self.monitor.update(consumed_seconds=round(self.consumed(), 1),
                            solver_consumed_seconds=round(self.solver_consumed(solver_elapsed), 1),
                            counts=self.counts(), **fields)

    def counts(self):
        tally = {s: 0 for s in CASE_STATUSES}
        for status in self.progress.statuses(self.manifest).values():
            tally[status] += 1
        return tally

    # -- reconciliation (before any case starts)
    def reconcile(self):
        """Validate the recorded state of every case. Raises RestartMismatch (fail closed) on any difference."""
        plan = []
        for case in self.manifest["cases"]:
            cid, want = case["id"], self.hashes[case["id"]]
            record = self.progress.read(cid)
            if record is None:
                plan.append((case, "run"))
                continue
            if record["input_hash"] != want:
                raise RestartMismatch(f"Case {cid} was recorded with different inputs (restart mismatch); refusing",
                                      EXIT_REFUSED, {"case": cid, "recorded": record["input_hash"], "current": want})
            status = record["status"]
            if status in ("complete", "rejected"):
                changed = verify_case_evidence(self.root, record)
                if changed:
                    raise RestartMismatch(f"Evidence of {status} case {cid} changed: {changed[:3]}", EXIT_REFUSED,
                                          {"case": cid, "changed": changed})
                plan.append((case, "skip"))
            elif status == "running":
                plan.append((case, "recover"))
            elif status == "failed":
                plan.append((case, "retry" if len(record["attempts"]) < case["max_attempts"] else "exhausted"))
            else:
                plan.append((case, "run"))
        return plan

    # -- one attempt
    def _finalize_outcome(self, case, record, attempt, outcome, workdir):
        codes = case.get("diagnostic_exit_codes", [4])
        reason = outcome.get("reason")
        evidence = []
        status = "failed"
        if outcome.get("oom_killed"):
            reason = "oom_killed"
        elif reason:
            pass
        elif outcome["exit_code"] == 0:
            missing = [o for o in case.get("outputs", []) if not (Path(workdir) / o).is_file()]
            if missing:
                reason = "missing_declared_output"
                outcome["missing"] = missing
            else:
                status = "complete"
        elif outcome["exit_code"] in codes:
            status, reason = "rejected", f"diagnostic_exit_{outcome['exit_code']}"
        else:
            reason = f"exit_{outcome['exit_code']}"
        if status != "failed" or reason == "missing_declared_output":
            for output in case.get("outputs", []):
                path = Path(workdir) / output
                if path.is_file():
                    evidence.append({"path": str(path.relative_to(self.root)), "sha256": sha256_file(path)})
        if status == "complete" and case.get("produces_checkpoint"):
            spec = case["produces_checkpoint"]
            path = Path(workdir) / spec["path"]
            try:
                digest = checkpoint_tree_digest(path)
            except StudyError:
                status, reason = "failed", "missing_declared_checkpoint"
            else:
                self.registry.register(spec["name"], {"path": str(path.relative_to(self.root)), "case": case["id"],
                                                      "attempt": attempt["attempt"], **digest})
        attempt.update(status=status, reason=reason, exit_code=outcome.get("exit_code"),
                       oom_killed=bool(outcome.get("oom_killed")), evidence=evidence,
                       finished_at=utc_iso(self.ex.now()), elapsed_seconds=outcome.get("elapsed_seconds"))
        for extra in ("missing", "container_id"):
            if extra in outcome:
                attempt[extra] = outcome[extra]
        record["attempts"][-1] = attempt
        record["status"] = status
        atomic_write_json(self.progress.attempt_dir(case["id"], attempt["attempt"]) / "attempt.json", attempt)
        self.progress.save(record, self.ex.now())
        append_event(self.root, {"event": "attempt_finished", "case": case["id"], "attempt": attempt["attempt"],
                                 "status": status, "reason": reason, "exit_code": outcome.get("exit_code")})
        return status

    def _supervise(self, case, name, workdir, started):
        """Poll the container until it exits or a limit stops it. Evidence is always preserved."""
        guard = self.guard
        poll = self.limits["poll_seconds"]
        while True:
            state = docker_state(self.ex, name)
            if state is None:
                return {"exit_code": None, "reason": "container_missing", "elapsed_seconds": self.ex.now() - started}
            elapsed = self.ex.now() - started
            if not state.get("Running"):
                return {"exit_code": state.get("ExitCode"), "oom_killed": bool(state.get("OOMKilled")),
                        "elapsed_seconds": elapsed}
            free_bytes, free_inodes = self.ex.disk_free(workdir)
            study_bytes = self.ex.tree_bytes(self.root / STUDY_DIR)
            reason = guard(elapsed, free_bytes, free_inodes, study_bytes, case["wall_seconds"],
                           self.limits["min_free_disk_gib"] * 2**30, self.limits["min_free_inodes"],
                           self.limits["max_study_gib"] * 2**30)
            scope = "case"
            if reason == "case_size_limit":
                reason, scope = "study_size_limit", "study"
            elif reason in ("filesystem_free_bytes", "filesystem_free_inodes"):
                scope = "study"
            elif reason is None and self.consumed() >= self.limits["job_budget_seconds"]:
                reason, scope = "job_wall_limit", "study"
            elif reason is None and self.solver_consumed(elapsed) >= self.limits["solver_budget_seconds"]:
                reason, scope = "solver_budget", "study"
            if reason:
                self.beat(solver_elapsed=elapsed, status=MONITORING, stopping=reason, current_case=case["id"])
                self.ex.run(["docker", "stop", "--time", "30", name], timeout=60)
                final = docker_state(self.ex, name) or {}
                return {"exit_code": final.get("ExitCode"), "oom_killed": bool(final.get("OOMKilled")),
                        "reason": reason if reason != "wall_clock_limit" else "case_wall_limit",
                        "scope": scope, "elapsed_seconds": self.ex.now() - started}
            self.beat(solver_elapsed=elapsed, status=MONITORING, current_case=case["id"], current_container=name)
            self.ex.sleep(poll)

    def _start_container(self, case, attempt_number, workdir, attempt_dir):
        name = container_name(self.prefix, self.label, case["id"], attempt_number)
        if case["kind"] == "stage":
            env = stage_environment(self._base_env(), self.manifest, self.memory_cap_gib, case, name)
            result = self.ex.run(["bash", "./launch.sh", case["stage"]], cwd=str(workdir), env=env, timeout=300)
            atomic_write_text(attempt_dir / "launch.log", result.stdout + result.stderr)
            if result.returncode != 0:
                return name, None, f"launch_failed_exit_{result.returncode}"
            id_file = Path(workdir) / "logs" / "container.id"
            container_id = id_file.read_text().strip() if id_file.is_file() else None
            return name, container_id or name, None
        else:
            image = self.manifest["image"]["tag"]
            gid = self.ex.run(["docker", "run", "--rm", image, "getent", "group", "dafoamuser"], timeout=120)
            fields = gid.stdout.strip().split(":")
            if gid.returncode != 0 or len(fields) < 3 or not fields[2].isdigit():
                return name, None, "image_group_unresolved"
            uid_gid = f"{os.getuid()}:{os.getgid()}" if hasattr(os, "getuid") else "1000:1000"
            values = {"seed_state": self.seed_state or "", "seed_record": str(workdir / SEED_RECORD_REMOTE),
                      "case_id": case["id"], "attempt": attempt_number,
                      "checkpoint_dir": str(self._checkpoint_dir(case) or "")}
            argv = substitute(case["argv"], values)
            command = command_docker_argv(self.manifest, self.memory_cap_gib, case, name, workdir, fields[2], uid_gid, argv)
            result = self.ex.run(command, timeout=300)
            atomic_write_text(attempt_dir / "launch.log", result.stdout + result.stderr)
            if result.returncode != 0:
                return name, None, f"launch_failed_exit_{result.returncode}"
            return name, result.stdout.strip().splitlines()[-1] if result.stdout.strip() else name, None

    BASE_ENV_KEYS = ("PATH", "HOME", "USER", "LOGNAME", "LANG", "LC_ALL", "XDG_RUNTIME_DIR",
                     "DBUS_SESSION_BUS_ADDRESS", "DOCKER_HOST", "DOCKER_CONFIG")

    def _base_env(self):
        """Allow-listed host environment: a stray exported solver variable must never leak into a study."""
        return {k: os.environ[k] for k in self.BASE_ENV_KEYS if k in os.environ}

    def _checkpoint_dir(self, case):
        name = case.get("checkpoint")
        if name is None:
            return None
        if self.manifest["checkpoints"][name]["source"] == "registry_seed":
            if not self.seed_state or not Path(self.seed_state).is_dir():
                raise StudyError(f"Seed checkpoint {name!r} is not present on this host ({self.seed_state})", EXIT_REFUSED)
            return Path(self.seed_state)
        return self.registry.resolve(name, self.root)

    def run_attempt(self, case, record):
        cid = case["id"]
        if self.consumed() >= self.limits["job_budget_seconds"]:
            self.resource_reason = "job_wall_limit"
            return "failed"
        if self.solver_consumed() >= self.limits["solver_budget_seconds"]:
            self.resource_reason = "solver_budget"
            return "failed"
        # A checkpoint that is unknown or changed since it was registered refuses the case before any state changes.
        checkpoint = self._checkpoint_dir(case)
        number = len(record["attempts"]) + 1
        attempt_dir = self.progress.attempt_dir(cid, number)
        workdir = self.root / STUDY_DIR / "work" / f"{cid}-a{number}"
        attempt = {"attempt": number, "status": "running", "started_at": utc_iso(self.ex.now()),
                   "workdir": str(workdir.relative_to(self.root)), "diagnostic_cap": bool(case.get("diagnostic_cap")),
                   "iteration_cap": case.get("iteration_cap"), "input_hash": self.hashes[cid],
                   "solver_consumed_before": self.solver_consumed(),
                   "container_name": container_name(self.prefix, self.label, cid, number)}
        record["attempts"].append(attempt)
        record["status"] = "running"
        attempt_dir.mkdir(parents=True, exist_ok=True)
        self.progress.save(record, self.ex.now())
        append_event(self.root, {"event": "attempt_started", "case": cid, "attempt": number})
        started = self.ex.now()
        try:
            materialize_workdir(self.root, workdir)
            values = {"seed_state": self.seed_state or "", "seed_record": str(workdir / SEED_RECORD_REMOTE),
                      "case_id": cid, "attempt": number, "checkpoint_dir": str(checkpoint or "")}
            attempt["checkpoint"] = {"name": case.get("checkpoint"), "path": str(checkpoint) if checkpoint else None}
            for index, command in enumerate(case.get("prepare", [])):
                env = self._base_env()
                env["PYTHONPATH"] = "post"
                done = self.ex.run(substitute(command, values), cwd=str(workdir), env=env, timeout=1800)
                atomic_write_text(attempt_dir / f"prepare-{index}.log", done.stdout + done.stderr)
                if done.returncode != 0:
                    return self._finalize_outcome(case, record, attempt, {
                        "exit_code": done.returncode, "reason": f"prepare_{index}_failed",
                        "elapsed_seconds": self.ex.now() - started}, workdir)
            if case.get("solver") and case.get("iteration_cap"):
                try:
                    module = _load_module(workdir / "post" / "primal_stopping.py",
                                          f"study_primal_stopping_{cid}_{number}")
                    old, new = module.set_control_end_time(workdir / "system" / "controlDict", case["iteration_cap"])
                except (ValueError, OSError, ImportError, AttributeError) as exc:
                    return self._finalize_outcome(case, record, attempt, {
                        "exit_code": None, "reason": "iteration_cap_not_applied", "error": str(exc),
                        "elapsed_seconds": self.ex.now() - started}, workdir)
                attempt["iteration_cap_change"] = {"from": old, "to": new}
            # Persist the deterministic identity before launching. A disconnect may
            # happen after Docker starts but before the launch command returns.
            self.progress.save(record, self.ex.now())
            self.beat(status=MONITORING, current_case=cid, current_attempt=number,
                      current_container=attempt["container_name"])
            name, container_id, error = self._start_container(case, number, workdir, attempt_dir)
            attempt["container_name"] = name
            attempt["container_id"] = container_id
            self.progress.save(record, self.ex.now())
            if not container_id:
                return self._finalize_outcome(case, record, attempt, {
                    "exit_code": None, "reason": error, "elapsed_seconds": self.ex.now() - started}, workdir)
            outcome = self._supervise(case, name, workdir, started)
        except StudyError as exc:
            if isinstance(exc, DockerStateUnknown):
                raise  # An unknown live-container state cannot justify a retry.
            outcome = {"exit_code": None, "reason": f"refused:{exc.__class__.__name__}",
                       "elapsed_seconds": self.ex.now() - started, "error": str(exc)}
            attempt["error"] = str(exc)
        self.solver_this_run += outcome.get("elapsed_seconds") or 0.0
        if attempt.get("container_name"):
            tail = self.ex.run(["docker", "logs", "--tail", "400", attempt["container_name"]], timeout=60)
            if tail.returncode == 0:
                atomic_write_text(attempt_dir / "container_tail.log", tail.stdout + tail.stderr)

        if outcome.get("scope") == "study":
            self.resource_reason = outcome["reason"]
        if outcome.get("oom_killed"):
            self.oom = True
        return self._finalize_outcome(case, record, attempt, outcome, workdir)

    def recover_running(self, case, record):
        """A previous driver died mid-attempt: adopt a finished container, refuse a live one, never rerun blindly."""
        attempt = record["attempts"][-1]
        name = attempt.get("container_name")
        state = docker_state(self.ex, name) if name else None
        workdir = self.root / attempt["workdir"]
        if state and state.get("Running"):
            raise StudyError(f"Container {name} of case {case['id']} is still running; refusing a duplicate", EXIT_REFUSED)
        # Heartbeats already charged part of this attempt. Conservatively charge
        # the remaining wall time, including the interval without a driver, so a
        # crash cannot reset the budget. Older records charge the whole interval.
        elapsed = max(0.0, self.ex.now() - datetime.fromisoformat(attempt["started_at"]).timestamp())
        accounted = max(0.0, self.base_solver - attempt.get("solver_consumed_before", self.base_solver))
        self.solver_this_run += max(0.0, elapsed - accounted)
        if state:
            outcome = {"exit_code": state.get("ExitCode"), "oom_killed": bool(state.get("OOMKilled")),
                       "elapsed_seconds": elapsed}
            if outcome["oom_killed"]:
                self.oom = True
        else:
            outcome = {"exit_code": None, "reason": "driver_interrupted_no_container", "elapsed_seconds": elapsed}
        status = self._finalize_outcome(case, record, attempt, outcome, workdir)
        append_event(self.root, {"event": "attempt_recovered", "case": case["id"], "status": status})
        return status

    def stop_condition(self, case, status):
        for cond in self.manifest["stop_conditions"]:
            if status not in cond["status_in"]:
                continue
            if cond.get("case") == case["id"] or cond.get("phase") == case["phase"]:
                return cond["id"]
        return None

    def run(self):
        plan = self.reconcile()
        self.beat(status=MONITORING, started_run_at=utc_iso(self.run_start), reason=None, resumed=self.resume)
        for case, action in plan:
            if self.consumed() >= self.limits["job_budget_seconds"]:
                self.resource_reason = "job_wall_limit"
                break
            if action == "skip":
                continue
            if action == "exhausted":
                self.stopped_by = f"attempts_exhausted:{case['id']}"
                break
            record = self.progress.read(case["id"]) or self.progress.create(case, self.hashes[case["id"]], self.ex.now())
            if action == "recover":
                status = self.recover_running(case, record)
                record = self.progress.read(case["id"])
                if status == "failed" and not self.oom and not self.resource_reason \
                        and len(record["attempts"]) < case["max_attempts"]:
                    status = self.run_attempt(case, record)
            else:
                status = self.run_attempt(case, record)
            while status == "failed" and not self.resource_reason and not self.oom:
                record = self.progress.read(case["id"])
                if len(record["attempts"]) >= case["max_attempts"]:
                    break
                status = self.run_attempt(case, record)
            self.beat(status=MONITORING)
            if self.resource_reason or self.oom:
                break
            stop = self.stop_condition(case, status)
            if stop:
                self.stopped_by = f"stop_condition:{stop}"
                break
            if status == "failed":
                self.stopped_by = f"attempts_exhausted:{case['id']}"
                break
        return self.finish()

    def finish(self):
        statuses = self.progress.statuses(self.manifest)
        attempts = {c["id"]: (self.progress.read(c["id"]) or {}).get("attempts", []) for c in self.manifest["cases"]}
        last_reason = next((a[-1].get("reason") for cid, a in attempts.items()
                            if a and statuses[cid] == "failed"), None)
        summary = {"cases": statuses, "stopped_by": self.stopped_by, "last_failure_reason": last_reason}
        if self.resource_reason or last_reason in ("case_wall_limit",):
            code, state = EXIT_RESOURCE, RESOURCE_STOPPED
            summary["reason"] = self.resource_reason or last_reason
        elif self.oom or last_reason == "oom_killed":
            code, state = EXIT_OOM, FINISHED
            summary["reason"] = "oom_killed"
        elif "failed" in statuses.values():
            code, state = EXIT_FAILED, FINISHED
            summary["reason"] = last_reason or "case_failed"
        elif "rejected" in statuses.values():
            code, state = EXIT_DIAGNOSTIC, FINISHED
            summary["reason"] = "completed_diagnostic_rejection"
        elif all(s == "complete" for s in statuses.values()):
            code, state = EXIT_OK, FINISHED
            summary["reason"] = "all_cases_complete"
        else:
            code, state = EXIT_FAILED, FINISHED
            summary["reason"] = "incomplete_without_stop_condition"
        self.monitor.finish(code, status=state, oom_killed=code == EXIT_OOM, consumed_seconds=round(self.consumed(), 1),
                            solver_consumed_seconds=round(self.solver_consumed(), 1), counts=self.counts(),
                            current_case=None, current_container=None, summary=summary, **{"reason": summary["reason"]})
        append_event(self.root, {"event": "study_finished", "exit_code": code, "summary": summary})
        try:
            Lease(self.runs_root, self.ex).release(self.label, reason=f"study finished exit {code}")
        except StudyError:
            pass
        return code


# ------------------------------------------------------ evidence (read-only)

def list_evidence(root, manifest, max_file=COLLECT_MAX_FILE_BYTES, max_total=COLLECT_MAX_TOTAL_BYTES):
    """Compact files eligible for collection; read-only. Oversized or non-evidence files are listed as skipped."""
    root = Path(root)
    eligible, skipped, total = [], [], 0

    def consider(path, case=None, attempt=None, kind="file", tail_lines=None, cap=max_file):
        nonlocal total
        relative = str(path.relative_to(root))
        if not path.is_file() or not relative.lower().endswith(EVIDENCE_EXTENSIONS):
            return
        if root.resolve() not in path.resolve().parents:        # a symlink must not lead out of the study
            skipped.append({"path": relative, "bytes": 0, "reason": "outside_study"})
            return
        size = path.stat().st_size
        effective = min(size, tail_lines * 400) if kind == "tail" else size
        if (kind == "file" and size > min(cap, max_file)) or total + effective > max_total:
            skipped.append({"path": relative, "bytes": size, "reason": "over_size_cap"})
            return
        total += effective
        entry = {"path": relative, "bytes": size, "case": case, "attempt": attempt, "mode": kind}
        if kind == "file":
            entry["sha256"] = sha256_file(path)
        else:
            entry["tail_lines"] = tail_lines
        eligible.append(entry)

    for name in (MONITOR_RELATIVE_PATH, RESOURCES_PATH, EVENTS_PATH, LAUNCH_MARKER, SNAPSHOT_MANIFEST,
                 PAYLOAD_SHA, SEED_RECORD_REMOTE, f"{STUDY_DIR}/checkpoint_registry.json"):
        consider(root / name)
    progress = Progress(root)
    for case in manifest["cases"]:
        record = progress.read(case["id"])
        consider(progress.status_path(case["id"]), case["id"])
        if record is None:
            continue
        for attempt in record["attempts"]:
            adir = progress.attempt_dir(case["id"], attempt["attempt"])
            if adir.is_dir():
                for child in sorted(adir.iterdir()):
                    consider(child, case["id"], attempt["attempt"], "file")
            workdir = root / attempt["workdir"]
            for spec in manifest["evidence_outputs"]:
                for match in sorted(workdir.glob(spec["path"])) if workdir.is_dir() else []:
                    if spec["kind"] == "log_tail":
                        consider(match, case["id"], attempt["attempt"], "tail", spec["tail_lines"])
                    else:
                        consider(match, case["id"], attempt["attempt"], "file", cap=spec["max_bytes"])
    return {"eligible": eligible, "skipped": skipped, "total_bytes": total}


def read_tail(root, path, lines):
    root = Path(root).resolve()
    target = (root / path).resolve()
    if root not in target.parents or not str(path).lower().endswith(EVIDENCE_EXTENSIONS):
        raise StudyError("Refusing to read outside the study or a non-evidence file", EXIT_REFUSED)
    with open(target, "rb") as stream:
        stream.seek(0, os.SEEK_END)
        size = stream.tell()
        stream.seek(max(0, size - lines * 400))
        text = stream.read().decode("utf-8", "replace")
    tail = "\n".join(text.splitlines()[-lines:]) + "\n"
    return {"path": path, "text": tail, "sha256": sha256_bytes(tail.encode())}


# ------------------------------------------------------------ remote commands

def _manifest_on_host(root, study, seed_records):
    root = Path(root)
    files, snapshot = snapshot_hash_map(root)
    registry = read_json(root / "migration" / "hosts.json")
    manifest = load_manifest(root / study)
    validate_manifest(manifest, root, registry, source_files=files, seed_records=seed_records, study_path=study)
    return manifest, files, snapshot, registry


def _seed_record_map(root, study):
    """On the host the seed record is the copy pushed to logs/seed_checkpoint_record.json."""
    return {load_manifest(Path(root) / study)["seed"]["checkpoint"]: Path(root) / SEED_RECORD_REMOTE}


def _parse_seed_records(items):
    return {item.split("=", 1)[0]: Path(item.split("=", 1)[1]) for item in items or []}


def cmd_start(args, ex, out):
    root = Path(args.root)
    manifest, files, snapshot, registry = _manifest_on_host(root, args.study, _seed_record_map(root, args.study))
    if manifest["role"] in DRY_RUN_ONLY_ROLES:
        raise StudyError(f"Role {manifest['role']!r} is dry-run only", EXIT_REFUSED)
    verify = verify_source(root, args.expect_tree_sha256, args.expect_payload_sha256)
    memory = derive_memory_cap_gib(manifest, args.memory_cap_gib)
    expected_image = read_json(root / registry["image_id_record"])["image"]["Id"]
    preflight = host_preflight(ex, root, manifest, memory, registry["container_prefix"], expected_image)
    if args.resume:
        pass
    elif (root / LAUNCH_MARKER).exists():
        raise StudyError("A driver was already started in this snapshot; use --resume-record to resume", EXIT_REFUSED)
    lease = Lease(args.runs_root, ex).read()
    if not lease or lease.get("partial") or lease.get("label") != args.label:
        raise StudyError("The solver lease is not held by this launch", EXIT_REFUSED, {"holder": lease})
    if not preflight["passed"]:
        raise StudyError("Host preflight failed: " + ", ".join(preflight["failed"]), EXIT_REFUSED,
                         {"preflight": preflight})
    resources = {"schema_version": 1, "label": args.label, "study": args.study, "role": manifest["role"],
                 "ranks": manifest["resources"]["ranks"], "cpu_binding": {"mpi_bind_to_cores": True, "omp_threads": 1,
                                                                          "blas_threads": 1,
                                                                          "physical_cores": preflight["checks"]["physical_cores"]["physical_cores"]},
                 "memory_cap_gib": memory, "swap": "disabled (container swap limit equals memory limit)",
                 "shm_gib": manifest["resources"]["shm_gib"],
                 "host_memory": preflight["checks"]["available_ram"], "host_swap_total_gib":
                     preflight["checks"]["memory_cap"]["host_swap_total_gib"],
                 "disk": {"min_free_gib": manifest["resources"]["min_free_disk_gib"],
                          "min_free_inodes": manifest["resources"]["min_free_inodes"],
                          "max_study_gib": manifest["resources"]["max_study_gib"],
                          "free_at_start": preflight["checks"]["free_disk"], "inodes": preflight["checks"]["free_inodes"]},
                 "budget": {"job_budget_seconds": manifest["resources"]["job_budget_seconds"],
                            "solver_budget_seconds": manifest["resources"]["solver_budget_seconds"],
                            "overhead_seconds": manifest["resources"]["overhead_seconds"],
                            "declared_case_wall_total_seconds": solver_wall_total(manifest)},
                 "preflight": preflight, "source": verify, "seed_state": args.seed_state,
                 "per_solve_cap": manifest["per_solve_cap"]}
    resume_entry = {"at": utc_iso(ex.now()), "resume": bool(args.resume)}
    atomic_write_json(root / RESOURCES_PATH, resources)
    unit = f"dafoam-topology-study-{re.sub('[^a-z0-9-]', '-', args.label.lower())}-{utc_iso(ex.now())[:19].replace(':', '').replace('-', '')}"
    previous = read_monitor(root) if args.resume else None
    if previous and previous.get("status") not in TERMINAL_STATES:
        state = unit_state(ex, previous.get("unit", "")) if previous.get("unit") else "inactive"
        if state != "inactive":
            raise StudyError(f"Driver unit is {state}; refusing to start a second driver", EXIT_REFUSED)
    monitor = Monitor(root, ex, args.label, files[args.study], unit=unit,
                      base={k: previous[k] for k in ("started_at", "consumed_seconds", "solver_consumed_seconds")
                            if previous and k in previous})
    monitor.update(status=STARTING, exit_code=None, oom_killed=False, reason=None, resumes=(
        (previous or {}).get("resumes", []) + [resume_entry] if args.resume else []))
    marker = {"label": args.label, "study": args.study, "unit": unit, "started_at": utc_iso(ex.now()),
              "resume": bool(args.resume), "tree_sha256": verify["tree_sha256"]}
    if args.resume:
        atomic_write_json(root / LAUNCH_MARKER, {**marker, "history": True})
    else:
        try:
            create_exclusive_json(root / LAUNCH_MARKER, marker)
        except FileExistsError:
            raise StudyError("A driver was already started in this snapshot", EXIT_REFUSED)
    python3 = ex.which("python3") or "python3"
    driver = [python3, str(root / "migration/topology/study.py"), "run", "--root", str(root), "--study", args.study,
              "--label", args.label, "--runs-root", args.runs_root, "--memory-cap-gib", str(memory), "--unit", unit]
    if args.seed_state:
        driver += ["--seed-state", args.seed_state]
    if args.resume:
        driver.append("--resume")
    stop = [python3, str(root / "migration/topology/study.py"), "unit-stop", "--root", str(root), "--label", args.label]
    command = ["systemd-run", "--user", "--unit", unit, f"--property=ExecStopPost={shlex.join(stop)}",
               f"--property=WorkingDirectory={root}", *driver]
    started = ex.run(command, timeout=60)
    if started.returncode != 0:
        monitor.finish(EXIT_FAILED, reason="driver_start_failed", error=(started.stderr or started.stdout)[-300:])
        Lease(args.runs_root, ex).release(args.label, "driver failed to start")
        raise StudyError("systemd-run failed; nothing was started: " + (started.stderr or "")[-200:], EXIT_FAILED)
    Lease(args.runs_root, ex).update(args.label, phase="running", unit=unit, remote_directory=str(root))
    append_event(root, {"event": "driver_started", "unit": unit, "resume": bool(args.resume)})
    out.update({"started": True, "unit": unit, "monitor": MONITOR_RELATIVE_PATH, "resources": resources,
                "unit_state": unit_state(ex, unit)})
    return 0


def cmd_run(args, ex, out):
    import fcntl
    root = Path(args.root)
    manifest, files, snapshot, registry = _manifest_on_host(root, args.study, _seed_record_map(root, args.study))
    verify_source(root)
    lock = open(root / DRIVER_LOCK, "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        lock.close()
        raise StudyError("Another driver holds this study's lock", EXIT_REFUSED)
    try:
        return _run_locked(args, ex, out, root, manifest, registry)
    finally:
        lock.close()


def _run_locked(args, ex, out, root, manifest, registry):
    driver = StudyDriver(ex, root, manifest, args.study, args.label, args.runs_root, args.memory_cap_gib,
                         args.seed_state, resume=args.resume, prefix=registry["container_prefix"], unit=args.unit)
    try:
        code = driver.run()
    except Exception as exc:
        # Whatever stops the driver, the runner must never keep polling a nonterminal monitor.
        refused = isinstance(exc, StudyError)
        reason = f"refused:{exc}" if refused else f"driver_internal_error:{type(exc).__name__}"
        exit_code = exc.code if refused and exc.code in (EXIT_FAILED, EXIT_REFUSED) else EXIT_FAILED
        driver.monitor.finish(exit_code, reason=reason, error=f"{type(exc).__name__}: {exc}")
        append_event(root, {"event": "driver_halted", "reason": reason, "error": str(exc)})
        try:
            Lease(args.runs_root, ex).update(args.label, phase="halted")
        except StudyError:
            pass
        if refused:
            raise
        raise StudyError(f"Driver internal error: {type(exc).__name__}: {exc}", EXIT_FAILED)
    out.update({"exit_code": code})
    return code


def cmd_unit_stop(args, ex, out):
    """ExecStopPost of the driver unit: stop the live container, mark a nonterminal monitor terminal."""
    root = Path(args.root)
    monitor = read_monitor(root)
    if monitor is None:
        out.update({"changed": False})
        return 0
    name = monitor.get("current_container")
    if name:
        ex.run(["docker", "stop", "--time", "30", name], timeout=60)
    if monitor.get("status") in TERMINAL_STATES:
        if name:
            monitor["current_container"] = None
            atomic_write_json(root / MONITOR_RELATIVE_PATH, monitor)
        out.update({"changed": bool(name)})
        return 0  # Preserve the original failure, after stopping its container.
    state = Monitor(root, ex, monitor["label"], monitor["study_sha256"], unit=monitor.get("unit"), base=monitor)
    state.finish(EXIT_UNIT_STOPPED, reason="driver_unit_stopped", current_case=None, current_container=None)
    append_event(root, {"event": "unit_stopped", "container": name})
    out.update({"changed": True})
    return 0


def cmd_status(args, ex, out):
    root = Path(args.root)
    monitor = read_monitor(root)
    unit = unit_state(ex, monitor["unit"]) if monitor and monitor.get("unit") else ("unknown" if monitor else "inactive")
    now = ex.now()
    age = heartbeat_age(monitor, now)
    ps = ex.run(["docker", "ps", "--format", "{{.Names}}"], timeout=30)
    out.update({"monitor": monitor, "unit_state": unit, "heartbeat_age_seconds": age,
                "launch_marker": (root / LAUNCH_MARKER).is_file(),
                "classification": classify_run(monitor, unit, age, Lease.DRIVER_STALE_SECONDS),
                "running_containers": ps.stdout.split() if ps.returncode == 0 else None,
                "source_snapshot": (root / SNAPSHOT_MANIFEST).is_file()})
    return 0


def agent_main(argv, executor=None):
    """Entry used both by ``python3 study.py ...`` and by in-process tests. Returns (exit_code, payload)."""
    ex = executor or SystemExecutor()
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    def add(name, **kwargs):
        p = sub.add_parser(name)
        for flag, spec in kwargs.items():
            p.add_argument("--" + flag.replace("_", "-"), **spec)
        return p

    req = {"required": True}
    add("validate", root=req, study=req, seed_record={"action": "append", "default": []})
    add("lease-scan", runs_root=req)
    add("lease-acquire", runs_root=req, label=req, study_sha256=req, remote_directory=req, host=req)
    add("lease-release", runs_root=req, label=req)
    add("verify-source", root=req, expect_tree_sha256={"default": None}, expect_payload_sha256={"default": None})
    for name in ("start", "run"):
        add(name, root=req, study=req, label=req, runs_root=req, memory_cap_gib={"type": int, "required": True},
            seed_state={"default": None}, resume={"action": "store_true"}, unit={"default": None},
            expect_tree_sha256={"default": None}, expect_payload_sha256={"default": None})
    add("status", root=req, label={"default": None})
    add("unit-stop", root=req, label=req)
    add("list-evidence", root=req, study=req)
    add("read-tail", root=req, path=req, lines={"type": int, "default": 200})
    args = parser.parse_args(argv)
    out = {"command": args.command}
    code = 0
    try:
        if args.command == "validate":
            root = Path(args.root)
            files, snapshot = snapshot_hash_map(root) if (root / SNAPSHOT_MANIFEST).is_file() else (None, None)
            registry = read_json(root / "migration/hosts.json")
            manifest = load_manifest(root / args.study)
            validate_manifest(manifest, root, registry, source_files=files,
                              seed_records=_parse_seed_records(args.seed_record), study_path=args.study)
            out.update({"valid": True, "cases": len(manifest["cases"]), "role": manifest["role"]})
        elif args.command == "lease-scan":
            out.update(Lease(args.runs_root, ex).scan())
        elif args.command == "lease-acquire":
            lease, reclaimed = Lease(args.runs_root, ex).acquire(args.label, args.study_sha256, args.remote_directory,
                                                                 args.host)
            out.update({"lease": lease, "reclaimed": reclaimed})
        elif args.command == "lease-release":
            out.update(Lease(args.runs_root, ex).release(args.label))
        elif args.command == "verify-source":
            out.update(verify_source(args.root, args.expect_tree_sha256, args.expect_payload_sha256))
        elif args.command == "start":
            code = cmd_start(args, ex, out)
        elif args.command == "run":
            code = cmd_run(args, ex, out)
        elif args.command == "status":
            code = cmd_status(args, ex, out)
        elif args.command == "unit-stop":
            code = cmd_unit_stop(args, ex, out)
        elif args.command == "list-evidence":
            root = Path(args.root)
            manifest = load_manifest(root / args.study)
            out.update(list_evidence(root, manifest))
        elif args.command == "read-tail":
            out.update(read_tail(args.root, args.path, args.lines))
    except StudyError as exc:
        out.update({"error": str(exc), "error_class": exc.__class__.__name__, "details": exc.details})
        code = exc.code
    return code, out


def main():
    code, payload = agent_main(sys.argv[1:])
    print(json.dumps(payload, sort_keys=True))
    return code


if __name__ == "__main__":
    sys.exit(main())
