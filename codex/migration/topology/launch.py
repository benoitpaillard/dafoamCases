"""Workstation side of the bounded topology study launcher.

The sequence for a fresh launch is (every arrow persists the local record first):

    validate + pin hashes (local, no mutation) -> launch intent record (exclusive)
    -> host selection -> cross-host lease scan + acquire -> immutable snapshot push
    -> remote verification -> state `launching` -> idempotent remote `start` -> confirmation.

A disconnect after `launching` leaves the record `uncertain`; `--resume-record` reconciles it against the
host (never relaunching a driver whose unit is alive) and `--collect` reads compact evidence without writing to
the host. Hosts, ssh arguments and image/seed identity come from migration/solver_hosts.py and hosts.json.
"""

from __future__ import annotations

import fcntl
import json
import os
import shlex
import shutil
import subprocess
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

from . import study as S

ROOT = Path(__file__).resolve().parents[2]
EXIT_UNCERTAIN = 7
EXIT_NO_HOST = 4
LAUNCH_STATES = ("intent", "host_selected", "lease_held", "snapshot_pushed", "launching", "confirmed",
                 "failed_before_launch", "failed_to_start", "launched_unconfirmed", "uncertain")
STUDY_AGENT = "migration/topology/study.py"


class TransportError(Exception):
    """ssh/scp failed or timed out: the remote outcome is unknown."""


class RemoteError(Exception):
    def __init__(self, returncode, payload):
        super().__init__(payload.get("error") or f"remote command exited {returncode}")
        self.returncode, self.payload = returncode, payload


class Refused(S.StudyError):
    pass


class SshTransport:
    """Runs the study agent on one registered host over ssh (BatchMode, bounded timeouts)."""

    def __init__(self, host_key, ssh_args, runner=subprocess.run, connect_timeout=20):
        self.host_key, self.ssh_args, self.runner = host_key, list(ssh_args), runner
        self.options, self.target = self.ssh_args[:-1], self.ssh_args[-1]
        self.connect_timeout = connect_timeout
        self.source = Path(S.__file__).read_text()

    def _ssh(self, command, input_text=None, timeout=120):
        argv = ["ssh", "-o", "BatchMode=yes", "-o", f"ConnectTimeout={self.connect_timeout}", *self.options,
                self.target, command]
        try:
            done = self.runner(argv, input=input_text, capture_output=True, text=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            raise TransportError(f"ssh to {self.host_key} timed out after {timeout}s")
        except OSError as exc:
            raise TransportError(f"ssh could not run: {exc}")
        if done.returncode == 255:
            raise TransportError(f"ssh to {self.host_key} failed: {(done.stderr or '').strip()[-200:]}")
        return done

    def agent(self, args, timeout=120):
        """Run one agent subcommand; return (exit_code, parsed JSON payload)."""
        done = self._ssh("python3 - " + " ".join(shlex.quote(str(a)) for a in args), self.source, timeout)
        lines = [line for line in (done.stdout or "").splitlines() if line.strip()]
        try:
            payload = json.loads(lines[-1])
        except (IndexError, ValueError):
            raise TransportError(f"unparseable agent output from {self.host_key}: {(done.stderr or '')[-200:]}")
        return done.returncode, payload

    def put(self, local, remote, timeout=300):
        argv = ["scp", "-q", "-o", "BatchMode=yes", *self.options, str(local), f"{self.target}:{remote}"]
        try:
            done = self.runner(argv, capture_output=True, text=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            raise TransportError("scp put timed out")
        if done.returncode != 0:
            raise TransportError(f"scp put failed: {(done.stderr or '')[-200:]}")

    def get(self, remote, local, timeout=300):
        argv = ["scp", "-q", "-o", "BatchMode=yes", *self.options, f"{self.target}:{remote}", str(local)]
        try:
            done = self.runner(argv, capture_output=True, text=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            raise TransportError("scp get timed out")
        if done.returncode != 0:
            raise TransportError(f"scp get failed: {(done.stderr or '')[-200:]}")

    def monitor_commands(self, remote_dir):
        ssh = " ".join(["ssh", *self.options, self.target])
        return [f"{ssh} 'cat {remote_dir}/{S.MONITOR_RELATIVE_PATH}'",
                f"{ssh} 'tail -n 40 {remote_dir}/{S.EVENTS_PATH}'"]


def call(transport, args, ok=(0,), timeout=120):
    code, payload = transport.agent(args, timeout=timeout)
    if code not in ok:
        raise RemoteError(code, payload)
    return payload


class GitSnapshotter:
    """The existing checksummed snapshot machinery of migration/push_source_snapshot.py."""

    def __init__(self):
        from migration import push_source_snapshot
        self.mod = push_source_snapshot

    def manifest(self, root, **extra):
        return self.mod.build_manifest(self.mod.snapshot_files(root), root=root, **extra)

    def push(self, host_name, ssh_options, remote_dir, manifest, manifest_path, root):
        saved = list(self.mod.SSH_OPTIONS)
        self.mod.SSH_OPTIONS[:] = ssh_options
        try:
            return self.mod.push(host_name, remote_dir, manifest, manifest_path, root)
        finally:
            self.mod.SSH_OPTIONS[:] = saved


def default_selector(registry, manifest, host=None, allow_shared=False, prefer=None):
    from migration import solver_hosts
    res = manifest["resources"]
    seed = manifest["seed"]["checkpoint"]
    probes = solver_hosts.probe_all(registry, [host] if host else None, seed)
    disk = res["min_free_disk_gib"] if res["min_free_disk_gib"] > registry["defaults"]["min_free_disk_gib"] else None
    choice, verdicts = solver_hosts.select(registry, probes, int(res["ranks"]), float(res["min_available_ram_gib"]),
                                           disk, seed, allow_shared, prefer)
    return choice, verdicts


def default_transport(registry):
    from migration import solver_hosts

    def factory(host_key):
        return SshTransport(host_key, solver_hosts.ssh_args(registry, host_key))
    return factory


def git_immutable_clean(root):
    """reference/analytic_cad and handoff/ must be the committed bytes (as launch_remote_continuation.sh requires)."""
    done = subprocess.run(["git", "status", "--porcelain", "--", "reference/analytic_cad", "handoff"], cwd=root,
                          capture_output=True, text=True)
    return done.returncode == 0 and not done.stdout.strip()


def runs_root_of(registry, host):
    return registry["hosts"][host].get("runs_root", registry["defaults"]["runs_root"])


class Launcher:
    def __init__(self, root=ROOT, registry=None, *, selector=None, transport_factory=None, snapshotter=None,
                 immutable_check=None, clock=time.time, host=None, allow_shared=False, prefer=None,
                 ignore_unreachable=(), log=print):
        self.root = Path(root)
        self.registry = registry if registry is not None else json.loads((self.root / "migration/hosts.json").read_text())
        self.selector = selector
        self.transport_factory = transport_factory or default_transport(self.registry)
        self.snapshotter = snapshotter
        self.immutable_check = immutable_check or (lambda root: git_immutable_clean(root))
        self.clock, self.log = clock, log
        self.host, self.allow_shared, self.prefer = host, allow_shared, prefer
        self.ignore_unreachable = tuple(ignore_unreachable)
        self.agent_source = Path(S.__file__).read_text()
        self.agent_sha256 = S.sha256_bytes(self.agent_source.encode())

    # ------------------------------------------------------------ preparation
    def study_relative(self, study):
        path = Path(study)
        path = path if path.is_absolute() else self.root / path
        try:
            relative = path.resolve().relative_to(self.root.resolve())
        except ValueError:
            raise Refused(f"Study manifest must be inside {self.root}", 2)
        if str(relative).startswith(("logs/", "stages/")):
            raise Refused("Study manifest must be a versioned, snapshot-visible file, not under logs/ or stages/", 2)
        return str(relative)

    def snapshot_manifest(self, **extra):
        snapshotter = self.snapshotter or GitSnapshotter()
        self.snapshotter = snapshotter
        return snapshotter.manifest(self.root, **extra)

    def prepare(self, study):
        """Validate and pin everything locally. No external mutation."""
        relative = self.study_relative(study)
        study_path = self.root / relative
        if not study_path.is_file():
            raise Refused(f"Study manifest is missing: {relative}", 2)
        study_sha = S.sha256_file(study_path)
        manifest = S.load_manifest(study_path)
        snapshot = self.snapshot_manifest(remote_host="<pending>", remote_directory="<pending>",
                                          experiment=f"topology study {manifest.get('name')}", mesh_backend="snappy")
        files = {e["path"]: e["sha256"] for e in snapshot["files"]}
        total_bytes = sum(e["bytes"] for e in snapshot["files"])
        S.validate_manifest(manifest, self.root, self.registry, source_files=files, study_path=relative)
        if total_bytes > manifest["resources"]["max_snapshot_gib"] * 2**30:
            raise Refused(f"Source snapshot {total_bytes / 2**30:.2f} GiB exceeds max_snapshot_gib "
                          f"{manifest['resources']['max_snapshot_gib']}", 2)
        if files.get(STUDY_AGENT) != self.agent_sha256:
            raise Refused("migration/topology/study.py changed while preparing or is not in the snapshot; refusing "
                          "to run an agent that differs from the pinned source", 2)
        if files.get(relative) != study_sha:
            raise Refused("The study manifest changed while preparing the snapshot", 2)
        tree = S.tree_sha256(snapshot["files"])
        frozen = S.frozen_inputs(manifest, study_sha, tree)
        return {"relative": relative, "sha256": study_sha, "manifest": manifest, "snapshot": snapshot,
                "files": files, "bytes": total_bytes, "tree": tree, "frozen": frozen,
                "hashes": S.case_input_hashes(manifest, frozen)}

    def plan_record(self, ctx, label):
        manifest, res = ctx["manifest"], ctx["manifest"]["resources"]
        return {
            "schema_version": 1, "kind": "topology_study_launch", "label": label,
            "study": {"path": ctx["relative"], "sha256": ctx["sha256"], "name": manifest["name"],
                      "version": manifest["version"], "role": manifest["role"],
                      "declared_case_count": manifest["declared_case_count"],
                      "cases": [c["id"] for c in manifest["cases"]]},
            "frozen_inputs": {**ctx["frozen"], "agent_sha256": self.agent_sha256,
                              "snapshot_files": len(ctx["files"]), "snapshot_bytes": ctx["bytes"]},
            "case_input_hashes": ctx["hashes"],
            "monitor_relative_path": S.MONITOR_RELATIVE_PATH, "container_id": None,
            "container_note": "one driver unit runs the ordered cases; per-case container names are in the monitor",
            "resource_unit": None,
            "resource_limits": {
                "ranks": res["ranks"], "cpu_binding": {"mpi_bind_to_cores": True, "omp_threads": 1, "blas_threads": 1,
                                                       "ranks_must_not_exceed_physical_cores": True},
                "memory_cap_gib_max": res["memory_cap_gib"], "memory_cap_gib_min": res["min_memory_gib"],
                "memory_cap_gib_selected": None, "swap": "disabled (container swap limit == memory limit)",
                "shm_gib": res["shm_gib"], "min_available_ram_gib": res["min_available_ram_gib"],
                "min_free_disk_gib": res["min_free_disk_gib"], "min_free_inodes": res["min_free_inodes"],
                "max_study_gib": res["max_study_gib"], "max_snapshot_gib": res["max_snapshot_gib"],
                "job_budget_seconds": res["job_budget_seconds"],
                "solver_budget_seconds": res["solver_budget_seconds"], "overhead_seconds": res["overhead_seconds"],
                "declared_case_wall_total_seconds": S.solver_wall_total(manifest),
                "per_solve_cap": manifest["per_solve_cap"], "retries": manifest["retries"]},
            "timing_comparable": None, "shared_host_containers": [], "resumes": [], "dry_run": False,
        }

    # --------------------------------------------------------------- records
    def _write(self, record_path, record):
        record["updated_at"] = datetime.fromtimestamp(self.clock(), timezone.utc).isoformat()
        S.atomic_write_json(record_path, record)

    def _advance(self, record_path, record, state, **fields):
        assert state in LAUNCH_STATES, state
        record["launch_state"] = state
        record.setdefault("states", []).append({"state": state,
                                                "at": datetime.fromtimestamp(self.clock(), timezone.utc).isoformat()})
        record.update(fields)
        self._write(record_path, record)

    def record_path_for(self, record):
        path = Path(record)
        path = path if path.is_absolute() else self.root / path
        try:
            path.resolve().relative_to((self.root / "logs").resolve())
        except ValueError:
            raise Refused("The launch record must be under logs/", 2)
        return path

    # ---------------------------------------------------------------- dry run
    def dry_run(self, study, label, record, probe_hosts=False):
        ctx = self.prepare(study)
        if not self.immutable_check(self.root):
            raise Refused("reference/analytic_cad or handoff/ differs from the commit; refusing", 3)
        record_data = self.plan_record(ctx, label)
        record_data.update(dry_run=True, launch_state="dry_run", docker_started=False, remote_mutation=False)
        record_data["role_launchable"] = ctx["manifest"]["role"] not in S.DRY_RUN_ONLY_ROLES
        record_data["planned_sequence"] = [
            "write launch-intent record (exclusive)", "select host (solver_hosts probe/select)",
            "scan every registered host's solver lease; acquire on the selected host; re-scan for a race",
            "push immutable checksummed source snapshot to a fresh directory; copy seed record",
            "remote: validate manifest, verify snapshot tree/payload digests, host preflight (read-only)",
            "record state `launching`, then `study.py start` (idempotent marker, systemd-run driver unit)",
            "confirm monitor/unit, record `confirmed`, stop (the driver runs independently)"]
        record_data["cases_ordered"] = [
            {"id": c["id"], "phase": c["phase"], "kind": c["kind"], "solver": c["solver"],
             "iteration_cap": c.get("iteration_cap"), "diagnostic_cap": bool(c.get("diagnostic_cap")),
             "wall_seconds": c["wall_seconds"], "max_attempts": c["max_attempts"],
             "checkpoint": c.get("checkpoint"), "input_hash": ctx["hashes"][c["id"]]} for c in ctx["manifest"]["cases"]]
        if probe_hosts:
            _choice, summary = self._select(ctx["manifest"])
            record_data["host_selection_probe"] = summary
        path = self.record_path_for(record)
        dry_path = path.with_name(path.stem + "_dry_run.json")
        S.atomic_write_json(dry_path, record_data)
        return dry_path, record_data

    # ------------------------------------------------------------- host/lease
    def _select(self, manifest):
        selector = self.selector or (lambda registry, m: default_selector(registry, m, self.host, self.allow_shared,
                                                                          self.prefer))
        choice, verdicts = selector(self.registry, manifest)
        summary = {"choice": None if choice is None else {
            k: choice.get(k) for k in ("host", "runs_root", "memory_cap_gib", "seed_state", "physical_cores",
                                       "mem_available_gib", "load1", "shared_with", "timing_comparable")},
            "verdicts": {h: {"eligible": v["eligible"], "reasons": v["reasons"]} for h, v in verdicts.items()}}
        return choice, summary

    def _scan_other_leases(self, host):
        """Scan every other registered host. Unreachable hosts fail closed unless deliberately ignored.

        Returns (scan, ignored, rivals) where rivals are live/unknown leases of another launch.
        """
        scan, ignored, rivals = {}, [], []
        for other in self.registry["hosts"]:
            if other == host:
                continue
            try:
                payload = call(self.transport_factory(other),
                               ["lease-scan", "--runs-root", runs_root_of(self.registry, other)])
            except (TransportError, RemoteError) as exc:
                if other in self.ignore_unreachable:
                    ignored.append({"host": other, "error": str(exc)})
                    scan[other] = {"verdict": "ignored_unreachable"}
                    continue
                raise Refused(f"Cannot establish that host {other} runs no job of this case ({exc}); fail closed. "
                              f"Restore access or pass --ignore-unreachable-host {other} deliberately.", S.EXIT_REFUSED)
            lease = payload.get("lease") or {}
            scan[other] = {"verdict": payload["verdict"], "reason": payload["reason"], "holder": lease.get("label"),
                           "created_epoch": lease.get("created_epoch")}
            if payload["verdict"] in ("live", "unknown"):
                rivals.append({"host": other, **scan[other]})
        return scan, ignored, rivals

    def _acquire_lease(self, host, label, study_sha, remote_dir):
        scan, ignored, rivals = self._scan_other_leases(host)
        if rivals:
            raise Refused(f"Host {rivals[0]['host']} holds a solver lease ({rivals[0]['verdict']}: "
                          f"{rivals[0]['reason']}); one job of this case at a time across hosts.", S.EXIT_REFUSED,
                          {"scan": scan})
        transport = self.transport_factory(host)
        try:
            payload = call(transport, ["lease-acquire", "--runs-root", runs_root_of(self.registry, host),
                                       "--label", label, "--study-sha256", study_sha, "--remote-directory", remote_dir,
                                       "--host", host])
        except RemoteError as exc:
            raise Refused(str(exc), S.EXIT_REFUSED, exc.payload.get("details"))
        # Two launchers can race across hosts: re-scan; the earlier (created_epoch, label) lease wins.
        mine = (payload["lease"]["created_epoch"], label)
        try:
            scan, more_ignored, rivals = self._scan_other_leases(host)
        except Refused:
            self._release_lease(host, label, "cannot re-verify other hosts")
            raise
        ignored += more_ignored
        for rival in rivals:
            if (rival.get("created_epoch") or 0, rival.get("holder") or "") < mine:
                self._release_lease(host, label, "lost cross-host lease race")
                raise Refused(f"Lost the solver-lease race to {rival['holder']} on {rival['host']}", S.EXIT_REFUSED,
                              {"scan": scan})
        return payload, scan, ignored

    def _release_lease(self, host, label, why):
        try:
            return call(self.transport_factory(host), ["lease-release", "--runs-root", runs_root_of(self.registry, host),
                                                       "--label", label])
        except (TransportError, RemoteError) as exc:
            return {"released": False, "error": f"{why}: {exc}"}

    # ----------------------------------------------------------------- launch
    def launch(self, study, label, record):
        if not S.LABEL_RE.match(label):
            raise Refused("Label must be alphanumeric/underscore/dash.", 2)
        record_path = self.record_path_for(record)
        ctx = self.prepare(study)
        if ctx["manifest"]["role"] in S.DRY_RUN_ONLY_ROLES:
            raise Refused(f"Role {ctx['manifest']['role']!r} is dry-run only and cannot be launched", 2)
        if not self.immutable_check(self.root):
            raise Refused("reference/analytic_cad or handoff/ differs from the commit; refusing", 3)
        lock_path = self.root / "logs" / ".topology_study_launch.lock"
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        with open(lock_path, "w") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                raise Refused("Another topology study launch is in progress on this workstation", S.EXIT_REFUSED)
            return self._launch_locked(ctx, label, record_path)

    def _launch_locked(self, ctx, label, record_path):
        manifest = ctx["manifest"]
        data = self.plan_record(ctx, label)
        data.update(launch_state="intent", states=[], launch_intent={
            "created_at": datetime.fromtimestamp(self.clock(), timezone.utc).isoformat(),
            "pid": os.getpid(), "note": "written before any external mutation; an interrupted launch is `uncertain`"})
        data["states"].append({"state": "intent", "at": data["launch_intent"]["created_at"]})
        try:
            S.create_exclusive_json(record_path, data)
        except FileExistsError:
            raise Refused(f"{record_path} exists; choose a new label (use --resume-record to resume)", 3)
        host = None
        launching = False
        try:
            choice, summary = self._select(manifest)
            if choice is None:
                self._advance(record_path, data, "failed_before_launch", error="no eligible solver host",
                              host_selection=summary)
                raise Refused("No eligible solver host: " + "; ".join(
                    f"{h}: {'; '.join(v['reasons']) or 'eligible'}" for h, v in summary["verdicts"].items()), EXIT_NO_HOST)
            host = choice["host"]
            memory_cap = S.derive_memory_cap_gib(manifest, int(choice["memory_cap_gib"]))
            stamp = datetime.fromtimestamp(self.clock(), timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            remote_dir = f"{choice['runs_root']}/multi-element-topology-{label.replace('_', '-')}-{stamp}"
            data["resource_limits"]["memory_cap_gib_selected"] = memory_cap
            self._advance(record_path, data, "host_selected", remote_host=host, remote_directory=remote_dir,
                          host_selection=summary, timing_comparable=choice.get("timing_comparable"),
                          shared_host_containers=choice.get("shared_with", []), seed_state=choice.get("seed_state"))
            lease, scan, ignored = self._acquire_lease(host, label, ctx["sha256"], remote_dir)
            self._advance(record_path, data, "lease_held", lease={"host": host, "acquired": lease["lease"],
                                                                  "reclaimed_stale": lease.get("reclaimed"),
                                                                  "other_hosts": scan, "unreachable_ignored": ignored})
            transport = self.transport_factory(host)
            self._push(ctx, data, label, host, remote_dir, transport)
            self._advance(record_path, data, "snapshot_pushed")
            self._remote_verify(ctx, data, transport, remote_dir)
            self._advance(record_path, data, "launching")
            launching = True
            self._start_and_confirm(ctx, data, record_path, transport, host, remote_dir, memory_cap, resume=False)
            return 0
        except Refused as exc:
            if not launching and data.get("launch_state") not in ("failed_before_launch",):
                self._fail_before_launch(record_path, data, host, label, exc)
            raise
        except RemoteError as exc:
            if launching:
                released = self._release_lease(host, label, "remote start refused")
                self._advance(record_path, data, "failed_to_start", error=str(exc), remote_error=exc.payload,
                              lease_release=released)
                raise S.StudyError(f"Remote refused or failed to start the study: {exc}", S.EXIT_FAILED)
            self._fail_before_launch(record_path, data, host, label, exc)
            raise S.StudyError(f"Remote verification failed: {exc}", S.EXIT_REFUSED, exc.payload)
        except TransportError as exc:
            if launching:
                self._advance(record_path, data, "uncertain", error=str(exc),
                              reconcile="python3 migration/launch_topology_study.py --resume-record "
                                        f"{record_path.relative_to(self.root)} --study {ctx['relative']}")
                raise S.StudyError(f"Launch outcome unknown ({exc}). The record is `uncertain`; reconcile with "
                                   "--resume-record before any new launch.", EXIT_UNCERTAIN)
            self._fail_before_launch(record_path, data, host, label, exc)
            raise S.StudyError(f"Infrastructure failure before launch; nothing was started ({exc})", S.EXIT_REFUSED)

    def _fail_before_launch(self, record_path, data, host, label, exc):
        released = self._release_lease(host, label, "launch failed before start") if host else None
        self._advance(record_path, data, "failed_before_launch", error=str(exc),
                      failed_after_state=data["states"][-1]["state"] if data.get("states") else None,
                      lease_release=released, remote_data_preserved=bool(data.get("remote_directory")))

    def _push(self, ctx, data, label, host, remote_dir, transport):
        ssh_name = transport.target
        manifest = self.snapshot_manifest(remote_host=ssh_name, remote_directory=remote_dir,
                                          experiment=f"topology study {ctx['manifest']['name']} ({label})",
                                          mesh_backend="snappy")
        if S.tree_sha256(manifest["files"]) != ctx["tree"]:
            raise Refused("The source tree changed between validation and the snapshot; refusing to launch")
        manifest_path = self.root / "logs" / f"{label}_source_snapshot.json"
        manifest_path.parent.mkdir(parents=True, exist_ok=True)
        S.atomic_write_json(manifest_path, manifest)
        try:
            push = self.snapshotter.push(ssh_name, transport.options, remote_dir, manifest, manifest_path, self.root)
        except subprocess.CalledProcessError as exc:
            raise TransportError(f"snapshot push failed: {(exc.stderr or '')[-200:]}")
        except (RuntimeError, ValueError) as exc:
            raise Refused(f"snapshot push refused: {exc}")
        if push["remote_files_verified"] != len(manifest["files"]):
            raise Refused("Remote verification count does not match the local snapshot manifest")
        seed = ctx["manifest"]["checkpoints"][ctx["manifest"]["seed"]["checkpoint"]]
        transport.put(self.root / seed["record"], f"{remote_dir}/{S.SEED_RECORD_REMOTE}")
        data["snapshot"] = {"payload_sha256": push["payload_sha256"], "remote_files_verified": push["remote_files_verified"],
                            "manifest": str(manifest_path.relative_to(self.root)),
                            "manifest_sha256": S.sha256_file(manifest_path), "tree_sha256": ctx["tree"],
                            "source_commit": manifest.get("source_commit"),
                            "includes_uncommitted_changes": manifest.get("includes_uncommitted_changes")}

    def _remote_verify(self, ctx, data, transport, remote_dir):
        seed_name = ctx["manifest"]["seed"]["checkpoint"]
        call(transport, ["validate", "--root", remote_dir, "--study", ctx["relative"],
                         "--seed-record", f"{seed_name}={remote_dir}/{S.SEED_RECORD_REMOTE}"])
        verified = call(transport, ["verify-source", "--root", remote_dir, "--expect-tree-sha256", ctx["tree"],
                                    "--expect-payload-sha256", data["snapshot"]["payload_sha256"]])
        data["snapshot"]["remote_verified"] = {"files": verified["files"], "tree_sha256": verified["tree_sha256"]}

    def _start_args(self, ctx, data, label, remote_dir, memory_cap, resume):
        args = ["start", "--root", remote_dir, "--study", ctx["relative"], "--label", label,
                "--runs-root", runs_root_of(self.registry, data["remote_host"]), "--memory-cap-gib", str(memory_cap),
                "--expect-tree-sha256", ctx["tree"], "--expect-payload-sha256", data["snapshot"]["payload_sha256"]]
        if data.get("seed_state"):
            args += ["--seed-state", data["seed_state"]]
        if resume:
            args.append("--resume")
        return args

    def _start_and_confirm(self, ctx, data, record_path, transport, host, remote_dir, memory_cap, resume):
        started = call(transport, self._start_args(ctx, data, data["label"], remote_dir, memory_cap, resume), timeout=180)
        data["resource_unit"] = started["unit"]
        data["resource_limits"]["resolved_at_start"] = started["resources"]
        self._advance(record_path, data, "launched_unconfirmed", resource_unit=started["unit"])
        try:
            status = call(transport, ["status", "--root", remote_dir, "--label", data["label"]])
        except (TransportError, RemoteError) as exc:
            self._advance(record_path, data, "uncertain", error=f"confirmation failed: {exc}",
                          reconcile="python3 migration/launch_topology_study.py --resume-record "
                                    f"{record_path.relative_to(self.root)} --study {ctx['relative']}")
            raise S.StudyError(f"Driver started but confirmation failed ({exc}); record is `uncertain`", EXIT_UNCERTAIN)
        monitor = status["monitor"] or {}
        if monitor.get("label") != data["label"] or monitor.get("case_dir") != remote_dir \
                or status["classification"] not in ("starting", "running", "terminal"):
            self._advance(record_path, data, "uncertain", error="monitor did not confirm the launch", confirmation=status)
            raise S.StudyError("The monitor does not match this launch; record is `uncertain`", EXIT_UNCERTAIN)
        self._advance(record_path, data, "confirmed", status_at_confirmation=status["unit_state"],
                      confirmation={"classification": status["classification"], "monitor_status": monitor.get("status"),
                                    "unit": started["unit"]},
                      monitor_commands=transport.monitor_commands(remote_dir),
                      collect_command="python3 migration/launch_topology_study.py --collect "
                                      f"{record_path.relative_to(self.root)}")
        self.log(f"Launched {data['label']} on {host}: unit {started['unit']}. Record: "
                 f"{record_path.relative_to(self.root)}. Stop here; the driver runs independently.")

    # ----------------------------------------------------------------- resume
    def resume(self, record, study):
        record_path = self.record_path_for(record)
        data = json.loads(record_path.read_text())
        if data.get("kind") != "topology_study_launch" or data.get("dry_run"):
            raise Refused("Not a topology study launch record (dry-run records cannot be resumed)", 2)
        relative = self.study_relative(study)
        study_sha = S.sha256_file(self.root / relative)
        if study_sha != data["study"]["sha256"] or relative != data["study"]["path"]:
            raise Refused("The study manifest differs from the one recorded at launch; a resume must use the same "
                          "frozen study", S.EXIT_REFUSED)
        manifest = S.load_manifest(self.root / relative)
        recorded = data["frozen_inputs"]
        if (manifest["policy"]["sha256"], manifest["image"]["id"], manifest["recipe"]["sha256"] if manifest["recipe"] else None,
                manifest["checkpoints"][manifest["seed"]["checkpoint"]]["record_sha256"]) != (
                recorded["policy_sha256"], recorded["image_id"], recorded["recipe_sha256"], recorded["seed_record_sha256"]):
            raise Refused("Frozen policy/image/seed/recipe hashes differ from the recorded launch", S.EXIT_REFUSED)
        # The remote snapshot is immutable and is verified there; the working tree may have moved on since launch.
        ctx = {"relative": relative, "sha256": study_sha, "manifest": manifest,
               "tree": data["snapshot"]["tree_sha256"] if "snapshot" in data else None}
        if "snapshot" not in data or "remote_host" not in data:
            raise Refused("This launch never pushed a snapshot: nothing was started. Launch afresh with a new label.",
                          S.EXIT_REFUSED)
        host, remote_dir, label = data["remote_host"], data["remote_directory"], data["label"]
        lock_path = self.root / "logs" / ".topology_study_launch.lock"
        with open(lock_path, "w") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                raise Refused("Another topology study launch is in progress on this workstation", S.EXIT_REFUSED)
            return self._resume_locked(ctx, data, record_path, host, remote_dir, label)

    def _resume_locked(self, ctx, data, record_path, host, remote_dir, label):
        transport = self.transport_factory(host)
        prior = data.get("launch_state")
        entry = {"at": datetime.fromtimestamp(self.clock(), timezone.utc).isoformat(), "prior_state": prior,
                 "state": "intent"}
        data.setdefault("resumes", []).append(entry)
        self._write(record_path, data)          # intent first: a crash here is visible, never duplicated
        try:
            status = call(transport, ["status", "--root", remote_dir, "--label", label])
            kind = status["classification"]
            entry["classification"] = kind
            monitor = status["monitor"] or {}
            if kind in ("running", "starting"):
                if prior != "confirmed":
                    # Reconcile: the driver is alive, so the original launch did happen. Adopt, never relaunch.
                    entry["state"] = "adopted"
                    self._advance(record_path, data, "confirmed", resource_unit=monitor.get("unit"),
                                  status_at_confirmation=status["unit_state"],
                                  confirmation={"classification": kind, "monitor_status": monitor.get("status"),
                                                "unit": monitor.get("unit"), "reconciled": True},
                                  monitor_commands=transport.monitor_commands(remote_dir))
                    return 0
                entry["state"] = "refused_still_running"
                self._write(record_path, data)
                raise Refused("The study driver is still running; nothing to resume (no duplicate launched)", S.EXIT_REFUSED)
            if kind == "terminal":
                entry["state"] = "already_terminal"
                complete = monitor.get("exit_code") in (0, 4) and monitor.get("oom_killed") is False
                self._advance(record_path, data, "confirmed", resource_unit=monitor.get("unit"),
                              confirmation={"classification": "terminal", "monitor_status": monitor.get("status"),
                                            "exit_code": monitor.get("exit_code"), "reconciled": True})
                if complete:
                    return 0
                if monitor.get("exit_code") not in (5, 124, 137, 143):
                    raise Refused("Terminal monitor state is not resumable", S.EXIT_REFUSED)
                entry["state"] = "intent"
            elif kind == "unknown" or (kind == "absent" and status["launch_marker"]):
                entry["state"] = "refused_unknown"
                self._write(record_path, data)
                raise Refused("The remote driver state cannot be established; fail closed (inspect the host)", S.EXIT_REFUSED)
            call(transport, ["verify-source", "--root", remote_dir, "--expect-tree-sha256", data["snapshot"]["tree_sha256"],
                             "--expect-payload-sha256", data["snapshot"]["payload_sha256"]])
            lease, scan, ignored = self._acquire_lease(host, label, ctx["sha256"], remote_dir)
            data["lease"] = {"host": host, "acquired": lease["lease"], "reclaimed_stale": lease.get("reclaimed"),
                             "other_hosts": scan, "unreachable_ignored": ignored}
            memory_cap = data["resource_limits"].get("memory_cap_gib_selected") or ctx["manifest"]["resources"]["min_memory_gib"]
            fresh = not status["launch_marker"]
            entry["state"] = "launching"
            self._advance(record_path, data, "launching")
            self._start_and_confirm(ctx, data, record_path, transport, host, remote_dir, memory_cap, resume=not fresh)
            entry["state"] = "relaunched" if not fresh else "started_after_uncertain"
            self._write(record_path, data)
            return 0
        except RemoteError as exc:
            entry.update(state="remote_refused", error=str(exc))
            self._write(record_path, data)
            raise S.StudyError(f"Remote refused the resume: {exc}", S.EXIT_REFUSED, exc.payload)
        except TransportError as exc:
            entry.update(state="transport_failure", error=str(exc))
            self._write(record_path, data)
            raise S.StudyError(f"Infrastructure failure while reconciling ({exc}); state unchanged on the host",
                               S.EXIT_REFUSED)

    # ---------------------------------------------------------------- collect
    def collect(self, record, destination=None):
        """Read-only: status, evidence listing and file/tail reads only. Verifies every copied hash."""
        record_path = self.record_path_for(record)
        data = json.loads(record_path.read_text())
        if data.get("kind") != "topology_study_launch" or "remote_host" not in data:
            raise Refused("Not a launched topology study record", 2)
        label, remote_dir = data["label"], data["remote_directory"]
        if destination is None:
            stamp = datetime.fromtimestamp(self.clock(), timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            destination = self.root / "logs/analysis/adaptive_topology" / label / "collected" / stamp
        destination = Path(destination)
        if destination.exists() and any(destination.iterdir()):
            raise Refused(f"Collection directory is not empty: {destination}", S.EXIT_REFUSED)
        transport = self.transport_factory(data["remote_host"])
        try:
            status = call(transport, ["status", "--root", remote_dir, "--label", label])
            listing = call(transport, ["list-evidence", "--root", remote_dir, "--study", data["study"]["path"]])
        except RemoteError as exc:
            raise S.StudyError(f"Remote refused to list evidence: {exc}", S.EXIT_REFUSED, exc.payload)
        except TransportError as exc:
            raise S.StudyError(f"Cannot reach the host to collect ({exc}); nothing changed", S.EXIT_REFUSED)
        if (status.get("monitor") or {}).get("label") not in (None, label):
            raise Refused("Remote monitor belongs to another study", S.EXIT_REFUSED)
        destination.mkdir(parents=True, exist_ok=True)
        collected, failures = [], []
        for item in listing["eligible"]:
            target = destination / item["path"]
            target.parent.mkdir(parents=True, exist_ok=True)
            try:
                if item["mode"] == "file":
                    with tempfile.TemporaryDirectory(dir=destination) as scratch:
                        tmp = Path(scratch) / "payload"
                        transport.get(f"{remote_dir}/{item['path']}", tmp)
                        digest = S.sha256_file(tmp)
                        if digest != item["sha256"]:
                            failures.append({"path": item["path"], "reason": "sha256_mismatch_after_copy",
                                             "listed": item["sha256"], "copied": digest})
                            continue
                        shutil.move(str(tmp), target)
                    collected.append({"path": item["path"], "sha256": digest, "bytes": item["bytes"], "mode": "file",
                                      "case": item.get("case"), "attempt": item.get("attempt")})
                else:
                    tail = call(transport, ["read-tail", "--root", remote_dir, "--path", item["path"],
                                            "--lines", str(item["tail_lines"])])
                    if S.sha256_bytes(tail["text"].encode()) != tail["sha256"]:
                        failures.append({"path": item["path"], "reason": "tail_sha256_mismatch"})
                        continue
                    target.write_text(tail["text"])
                    collected.append({"path": item["path"], "sha256": tail["sha256"], "mode": "tail",
                                      "tail_lines": item["tail_lines"], "source_bytes": item["bytes"],
                                      "case": item.get("case"), "attempt": item.get("attempt")})
            except (TransportError, RemoteError) as exc:
                failures.append({"path": item["path"], "reason": str(exc)})
        monitor = status.get("monitor") or {}
        summary = {"schema_version": 1, "label": label, "remote_host": data["remote_host"], "remote_directory": remote_dir,
                   "study": data["study"], "collected_at": datetime.fromtimestamp(self.clock(), timezone.utc).isoformat(),
                   "monitor": monitor, "classification": status["classification"],
                   "terminal": status["classification"] == "terminal",
                   "files": collected, "skipped_over_cap": listing["skipped"], "failures": failures,
                   "read_only": True, "large_fields_remote": "restart meshes/fields stay on the host",
                   "complete": status["classification"] == "terminal" and not failures}
        S.atomic_write_json(destination / "collection.json", summary)
        return destination, summary
