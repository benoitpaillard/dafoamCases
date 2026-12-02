#!/usr/bin/env python3
"""Study launcher regression tests: manifest contract, resume integrity, leases, resource and infrastructure failures.

Everything external is a double: ssh/scp (FakeTransport runs the real agent code in-process against a temporary
"remote" filesystem), Docker, systemd, free RAM/disk/inodes and the clock. No CFD, mesh, SSH or live job is touched.
"""
import contextlib
import copy
import hashlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from migration.topology import launch as L  # noqa: E402
from migration.topology import study as S  # noqa: E402

CLI_SPEC = importlib.util.spec_from_file_location("launch_topology_study_cli", ROOT / "migration/launch_topology_study.py")
CLI = importlib.util.module_from_spec(CLI_SPEC)
CLI_SPEC.loader.exec_module(CLI)
RUNNER_SPEC = importlib.util.spec_from_file_location("adaptive_runner_for_study_tests", ROOT / "tasks/adaptive_topology/runner.py")
runner = importlib.util.module_from_spec(RUNNER_SPEC)
RUNNER_SPEC.loader.exec_module(runner)

REAL_RUN = subprocess.run
IMAGE_ID = "sha256:" + "ab" * 32
IMAGE_TAG = "img:tag"
SEED = "seedA"
SEED_RECORD = "logs/analysis/seedA/restart_checkpoint.json"


def sha(data):
    return hashlib.sha256(data if isinstance(data, bytes) else data.encode()).hexdigest()


def write(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


# ------------------------------------------------------------------ doubles

class HostSim:
    """One solver host's executor: Docker, systemd, /proc, disk and clock are scripted."""

    def __init__(self, name, runs_root):
        self.name, self.runs_root = name, Path(runs_root)
        self.time = 1_700_000_000.0
        self.containers = {}
        self.units = {}
        self.outcomes = {}
        self.calls = []
        self.docker_runs = []
        self.mem_available_gib, self.swap_gib = 100.0, 0.0
        self.free_bytes, self.free_inodes, self.cores = 500 * 2**30, 10**7, 32
        self.study_bytes = 1000
        self.missing_tools = set()
        self.image_id = IMAGE_ID
        self.systemd_run_rc = 0
        self.systemctl_down = False
        self.prepare_rc = 0
        self.disk_after_polls = None   # (polls, free_bytes, free_inodes)
        self.polls = 0
        self.foreign_containers = []

    # clock
    def now(self):
        return self.time

    def sleep(self, seconds):
        self.time += seconds

    def hostname(self):
        return self.name

    def pid(self):
        return 4242

    def which(self, name):
        return None if name in self.missing_tools else f"/usr/bin/{name}"

    def disk_free(self, path):
        if self.disk_after_polls and self.polls >= self.disk_after_polls[0]:
            return self.disk_after_polls[1], self.disk_after_polls[2]
        return self.free_bytes, self.free_inodes

    def tree_bytes(self, path):
        return self.study_bytes

    def read_text(self, path):
        if path == "/proc/meminfo":
            return (f"MemTotal: {int(self.mem_available_gib * 2**20 * 1.2)} kB\n"
                    f"MemAvailable: {int(self.mem_available_gib * 2**20)} kB\n"
                    f"SwapTotal: {int(self.swap_gib * 2**20)} kB\n")
        raise OSError(path)

    # containers
    def _create(self, name, workdir, argv_env):
        cid = Path(workdir).name
        case_id, _, attempt = cid.rpartition("-a")
        queue = self.outcomes.get(case_id, [])
        spec = dict(queue.pop(0)) if queue else {}
        spec.setdefault("exit", 0)
        spec.setdefault("polls", 2)
        spec.setdefault("writes", {f"results/{case_id}.json": json.dumps({"case": case_id}),
                                   **({"checkpoints/mesh1/points": "x" * 40} if case_id == "c_mesh" else {})}
                        if spec["exit"] in (0, 4) else {})
        self.containers[name] = {"spec": spec, "polls_left": spec["polls"], "workdir": str(workdir), "running": True,
                                 "state": {"Id": "id-" + name, "Running": True, "ExitCode": 0, "OOMKilled": False},
                                 "env": argv_env}
        return "id-" + name

    def _poll(self, name):
        box = self.containers.get(name)
        if box is None:
            return None
        self.polls += 1
        if box["running"] and not box["spec"].get("hang"):
            box["polls_left"] -= 1
            if box["polls_left"] <= 0:
                for rel, text in box["spec"]["writes"].items():
                    write(Path(box["workdir"]) / rel, text)
                box["running"] = False
                box["state"].update(Running=False, ExitCode=137 if box["spec"].get("oom") else box["spec"]["exit"],
                                    OOMKilled=bool(box["spec"].get("oom")))
        return dict(box["state"])

    def run(self, argv, *, input=None, timeout=None, env=None, cwd=None):
        self.calls.append(list(argv))
        S_ = S.Result
        head = argv[0]
        if head == "docker":
            if self.missing_tools.__contains__("docker-daemon"):
                return S_(1, "", "daemon down")
            sub = argv[1]
            if sub == "image":
                return S_(0, self.image_id + "\n") if self.image_id else S_(1, "", "no such image")
            if sub == "ps":
                names = [n for n, b in self.containers.items() if b["running"]] + self.foreign_containers
                return S_(0, "\n".join(names) + "\n")
            if sub == "inspect":
                state = self._poll(argv[-1])
                return S_(0, json.dumps(state)) if state else S_(1, "", "No such object")
            if sub == "stop":
                box = self.containers.get(argv[-1])
                if box:
                    box["running"] = False
                    box["state"].update(Running=False, ExitCode=143)
                return S_(0)
            if sub == "logs":
                return S_(0, f"log of {argv[-1]}\n")
            if sub == "run" and "--rm" in argv:
                return S_(0, "dafoamuser:x:1234:\n")
            if sub == "run" and "-d" in argv:
                name = argv[argv.index("--name") + 1]
                volume = argv[argv.index("--volume") + 1].split(":")[0]
                options = {k: argv[argv.index(k) + 1] for k in ("--memory", "--memory-swap", "--shm-size")}
                envs = dict(a.split("=", 1) for i, a in enumerate(argv) if i and argv[i - 1] == "--env")
                self.docker_runs.append({"name": name, "options": options, "env": envs, "argv": list(argv)})
                return S_(0, self._create(name, volume, envs) + "\n")
        if head == "bash" and argv[1] == "./launch.sh":
            name = env["DAFOAM_CONTAINER_NAME"]
            cid = self._create(name, cwd, dict(env))
            write(Path(cwd) / "logs/container.id", cid + "\n")
            self.docker_runs.append({"name": name, "options": {}, "env": dict(env), "argv": list(argv), "stage": argv[2]})
            return S_(0, f"Started {argv[2]}\n")
        if head == "systemd-run":
            if self.systemd_run_rc:
                return S_(self.systemd_run_rc, "", "Failed to connect to bus")
            unit = argv[argv.index("--unit") + 1]
            self.units[unit] = "active"
            return S_(0, f"Running as unit: {unit}.service\n")
        if head == "systemctl":
            if argv[2] == "show-environment":
                return S_(1 if self.systemctl_down else 0)
            if self.systemctl_down:
                return S_(1, "", "Failed to connect to bus")
            state = self.units.get(argv[-1], "inactive")
            return S_(0 if state == "active" else 3, state + "\n")
        if head == "lscpu":
            return S_(0, "# Core,Socket\n" + "\n".join(f"{c},0" for c in range(self.cores)) + "\n")
        if head in ("python3", "bash"):
            return S_(self.prepare_rc, "prepared\n")
        return S_(127, "", f"unscripted {argv[:2]}")


class FakeTransport:
    """Runs the real agent in-process on the host double. Failures are injected per subcommand."""

    def __init__(self, host, sim):
        self.host_key, self.sim = host, sim
        self.options, self.target = [], host
        self.calls = []
        self.fail_before, self.fail_after = {}, {}
        self.get_corrupt = set()

    def agent(self, args, timeout=120):
        sub = args[0]
        self.calls.append(list(args))
        if sub in self.fail_before:
            raise L.TransportError(f"ssh to {self.host_key} lost before {sub}")
        code, payload = S.agent_main([str(a) for a in args], executor=self.sim)
        payload = json.loads(json.dumps(payload))
        if sub in self.fail_after:
            raise L.TransportError(f"ssh to {self.host_key} lost after {sub} ran")
        return code, payload

    def put(self, local, remote, timeout=300):
        if "put" in self.fail_before:
            raise L.TransportError("scp put failed")
        Path(remote).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(local, remote)

    def get(self, remote, local, timeout=300):
        shutil.copy(remote, local)
        if remote in self.get_corrupt or any(remote.endswith(c) for c in self.get_corrupt):
            Path(local).write_text("corrupted in transit")

    def monitor_commands(self, remote_dir):
        return [f"ssh {self.target} 'cat {remote_dir}/{S.MONITOR_RELATIVE_PATH}'"]


class FakeSnapshotter:
    def __init__(self):
        self.pushes = []
        self.fail = None

    def manifest(self, root, **extra):
        files = []
        for path in sorted(Path(root).rglob("*")):
            rel = str(path.relative_to(root))
            if not path.is_file() or rel.startswith(("logs/", ".git")) or "__pycache__" in rel:
                continue
            files.append({"path": rel, "bytes": path.stat().st_size, "sha256": S.sha256_file(path)})
        return {"created_at": "2026-10-10T00:00:00+00:00", "source_commit": "deadbeef",
                "includes_uncommitted_changes": False, **extra, "files": files}

    def push(self, host_name, ssh_options, remote_dir, manifest, manifest_path, root):
        if self.fail:
            raise self.fail
        remote = Path(remote_dir)
        if remote.exists():
            raise RuntimeError("Remote directory already exists; use a fresh snapshot")
        for entry in manifest["files"]:
            target = remote / entry["path"]
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(Path(root) / entry["path"], target)
        (remote / "logs").mkdir(parents=True, exist_ok=True)
        shutil.copy(manifest_path, remote / S.SNAPSHOT_MANIFEST)
        payload = sha(S.canonical_json(manifest["files"]))
        (remote / S.PAYLOAD_SHA).write_text(payload + "\n")
        self.pushes.append(remote_dir)
        return {"payload_sha256": payload, "remote_files_verified": len(manifest["files"])}


# ---------------------------------------------------------------- fixtures

def make_policy():
    return {"numerics": {"production_iteration_cap": {"value": 4000}, "diagnostic_iteration_cap": {"value": 8000}},
            "resources": {"mpi_ranks_requested": {"value": 16}, "memory_cap_max_gib": {"value": 48},
                          "swap_enabled": {"value": False}, "shared_memory_gib": {"value": 8},
                          "min_free_disk_gib": {"value": 20}, "min_free_inodes": {"value": 100000},
                          "max_snapshot_gib": {"value": 20}}}


def base_study(root):
    root = Path(root)
    wall = lambda s: s
    cases = [
        {"id": "c_base", "phase": "p1", "kind": "command", "argv": ["python3", "run_case.py", "{case_id}"],
         "solver": True, "iteration_cap": 4000, "wall_seconds": 600, "max_attempts": 2,
         "outputs": ["results/c_base.json"], "diagnostic_exit_codes": [4]},
        {"id": "c_mesh", "phase": "p1", "kind": "command", "argv": ["python3", "run_mesh.py"], "solver": False,
         "wall_seconds": 300, "max_attempts": 1, "outputs": [],
         "produces_checkpoint": {"name": "mesh1", "path": "checkpoints/mesh1"}},
        {"id": "c_use", "phase": "p2", "kind": "stage", "stage": "primal", "solver": True, "iteration_cap": 4000,
         "wall_seconds": 900, "max_attempts": 2, "checkpoint": "mesh1", "depends_on": ["c_mesh"],
         "prepare": [["python3", "post/prepare.py", "--state-dir", "{checkpoint_dir}"]],
         "env": {"PRIMAL_STOP_POLICY": "residual"}, "outputs": ["results/c_use.json"]},
        {"id": "c_diag", "phase": "p2", "kind": "command", "argv": ["python3", "run_diag.py"], "solver": True,
         "iteration_cap": 8000, "diagnostic_cap": True, "wall_seconds": 1200, "max_attempts": 1,
         "outputs": ["results/c_diag.json"]},
    ]
    return {
        "schema_version": 1, "name": "unit-study", "version": "1.0.0", "role": "derivatives",
        "declared_case_count": 4, "limits": {"max_cases": 8},
        "policy": {"path": "studies/adaptive_topology/policy_frozen.json",
                   "sha256": S.sha256_file(root / "studies/adaptive_topology/policy_frozen.json")},
        "image": {"tag": IMAGE_TAG, "id": IMAGE_ID},
        "seed": {"checkpoint": SEED},
        "checkpoints": {SEED: {"source": "registry_seed", "record": SEED_RECORD,
                               "record_sha256": S.sha256_file(root / SEED_RECORD)},
                        "mesh1": {"source": "produced", "produced_by": "c_mesh"}},
        "recipe": None,
        "pinned_files": {"launch.sh": S.sha256_file(root / "launch.sh")},
        "resources": {"ranks": 16, "mpi_bind_to_cores": True, "omp_threads": 1, "memory_cap_gib": 48,
                      "min_memory_gib": 16, "min_available_ram_gib": 32, "swap": False, "shm_gib": 8,
                      "min_free_disk_gib": 20, "min_free_inodes": 100000, "max_snapshot_gib": 20,
                      "max_study_gib": 20, "job_budget_seconds": 7200, "solver_budget_seconds": 6000,
                      "overhead_seconds": 600, "poll_seconds": 30},
        "retries": {"max_attempts_per_case": 3}, "per_solve_cap": {"production": 4000, "diagnostic": 8000},
        "stop_conditions": [{"id": "stop-if-base-rejected", "case": "c_base", "status_in": ["rejected"],
                             "action": "stop"}],
        "phases": [{"name": "p1", "cases": ["c_base", "c_mesh"]}, {"name": "p2", "cases": ["c_use", "c_diag"]}],
        "cases": cases,
        "evidence_outputs": [{"path": "results/*.json", "kind": "json", "max_bytes": 100000},
                             {"path": "logs/pipeline.log", "kind": "log_tail", "max_bytes": 100000, "tail_lines": 50}],
    }


class Env:
    HOSTS = ("jony3", "jony4", "jony1")

    def __init__(self, tmp):
        self.tmp = Path(tmp)
        self.root = self.tmp / "local"
        self.remote = self.tmp / "remote"
        self.sims = {h: HostSim(h, self.remote / h / "runs") for h in self.HOSTS}
        self.transports = {h: FakeTransport(h, self.sims[h]) for h in self.HOSTS}
        self.snapshotter = FakeSnapshotter()
        self.immutable_ok = True
        self.write_repo()
        self.study_path = "studies/adaptive_topology/unit.json"
        self.write_study(base_study(self.root))
        self.selected = "jony3"
        self.selector_calls = []

    def write_repo(self):
        root = self.root
        registry = {"schema_version": 1, "reference_host": "jony3", "image": IMAGE_TAG,
                    "image_id_record": "handoff/environment.json", "container_prefix": "dafoam-two-element",
                    "defaults": {"runs_root": str(self.remote / "default"), "min_free_disk_gib": 32,
                                 "min_free_inodes": 200000, "memory_cap_max_gib": 48,
                                 "memory_cap_fraction_of_available": 0.75, "memory_cap_min_gib": 16},
                    "seeds": {SEED: {"record": SEED_RECORD, "portable_subdir": "seeds/seedA/case_state"}},
                    "hosts": {h: {"ssh_target": h, "ssh_options": [], "physical_cores": 32,
                                  "runs_root": str(self.remote / h / "runs")} for h in self.HOSTS}}
        write(root / "migration/hosts.json", json.dumps(registry))
        write(root / "handoff/environment.json", json.dumps({"image": {"Id": IMAGE_ID}}))
        write(root / "studies/adaptive_topology/policy_frozen.json", json.dumps(make_policy()))
        write(root / SEED_RECORD, json.dumps({"mesh_digest": "abc", "validated_cl": 3.39}))
        write(root / "launch.sh", "#!/usr/bin/env bash\n")
        write(root / "reference/analytic_cad/x.json", "{}")
        (root / "system").mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / "system/controlDict", root / "system/controlDict")
        for name in ("migration/topology/study.py", "migration/watch_run_resources.py", "post/primal_stopping.py"):
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(ROOT / name, root / name)
        write(root / "post/prepare.py", "print('prepare')\n")

    def write_study(self, manifest):
        write(self.root / self.study_path, json.dumps(manifest, indent=1))
        self.manifest = manifest

    def selector(self, registry, manifest):
        self.selector_calls.append(manifest["name"])
        host = self.selected
        if host is None:
            return None, {h: {"eligible": False, "reasons": ["image missing"]} for h in self.HOSTS}
        runs = registry["hosts"][host]["runs_root"]
        choice = {"host": host, "runs_root": runs, "memory_cap_gib": 48, "seed_state": f"{runs}/seeds/seedA/case_state",
                  "physical_cores": 32, "mem_available_gib": 100.0, "load1": 0.1, "shared_with": [],
                  "timing_comparable": host == "jony3"}
        return choice, {h: {"eligible": h == host, "reasons": []} for h in self.HOSTS}

    def launcher(self, **kw):
        defaults = dict(selector=self.selector, transport_factory=lambda h: self.transports[h],
                        snapshotter=self.snapshotter, immutable_check=lambda r: self.immutable_ok,
                        clock=lambda: self.sims[self.selected or "jony3"].time, log=lambda *a: None)
        defaults.update(kw)
        return L.Launcher(self.root, **defaults)

    def record_path(self, label):
        return self.root / "logs" / f"remote_{label}.json"

    def launch(self, label="lab1", **kw):
        return self.launcher(**kw).launch(self.study_path, label, f"logs/remote_{label}.json")

    def load_record(self, label="lab1"):
        return json.loads(self.record_path(label).read_text())

    def run_driver(self, label="lab1", resume=False, finish_unit=True):
        record = self.load_record(label)
        host = record["remote_host"]
        sim = self.sims[host]
        args = ["run", "--root", record["remote_directory"], "--study", record["study"]["path"], "--label", label,
                "--runs-root", str(self.remote / host / "runs"), "--memory-cap-gib", "48",
                "--unit", record["resource_unit"] or "unit"]
        if record.get("seed_state"):
            args += ["--seed-state", record["seed_state"]]
        if resume:
            args.append("--resume")
        code, payload = S.agent_main(args, executor=sim)
        if finish_unit and record["resource_unit"]:
            sim.units[record["resource_unit"]] = "inactive"
        return code, payload

    def remote_dir(self, label="lab1"):
        return Path(self.load_record(label)["remote_directory"])

    def monitor(self, label="lab1"):
        return json.loads((self.remote_dir(label) / S.MONITOR_RELATIVE_PATH).read_text())

    def status(self, case, label="lab1"):
        return json.loads((self.remote_dir(label) / "study/cases" / case / "status.json").read_text())

    def sim(self, label="lab1"):
        return self.sims[self.load_record(label)["remote_host"]]


class Base(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.env = Env(self.temp.name)

    def launched(self, label="lab1"):
        self.env.launch(label)
        return self.env.load_record(label)

    def completed(self, label="lab1"):
        self.launched(label)
        code, _ = self.env.run_driver(label)
        return code


# ------------------------------------------------------------ manifest tests

class ManifestTests(Base):
    def validate(self, manifest, **kw):
        registry = json.loads((self.env.root / "migration/hosts.json").read_text())
        return S.validate_manifest(manifest, self.env.root, registry, **kw)

    def invalid(self, mutate, needle):
        manifest = copy.deepcopy(self.env.manifest)
        mutate(manifest)
        with self.assertRaises(S.ManifestError) as caught:
            self.validate(manifest)
        self.assertIn(needle, " | ".join(caught.exception.problems), caught.exception.problems)

    def test_valid_manifest_passes(self):
        self.assertEqual(self.validate(copy.deepcopy(self.env.manifest))["name"], "unit-study")

    def test_unknown_and_missing_top_level_keys(self):
        self.invalid(lambda m: m.update(surprise=1), "unknown top-level keys")
        self.invalid(lambda m: m.pop("policy"), "missing top-level keys")

    def test_declared_case_count_prevents_silent_expansion(self):
        self.invalid(lambda m: m.update(declared_case_count=3), "declared_case_count 3 != 4")
        self.invalid(lambda m: m["limits"].update(max_cases=3), "exceed limits.max_cases")

    def test_role_validation_and_ceiling(self):
        self.invalid(lambda m: m.update(role="free_for_all"), "unknown role")
        self.invalid(lambda m: m["limits"].update(max_cases=S.ROLE_CEILINGS["derivatives"] + 1), "ceiling")

    def test_iteration_caps_follow_policy(self):
        def over(m): m["cases"][0]["iteration_cap"] = 4001
        self.invalid(over, "exceeds the production cap 4000")
        def diag_over(m): m["cases"][3]["iteration_cap"] = 8001
        self.invalid(diag_over, "exceeds 8000")
        def mesh_cap(m): m["cases"][1]["iteration_cap"] = 100
        self.invalid(mesh_cap, "mesh-only case takes no iteration cap")
        def solver_nocap(m): m["cases"][0]["iteration_cap"] = None
        self.invalid(solver_nocap, "needs an integer iteration_cap")
        self.invalid(lambda m: m["per_solve_cap"].update(production=5000), "per_solve_cap must equal")

    def test_pinned_hashes_refuse_drift(self):
        self.invalid(lambda m: m["policy"].update(sha256="0" * 64), "policy file")
        self.invalid(lambda m: m["pinned_files"].update({"launch.sh": "1" * 64}), "pinned_files[launch.sh]")
        self.invalid(lambda m: m["image"].update(id="sha256:" + "cd" * 32), "image.id differs")
        self.invalid(lambda m: m["image"].update(tag="other:tag"), "image.tag")
        self.invalid(lambda m: m["checkpoints"][SEED].update(record_sha256="2" * 64), "seed record missing or its sha256")
        self.invalid(lambda m: m.update(recipe={"path": "mesh/recipes/none.json", "sha256": "3" * 64}), "recipe")

    def test_source_snapshot_map_is_the_authority_when_given(self):
        manifest = copy.deepcopy(self.env.manifest)
        files = {manifest["policy"]["path"]: manifest["policy"]["sha256"], "launch.sh": manifest["pinned_files"]["launch.sh"],
                 self.env.study_path: "x"}
        registry = json.loads((self.env.root / "migration/hosts.json").read_text())
        S.validate_manifest(manifest, self.env.root, registry, source_files=files, study_path=self.env.study_path)
        files["launch.sh"] = "4" * 64
        with self.assertRaises(S.ManifestError):
            S.validate_manifest(manifest, self.env.root, registry, source_files=files)

    def test_unknown_or_working_case_checkpoints_are_refused(self):
        self.invalid(lambda m: m["checkpoints"].update(ghost={"source": "registry_seed", "record": "x.json", "record_sha256": "5" * 64}),
                     "unknown checkpoint")
        self.invalid(lambda m: m["cases"][2].update(checkpoint="ghost"), "unknown checkpoint 'ghost'")
        self.invalid(lambda m: m["checkpoints"]["mesh1"].update(produced_by="c_base"), "produced_by must name")
        self.invalid(lambda m: m["cases"][2].update(depends_on=[]), "must depend on c_mesh")
        registry = json.loads((self.env.root / "migration/hosts.json").read_text())
        registry["seeds"][SEED]["record"] = "0/restart.json"
        manifest = copy.deepcopy(self.env.manifest)
        manifest["checkpoints"][SEED]["record"] = "0/restart.json"
        with self.assertRaises(S.ManifestError) as caught:
            S.validate_manifest(manifest, self.env.root, registry)
        self.assertIn("working-case path", " ".join(caught.exception.problems))

    def test_resource_values_are_bounded_by_the_frozen_policy(self):
        for key, value, needle in (("ranks", 17, "violates the frozen policy"), ("memory_cap_gib", 64, "violates"),
                                   ("swap", True, "swap must be false"), ("shm_gib", 4, "shared memory"),
                                   ("min_free_disk_gib", 10, "violates"), ("min_free_inodes", 10, "violates"),
                                   ("max_snapshot_gib", 40, "violates"), ("omp_threads", 4, "omp_threads"),
                                   ("mpi_bind_to_cores", False, "mpi_bind_to_cores")):
            with self.subTest(key=key):
                self.invalid(lambda m, k=key, v=value: m["resources"].update({k: v}), needle)

    def test_solver_budget_versus_job_budget(self):
        self.invalid(lambda m: m["resources"].update(solver_budget_seconds=4000), "exceeds solver_budget_seconds")
        self.invalid(lambda m: m["resources"].update(job_budget_seconds=6500), "exceed job_budget_seconds")
        self.invalid(lambda m: m["resources"].pop("overhead_seconds"), "resources must define exactly")
        self.assertEqual(S.solver_wall_total(self.env.manifest), 600 * 2 + 300 + 900 * 2 + 1200)

    def test_unsafe_commands_env_and_placeholders(self):
        self.invalid(lambda m: m["cases"][0].update(argv=["python3", "/etc/passwd"]), "repo-relative")
        self.invalid(lambda m: m["cases"][0].update(argv=["python3", "a;rm"]), "unsafe word")
        self.invalid(lambda m: m["cases"][0].update(argv=["python3", "../x"]), "repo-relative")
        self.invalid(lambda m: m["cases"][0].update(argv=["python3", "{nope}"]), "unknown placeholder")
        self.invalid(lambda m: m["cases"][0].update(env={"N_PROCS": "64"}), "pinned by the launcher")
        self.invalid(lambda m: m["cases"][0].update(env={"X": "a b"}), "not a safe word")
        self.invalid(lambda m: m["cases"][2].update(stage="rm-rf"), "launch.sh stages")
        self.invalid(lambda m: m["cases"][0].update(kind="shell"), "kind must be one of")
        self.invalid(lambda m: m["cases"][2]["prepare"].append(["curl", "x"]), "python3 or bash")

    def test_phase_and_stop_condition_consistency(self):
        self.invalid(lambda m: m["phases"][0]["cases"].pop(), "every case exactly once")
        self.invalid(lambda m: m["phases"].reverse(), "phase order")
        self.invalid(lambda m: m["stop_conditions"][0].update(case="nope"), "unknown case")
        self.invalid(lambda m: m["stop_conditions"][0].update(status_in=["complete"]), "subset of rejected/failed")
        self.invalid(lambda m: m["cases"][3].update(depends_on=["c_later"]), "earlier case")

    def test_evidence_outputs_are_compact_and_safe(self):
        self.invalid(lambda m: m["evidence_outputs"].append({"path": "fields/U", "kind": "text", "max_bytes": 10}), "allowed extension")
        self.invalid(lambda m: m["evidence_outputs"].append({"path": "../x.json", "kind": "json", "max_bytes": 10}), "relative evidence")
        self.invalid(lambda m: m["evidence_outputs"].append({"path": "a.json", "kind": "json", "max_bytes": 10**9}), "max_bytes")
        self.invalid(lambda m: m["evidence_outputs"].append({"path": "a.log", "kind": "log_tail", "max_bytes": 10}), "tail_lines")

    def test_retry_attempts_are_bounded(self):
        self.invalid(lambda m: m["retries"].update(max_attempts_per_case=9), "1..5")
        def too_many(m):
            m["cases"][0]["max_attempts"] = 3
            m["retries"]["max_attempts_per_case"] = 2
        self.invalid(too_many, "max_attempts must be in 1..2")

    def test_frozen_policy_must_declare_its_limits(self):
        with self.assertRaises(S.StudyError):
            S.policy_limits({"numerics": {}, "resources": {}})

    def test_identity_and_input_hashes(self):
        manifest = self.env.manifest
        frozen = S.frozen_inputs(manifest, "a" * 64, "b" * 64)
        hashes = S.case_input_hashes(manifest, frozen)
        self.assertEqual(hashes, S.case_input_hashes(copy.deepcopy(manifest), frozen))
        changed = copy.deepcopy(manifest)
        changed["cases"][0]["iteration_cap"] = 3000
        other = S.case_input_hashes(changed, frozen)
        self.assertNotEqual(hashes["c_base"], other["c_base"])
        self.assertEqual(hashes["c_mesh"], other["c_mesh"])           # independent case unchanged
        frozen2 = S.frozen_inputs(manifest, "a" * 64, "c" * 64)       # different source tree
        self.assertTrue(all(hashes[k] != v for k, v in S.case_input_hashes(manifest, frozen2).items()))
        changed_mesh = copy.deepcopy(manifest)
        changed_mesh["cases"][1]["wall_seconds"] = 301
        self.assertNotEqual(hashes["c_use"], S.case_input_hashes(changed_mesh, frozen)["c_use"])  # dependency propagates

    def test_template_role_is_dry_run_only(self):
        manifest = copy.deepcopy(self.env.manifest)
        manifest["role"] = "template"
        manifest["limits"]["max_cases"] = 4
        self.env.write_study(manifest)
        launcher = self.env.launcher()
        path, data = launcher.dry_run(self.env.study_path, "tpl", "logs/remote_tpl.json")
        self.assertFalse(data["role_launchable"])
        with self.assertRaises(S.StudyError) as caught:
            launcher.launch(self.env.study_path, "tpl", "logs/remote_tpl.json")
        self.assertIn("dry-run only", str(caught.exception))
        self.assertFalse(self.env.record_path("tpl").exists())

    def test_watchdog_guard_is_reused_not_reimplemented(self):
        spec = importlib.util.spec_from_file_location("wrr", ROOT / "migration/watch_run_resources.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        guard = S.watchdog_guard(ROOT)
        for args in ((10, 10**12, 10**6, 1, 5, 1, 1, 10), (10, 10**12, 10**6, 1, 50, 1, 1, 10),
                     (1, 5, 10**6, 1, 50, 10, 1, 10), (1, 10**12, 5, 1, 50, 1, 10, 10), (1, 10**12, 10**6, 99, 50, 1, 1, 10)):
            self.assertEqual(guard(*args), module.guard_reason(*args))


# ------------------------------------------------------- atomic progress / IO

class AtomicIoTests(Base):
    def test_atomic_write_never_exposes_a_partial_file(self):
        target = Path(self.temp.name) / "status.json"
        S.atomic_write_json(target, {"v": 1})
        with patch("os.replace", side_effect=OSError("disk gone")):
            with self.assertRaises(OSError):
                S.atomic_write_json(target, {"v": 2})
        self.assertEqual(json.loads(target.read_text()), {"v": 1})

    def test_exclusive_create_refuses_overwrite_and_is_complete(self):
        target = Path(self.temp.name) / "rec.json"
        S.create_exclusive_json(target, {"a": 1})
        with self.assertRaises(FileExistsError):
            S.create_exclusive_json(target, {"a": 2})
        self.assertEqual(json.loads(target.read_text()), {"a": 1})
        self.assertEqual([p.name for p in target.parent.iterdir() if p.name.startswith(".rec.json.new")], [])

    def test_case_status_transitions_are_enforced(self):
        progress = S.Progress(self.temp.name)
        case = self.env.manifest["cases"][0]
        record = progress.create(case, "h" * 64, 1.0)
        for bad in ("complete", "failed", "rejected"):
            with self.subTest(bad=bad):
                with self.assertRaises(S.StudyError):
                    progress.save(dict(record, status=bad), 2.0)
        progress.save(dict(record, status="running"), 2.0)
        progress.save(dict(record, status="complete"), 3.0)
        with self.assertRaises(S.StudyError):
            progress.save(dict(record, status="running"), 4.0)
        self.assertEqual(progress.read(case["id"])["status"], "complete")

    def test_existing_status_with_other_input_hash_is_a_restart_mismatch(self):
        progress = S.Progress(self.temp.name)
        case = self.env.manifest["cases"][0]
        progress.create(case, "h" * 64, 1.0)
        self.assertEqual(progress.create(case, "h" * 64, 2.0)["input_hash"], "h" * 64)
        with self.assertRaises(S.RestartMismatch):
            progress.create(case, "g" * 64, 2.0)


# --------------------------------------------------------------- driver runs

class DriverTests(Base):
    def test_full_study_completes_with_documented_container_limits(self):
        self.assertEqual(self.completed(), 0)
        monitor = self.env.monitor()
        self.assertEqual((monitor["status"], monitor["exit_code"], monitor["oom_killed"]), ("finished", 0, False))
        self.assertEqual(monitor["case_dir"], str(self.env.remote_dir()))
        self.assertEqual(monitor["counts"]["complete"], 4)
        sim = self.env.sim()
        command_runs = [r for r in sim.docker_runs if "stage" not in r]
        self.assertEqual(len(command_runs), 3)
        for run in sim.docker_runs[:1]:
            self.assertEqual(run["options"]["--memory"], "48g")
            self.assertEqual(run["options"]["--memory-swap"], "48g")          # no swap
            self.assertEqual(run["options"]["--shm-size"], "8g")
            self.assertEqual(run["env"]["N_PROCS"], "16")
            self.assertEqual(run["env"]["MPI_BIND_TO_CORES"], "1")
            self.assertEqual(run["env"]["OMP_NUM_THREADS"], "1")
            self.assertEqual(run["env"]["PRIMAL_ITERATION_CAP"], "4000")
        stage = next(r for r in sim.docker_runs if r.get("stage") == "primal")
        self.assertEqual(stage["env"]["DAFOAM_MEMORY_LIMIT"], "48g")
        self.assertEqual(stage["env"]["DAFOAM_MEMORY_SWAP_LIMIT"], "48g")
        self.assertEqual(stage["env"]["DAFOAM_SHM_SIZE"], "8g")
        self.assertEqual(stage["env"]["MPI_BIND_TO_CORES"], "1")
        self.assertEqual(stage["env"]["DAFOAM_IMAGE"], IMAGE_TAG)
        self.assertEqual(stage["env"]["PRIMAL_STOP_POLICY"], "residual")
        self.assertTrue(stage["name"].startswith("dafoam-two-element-study-"))

    def test_iteration_cap_is_rewritten_and_recorded_per_attempt(self):
        self.completed()
        diag = self.env.status("c_diag")["attempts"][0]
        self.assertEqual(diag["iteration_cap_change"], {"from": 4000, "to": 8000})
        self.assertTrue(diag["diagnostic_cap"])
        workdir = self.env.remote_dir() / diag["workdir"]
        self.assertIn("endTime 8000", (workdir / "system/controlDict").read_text())
        base = self.env.status("c_base")["attempts"][0]
        self.assertFalse(base["diagnostic_cap"])
        # The immutable snapshot itself is never edited.
        self.assertIn("endTime 4000", (self.env.remote_dir() / "system/controlDict").read_text())

    def test_each_attempt_runs_in_an_isolated_verified_copy(self):
        self.completed()
        a, b = (self.env.remote_dir() / self.env.status(c)["attempts"][0]["workdir"] for c in ("c_base", "c_mesh"))
        self.assertNotEqual(a, b)
        manifest = json.loads((self.env.remote_dir() / S.SNAPSHOT_MANIFEST).read_text())
        for entry in manifest["files"][:5]:
            self.assertEqual(S.sha256_file(a / entry["path"]), entry["sha256"])
        with self.assertRaises(S.StudyError):
            S.materialize_workdir(self.env.remote_dir(), a)

    def test_produced_checkpoint_is_registered_with_a_tree_digest(self):
        self.completed()
        registry = json.loads((self.env.remote_dir() / "study/checkpoint_registry.json").read_text())
        entry = registry["checkpoints"]["mesh1"]
        self.assertEqual((entry["case"], entry["files"]), ("c_mesh", 1))
        self.assertEqual(len(entry["tree_digest"]), 64)

    def test_prepare_commands_get_the_checkpoint_path_and_failures_are_kept(self):
        self.launched()
        sim = self.env.sim()
        sim.prepare_rc = 3
        code, _ = self.env.run_driver()
        self.assertEqual(code, 5)
        record = self.env.status("c_use")
        self.assertEqual([a["reason"] for a in record["attempts"]], ["prepare_0_failed"] * 2)
        prepared = [c for c in sim.calls if c[:2] == ["python3", "post/prepare.py"]]
        registry = json.loads((self.env.remote_dir() / "study/checkpoint_registry.json").read_text())
        expected = str(self.env.remote_dir() / registry["checkpoints"]["mesh1"]["path"])
        self.assertEqual(prepared[0][3], expected)                      # {checkpoint_dir} substituted
        attempt_dir = self.env.remote_dir() / "study/cases/c_use/attempt-1"
        self.assertTrue((attempt_dir / "prepare-0.log").is_file())      # failed evidence preserved
        self.assertTrue((self.env.remote_dir() / record["attempts"][0]["workdir"]).is_dir())

    def test_diagnostic_exit_4_is_a_completed_rejection_and_stops_per_condition(self):
        self.launched()
        self.env.sim().outcomes["c_base"] = [{"exit": 4}]
        code, payload = self.env.run_driver()
        self.assertEqual(code, 4)
        monitor = self.env.monitor()
        self.assertEqual((monitor["status"], monitor["exit_code"], monitor["oom_killed"]), ("finished", 4, False))
        self.assertEqual(self.env.status("c_base")["status"], "rejected")
        self.assertEqual(monitor["summary"]["stopped_by"], "stop_condition:stop-if-base-rejected")
        self.assertFalse((self.env.remote_dir() / "study/cases/c_mesh/status.json").exists())   # not started
        self.assertTrue(self.env.status("c_base")["attempts"][0]["evidence"])                     # evidence kept

    def test_failed_attempt_is_preserved_and_retry_gets_a_new_isolated_workdir(self):
        self.launched()
        self.env.sim().outcomes["c_base"] = [{"exit": 1}, {"exit": 0}]
        self.assertEqual(self.env.run_driver()[0], 0)
        record = self.env.status("c_base")
        self.assertEqual([a["status"] for a in record["attempts"]], ["failed", "complete"])
        first, second = (self.env.remote_dir() / a["workdir"] for a in record["attempts"])
        self.assertNotEqual(first, second)
        self.assertTrue(first.is_dir() and second.is_dir())
        self.assertTrue((self.env.remote_dir() / "study/cases/c_base/attempt-1/attempt.json").is_file())

    def test_exhausted_attempts_fail_the_study_and_keep_evidence(self):
        self.launched()
        self.env.sim().outcomes["c_use"] = [{"exit": 1}, {"exit": 1}]
        code, _ = self.env.run_driver()
        self.assertEqual(code, 5)
        self.assertEqual(self.env.status("c_use")["status"], "failed")
        self.assertEqual(len(self.env.status("c_use")["attempts"]), 2)
        self.assertEqual(self.env.monitor()["summary"]["cases"]["c_diag"], "pending")
        # Earlier completed work is untouched.
        self.assertEqual(self.env.status("c_mesh")["status"], "complete")
        self.assertTrue((self.env.remote_dir() / "study/checkpoint_registry.json").is_file())

    def test_resume_reuses_only_completed_matching_cases_and_launches_no_duplicate(self):
        self.completed()
        before = len(self.env.sim().docker_runs)
        code, _ = self.env.run_driver(resume=True)
        self.assertEqual(code, 0)
        self.assertEqual(len(self.env.sim().docker_runs), before)

    def test_resume_cannot_exceed_declared_attempts(self):
        self.launched()
        self.env.sim().outcomes["c_use"] = [{"exit": 1}, {"exit": 1}, {"exit": 0}]
        self.assertEqual(self.env.run_driver()[0], 5)
        runs = len(self.env.sim().docker_runs)
        self.assertEqual(self.env.run_driver(resume=True)[0], 5)
        self.assertEqual(len(self.env.sim().docker_runs), runs)                      # no new attempt
        self.assertEqual(len(self.env.status("c_use")["attempts"]), 2)

    def test_restart_mismatch_in_completed_evidence_fails_closed(self):
        self.completed()
        evidence = self.env.status("c_base")["attempts"][-1]["evidence"][0]
        path = self.env.remote_dir() / evidence["path"]
        path.write_text('{"tampered": true}')
        before = len(self.env.sim().docker_runs)
        code, payload = self.env.run_driver(resume=True)
        self.assertEqual(code, 6)
        self.assertIn("changed", payload["error"])
        self.assertEqual(len(self.env.sim().docker_runs), before)
        self.assertEqual(self.env.status("c_base")["status"], "complete")
        self.assertEqual(self.env.monitor()["exit_code"], 6)

    def test_restart_mismatch_in_recorded_input_hash_fails_closed(self):
        self.completed()
        path = self.env.remote_dir() / "study/cases/c_diag/status.json"
        record = json.loads(path.read_text())
        record["input_hash"] = "0" * 64
        path.write_text(json.dumps(record))
        before = len(self.env.sim().docker_runs)
        code, payload = self.env.run_driver(resume=True)
        self.assertEqual(code, 6)
        self.assertIn("different inputs", payload["error"])
        self.assertEqual(len(self.env.sim().docker_runs), before)

    def test_changed_produced_checkpoint_refuses_dependent_case_without_consuming_an_attempt(self):
        self.launched()
        self.env.sim().outcomes["c_use"] = [{"exit": 1}, {"exit": 1}]
        self.env.run_driver()                                       # c_mesh complete; c_use failed twice
        self.env.sim().outcomes["c_use"] = []
        # A fresh isolated study root where only c_mesh is complete, then tamper with its checkpoint.
        env2 = Env(self.temp.name + "/second")
        env2.launch("lab2")
        env2.sim("lab2").outcomes["c_use"] = [{"exit": 1}, {"exit": 1}]
        env2.run_driver("lab2")
        status_path = env2.remote_dir("lab2") / "study/cases/c_use/status.json"
        status_path.unlink()
        shutil.rmtree(env2.remote_dir("lab2") / "study/cases/c_use")
        tampered = env2.remote_dir("lab2") / json.loads((env2.remote_dir("lab2") / "study/checkpoint_registry.json").read_text())["checkpoints"]["mesh1"]["path"] / "points"
        tampered.write_text("tampered")
        runs = len(env2.sim("lab2").docker_runs)
        code, payload = env2.run_driver("lab2", resume=True)
        self.assertEqual(code, 6)
        self.assertIn("restart mismatch", payload["error"])
        self.assertEqual(len(env2.sim("lab2").docker_runs), runs)
        untouched = json.loads((env2.remote_dir("lab2") / "study/cases/c_use/status.json").read_text())
        self.assertEqual((untouched["status"], untouched["attempts"]), ("pending", []))     # no attempt consumed
        self.assertEqual(env2.status("c_mesh", "lab2")["status"], "complete")

    def test_driver_lock_is_released_when_the_driver_ends(self):
        self.completed()
        code, _ = self.env.run_driver(resume=True)          # same process: only works if the lock file was closed
        self.assertEqual(code, 0)

    def test_second_driver_cannot_run_concurrently(self):
        import fcntl
        self.launched()
        root = self.env.remote_dir()
        with open(root / S.DRIVER_LOCK, "w") as held:
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
            code, payload = self.env.run_driver(finish_unit=False)
        self.assertEqual(code, 6)
        self.assertIn("lock", payload["error"])
        self.assertEqual(self.env.sim().docker_runs, [])

    def test_crashed_driver_recovery_adopts_finished_container_but_refuses_live_one(self):
        self.launched()
        sim = self.env.sim()
        root = self.env.remote_dir()
        # Simulate a driver that died after starting c_base: status running, container finished with exit 0.
        sim.outcomes["c_base"] = [{"exit": 0, "polls": 1}]
        code, _ = self.env.run_driver()
        self.assertEqual(code, 0)
        record_path = root / "study/cases/c_base/status.json"
        original = json.loads(record_path.read_text())
        crashed = copy.deepcopy(original)
        crashed["status"] = "running"
        crashed["attempts"][0].update(status="running")
        crashed["attempts"][0].pop("evidence", None)
        record_path.write_text(json.dumps(crashed))
        # Container still running -> refuse, never run a duplicate.
        name = original["attempts"][0]["container_name"]
        sim.containers[name]["running"] = True
        sim.containers[name]["spec"]["hang"] = True
        sim.containers[name]["state"]["Running"] = True
        runs = len(sim.docker_runs)
        code, payload = self.env.run_driver(resume=True)
        self.assertEqual(code, 6)
        self.assertIn("still running", payload["error"])
        self.assertEqual(len(sim.docker_runs), runs)
        # Container finished -> its outcome is adopted without a rerun.
        sim.containers[name]["running"] = False
        sim.containers[name]["state"].update(Running=False, ExitCode=0)
        code, _ = self.env.run_driver(resume=True)
        self.assertEqual(code, 0)
        self.assertEqual(self.env.status("c_base")["status"], "complete")
        self.assertEqual(len(sim.docker_runs), runs)

    def test_crashed_driver_with_no_container_records_an_interrupted_attempt_then_retries(self):
        self.launched()
        sim = self.env.sim()
        self.env.run_driver()
        record_path = self.env.remote_dir() / "study/cases/c_base/status.json"
        record = json.loads(record_path.read_text())
        record["status"] = "running"
        record["attempts"][0].update(status="running", container_name="vanished")
        record_path.write_text(json.dumps(record))
        sim.outcomes["c_base"] = [{"exit": 0}]
        code, _ = self.env.run_driver(resume=True)
        self.assertEqual(code, 0)
        attempts = self.env.status("c_base")["attempts"]
        self.assertEqual([a["status"] for a in attempts], ["failed", "complete"])
        self.assertEqual(attempts[0]["reason"], "driver_interrupted_no_container")

    def test_disconnect_after_container_start_preserves_identity_before_return(self):
        self.launched()
        sim = self.env.sim()
        sim.outcomes["c_base"] = [{"hang": True}]
        original = S.StudyDriver._start_container

        def disconnect(driver, case, number, workdir, attempt_dir):
            result = original(driver, case, number, workdir, attempt_dir)
            if case["id"] == "c_base":
                raise KeyboardInterrupt("driver died before launch returned")
            return result

        with patch.object(S.StudyDriver, "_start_container", disconnect):
            with self.assertRaises(KeyboardInterrupt):
                self.env.run_driver()
        record = self.env.status("c_base")
        name = record["attempts"][0]["container_name"]
        self.assertIn(name, sim.containers)
        self.assertEqual(self.env.monitor()["current_container"], name)
        runs = len(sim.docker_runs)
        code, payload = self.env.run_driver(resume=True)
        self.assertEqual(code, 6)
        self.assertIn("still running", payload["error"])
        self.assertEqual(len(sim.docker_runs), runs)

    def test_recovered_oom_does_not_retry_automatically(self):
        self.completed()
        path = self.env.remote_dir() / "study/cases/c_use/status.json"
        record = json.loads(path.read_text())
        record["status"] = "running"
        record["attempts"][0]["status"] = "running"
        path.write_text(json.dumps(record))
        box = self.env.sim().containers[record["attempts"][0]["container_name"]]
        box["state"].update(Running=False, ExitCode=137, OOMKilled=True)
        runs = len(self.env.sim().docker_runs)
        self.assertEqual(self.env.run_driver(resume=True)[0], 137)
        self.assertEqual(len(self.env.status("c_use")["attempts"]), 1)
        self.assertEqual(len(self.env.sim().docker_runs), runs)

    def test_docker_inspection_failure_leaves_running_attempt_for_reconciliation(self):
        self.launched()
        sim = self.env.sim()
        original = sim.run

        def lose_docker(argv, **kwargs):
            if argv[:2] == ["docker", "inspect"]:
                return S.Result(1, "", "Cannot connect to the Docker daemon")
            return original(argv, **kwargs)

        with patch.object(sim, "run", lose_docker):
            code, payload = self.env.run_driver()
        self.assertEqual(code, 6)
        self.assertIn("Cannot establish Docker state", payload["error"])
        self.assertEqual(self.env.status("c_base")["status"], "running")
        self.assertEqual(len(sim.docker_runs), 1)
        name = self.env.status("c_base")["attempts"][0]["container_name"]
        self.assertTrue(sim.containers[name]["running"])
        code, _ = S.agent_main(["unit-stop", "--root", str(self.env.remote_dir()), "--label", "lab1"], executor=sim)
        self.assertEqual(code, 0)
        self.assertFalse(sim.containers[name]["running"])
        self.assertEqual(self.env.monitor()["exit_code"], 6)

    def test_driver_is_a_detached_systemd_unit_running_the_immutable_snapshot_copy(self):
        record = self.launched()
        root = self.env.remote_dir()
        command = next(c for c in self.env.sims["jony3"].calls if c[0] == "systemd-run")
        self.assertEqual(command[:3], ["systemd-run", "--user", "--unit"])
        self.assertEqual(command[3], record["resource_unit"])
        self.assertTrue(any(c.startswith("--property=ExecStopPost=") and "unit-stop" in c for c in command))
        self.assertIn(f"--property=WorkingDirectory={root}", command)
        self.assertEqual(command[command.index("run") - 1], str(root / "migration/topology/study.py"))
        self.assertNotIn("--resume", command)
        self.assertEqual(command[command.index("--memory-cap-gib") + 1], "48")
        self.assertEqual(self.env.sims["jony3"].docker_runs, [])          # the launcher itself runs no case

    def test_host_environment_does_not_leak_into_a_study_case(self):
        with patch.dict(os.environ, {"PRIMAL_CL_STD_TOL": "9e-9", "PYTHONPATH": "/elsewhere", "HOME": "/home/x"}):
            self.launched()
            self.env.run_driver()
        stage = next(r for r in self.env.sim().docker_runs if r.get("stage"))
        self.assertNotIn("PRIMAL_CL_STD_TOL", stage["env"])
        self.assertNotIn("PYTHONPATH", stage["env"])
        self.assertEqual(stage["env"]["HOME"], "/home/x")

    def test_container_ids_are_recorded_as_evidence(self):
        self.completed()
        for case in ("c_base", "c_use"):
            self.assertTrue(self.env.status(case)["attempts"][0]["container_id"].startswith("id-"))

    def test_unit_stop_stops_the_container_and_marks_a_terminal_failure(self):
        rec = self.launched()
        root = self.env.remote_dir()
        sim = self.env.sim()
        monitor = S.Monitor(root, sim, "lab1", self.env.monitor()["study_sha256"], unit=rec["resource_unit"],
                            base=self.env.monitor())
        monitor.update(status="monitoring", current_container="live-c")
        sim.containers["live-c"] = {"running": True, "state": {"Running": True, "ExitCode": 0, "OOMKilled": False},
                                    "spec": {}, "polls_left": 9, "workdir": str(root), "env": {}}
        code, payload = S.agent_main(["unit-stop", "--root", str(root), "--label", "lab1"], executor=sim)
        self.assertEqual((code, payload["changed"]), (0, True))
        self.assertIn(["docker", "stop", "--time", "30", "live-c"], sim.calls)
        data = self.env.monitor()
        self.assertEqual((data["status"], data["exit_code"], data["oom_killed"]), ("finished", 143, False))
        self.assertFalse(S.agent_main(["unit-stop", "--root", str(root), "--label", "lab1"], executor=sim)[1]["changed"])


# ------------------------------------------------------- resource failures

class ResourceFailureTests(Base):
    def check_preserved(self, cases=("c_mesh",)):
        root = self.env.remote_dir()
        for case in cases:
            self.assertEqual(self.env.status(case)["status"], "complete")
        self.assertTrue((root / "study/checkpoint_registry.json").is_file())
        self.assertTrue(any((root / "study/work").iterdir()))

    def test_oom_is_a_failure_never_a_numerical_conclusion(self):
        self.launched()
        self.env.sim().outcomes["c_use"] = [{"exit": 137, "oom": True}, {"exit": 0}]
        code, _ = self.env.run_driver()
        monitor = self.env.monitor()
        self.assertEqual(code, 137)
        self.assertEqual((monitor["status"], monitor["exit_code"], monitor["oom_killed"]), ("finished", 137, True))
        self.assertEqual(len(self.env.status("c_use")["attempts"]), 1)               # no blind retry after OOM
        self.assertEqual(self.env.status("c_use")["attempts"][0]["reason"], "oom_killed")
        self.check_preserved()

    def test_case_wall_timeout_stops_the_container_and_preserves_everything(self):
        self.launched()
        self.env.sim().outcomes["c_use"] = [{"hang": True}, {"hang": True}]
        code, _ = self.env.run_driver()
        monitor = self.env.monitor()
        self.assertEqual(code, 124)
        self.assertEqual((monitor["status"], monitor["exit_code"], monitor["oom_killed"]), ("resource_stopped", 124, False))
        self.assertEqual([a["reason"] for a in self.env.status("c_use")["attempts"]], ["case_wall_limit"] * 2)
        stops = [c for c in self.env.sim().calls if c[:2] == ["docker", "stop"]]
        self.assertEqual(len(stops), 2)
        self.check_preserved()

    def test_timeout_then_successful_retry_completes(self):
        self.launched()
        self.env.sim().outcomes["c_use"] = [{"hang": True}, {"exit": 0}]
        self.assertEqual(self.env.run_driver()[0], 0)

    def test_low_disk_stops_the_whole_study(self):
        self.launched()
        sim = self.env.sim()
        sim.outcomes["c_use"] = [{"hang": True}]
        sim.disk_after_polls = (8, 5 * 2**30, 10**7)
        code, _ = self.env.run_driver()
        self.assertEqual(code, 124)
        monitor = self.env.monitor()
        self.assertEqual(monitor["status"], "resource_stopped")
        self.assertEqual(monitor["summary"]["reason"], "filesystem_free_bytes")
        self.assertEqual(self.env.monitor()["summary"]["cases"]["c_diag"], "pending")
        self.check_preserved()

    def test_low_inodes_and_oversized_study_stop_the_study(self):
        for label, mutate, reason in (("lab1", lambda sim: setattr(sim, "disk_after_polls", (8, 10**12, 10)), "filesystem_free_inodes"),
                                      ("lab2", lambda sim: setattr(sim, "study_bytes", 30 * 2**30), "study_size_limit")):
            with self.subTest(reason=reason):
                env = Env(self.temp.name + "/" + label)
                env.launch(label)
                sim = env.sim(label)
                sim.outcomes["c_use"] = [{"hang": True}]
                mutate(sim)
                code, _ = env.run_driver(label)
                self.assertEqual(code, 124)
                self.assertEqual(env.monitor(label)["summary"]["reason"], reason)

    def test_job_budget_is_cumulative_across_resumes(self):
        self.launched()
        root = self.env.remote_dir()
        monitor = self.env.monitor()
        monitor["consumed_seconds"] = 7199.0
        (root / S.MONITOR_RELATIVE_PATH).write_text(json.dumps(monitor))
        code, _ = self.env.run_driver(resume=True)
        self.assertEqual(code, 124)
        self.assertEqual(self.env.monitor()["summary"]["reason"], "job_wall_limit")
        self.assertGreaterEqual(self.env.monitor()["consumed_seconds"], 7199)

    def test_solver_budget_is_enforced_separately(self):
        manifest = copy.deepcopy(self.env.manifest)
        manifest["resources"]["solver_budget_seconds"] = 4500       # equals declared total; still bounds runtime
        self.env.write_study(manifest)
        self.launched()
        root = self.env.remote_dir()
        monitor = self.env.monitor()
        monitor["solver_consumed_seconds"] = 4499.0
        (root / S.MONITOR_RELATIVE_PATH).write_text(json.dumps(monitor))
        self.env.sim().outcomes["c_base"] = [{"hang": True}]
        code, _ = self.env.run_driver(resume=True)
        self.assertEqual(code, 124)
        self.assertEqual(self.env.monitor()["summary"]["reason"], "solver_budget")

    def test_interrupted_attempt_cannot_reset_solver_budget_on_recovery(self):
        self.launched()
        sim = self.env.sim()
        original = S.StudyDriver._start_container

        def disconnect(driver, case, number, workdir, attempt_dir):
            original(driver, case, number, workdir, attempt_dir)
            raise KeyboardInterrupt("driver died after starting container")

        with patch.object(S.StudyDriver, "_start_container", disconnect):
            with self.assertRaises(KeyboardInterrupt):
                self.env.run_driver()
        sim.time += 6001
        name = self.env.status("c_base")["attempts"][0]["container_name"]
        sim.containers[name]["polls_left"] = 1  # adopt completed output, then stop before a new case
        self.assertEqual(self.env.run_driver(resume=True)[0], 124)
        self.assertEqual(self.env.monitor()["reason"], "solver_budget")
        self.assertGreaterEqual(self.env.monitor()["solver_consumed_seconds"], 6001)
        self.assertEqual(len(sim.docker_runs), 1)
        self.assertEqual(self.env.status("c_base")["status"], "complete")

    def test_running_attempt_budget_is_saved_in_heartbeats(self):
        self.launched()
        sim = self.env.sim()
        sim.outcomes["c_base"] = [{"hang": True}]
        original = sim.sleep
        calls = []

        def interrupted_sleep(seconds):
            calls.append(seconds)
            original(seconds)
            if len(calls) == 2:
                raise KeyboardInterrupt("interrupted between heartbeats")

        with patch.object(sim, "sleep", interrupted_sleep):
            with self.assertRaises(KeyboardInterrupt):
                self.env.run_driver()
        self.assertGreater(self.env.monitor()["solver_consumed_seconds"], 0)

    def test_start_preflight_refusals_start_nothing(self):
        cases = {
            "available_ram": lambda s: setattr(s, "mem_available_gib", 8.0),
            "free_disk": lambda s: setattr(s, "free_bytes", 5 * 2**30),
            "free_inodes": lambda s: setattr(s, "free_inodes", 10),
            "physical_cores": lambda s: setattr(s, "cores", 8),
            "exact_image": lambda s: setattr(s, "image_id", "sha256:" + "ee" * 32),
            "tools": lambda s: s.missing_tools.add("systemd-run"),
            "user_systemd": lambda s: setattr(s, "systemctl_down", True),
            "no_case_container": lambda s: s.foreign_containers.append("dafoam-two-element-other"),
        }
        for index, (check, mutate) in enumerate(cases.items()):
            with self.subTest(check=check):
                env = Env(self.temp.name + f"/pf{index}")
                mutate(env.sims["jony3"])
                with self.assertRaises(S.StudyError) as caught:
                    env.launch("lab1")
                self.assertEqual(caught.exception.code, 5)
                record = env.load_record()
                self.assertEqual(record["launch_state"], "failed_to_start")
                self.assertIn(check, json.dumps(record["remote_error"]))
                sim = env.sims["jony3"]
                self.assertFalse(any(c[0] == "systemd-run" for c in sim.calls))
                self.assertEqual(sim.units, {})
                self.assertFalse((env.remote_dir() / S.LAUNCH_MARKER).exists())
                self.assertIsNone(S.Lease(env.remote / "jony3" / "runs", sim).read())     # lease released
                self.assertTrue(env.remote_dir().is_dir())                                  # snapshot preserved

    def test_resources_record_cpu_binding_memory_swap_shm_disk_budget(self):
        record = self.launched()
        resources = json.loads((self.env.remote_dir() / S.RESOURCES_PATH).read_text())
        self.assertEqual(resources["cpu_binding"]["mpi_bind_to_cores"], True)
        self.assertEqual(resources["cpu_binding"]["omp_threads"], 1)
        self.assertEqual(resources["ranks"], 16)
        self.assertEqual(resources["memory_cap_gib"], 48)
        self.assertIn("swap limit equals memory limit", resources["swap"])
        self.assertEqual(resources["shm_gib"], 8)
        self.assertEqual(resources["disk"]["min_free_gib"], 20)
        self.assertEqual(resources["disk"]["max_study_gib"], 20)
        self.assertEqual(resources["budget"]["job_budget_seconds"], 7200)
        self.assertEqual(resources["budget"]["solver_budget_seconds"], 6000)
        self.assertEqual(resources["budget"]["declared_case_wall_total_seconds"], 5400 - 900)
        self.assertEqual(record["resource_limits"]["resolved_at_start"]["memory_cap_gib"], 48)
        limits = record["resource_limits"]
        for key in ("ranks", "cpu_binding", "memory_cap_gib_selected", "swap", "shm_gib", "min_free_disk_gib",
                    "min_free_inodes", "max_study_gib", "job_budget_seconds", "solver_budget_seconds", "overhead_seconds"):
            self.assertIn(key, limits)

    def test_memory_cap_is_the_smaller_of_manifest_and_host_and_has_a_floor(self):
        self.assertEqual(S.derive_memory_cap_gib(self.env.manifest, 31), 31)
        self.assertEqual(S.derive_memory_cap_gib(self.env.manifest, 90), 48)
        with self.assertRaises(S.StudyError):
            S.derive_memory_cap_gib(self.env.manifest, 12)

    def test_systemd_run_failure_is_terminal_releases_lease_and_keeps_snapshot(self):
        self.env.sims["jony3"].systemd_run_rc = 1
        with self.assertRaises(S.StudyError) as caught:
            self.env.launch("lab1")
        self.assertEqual(caught.exception.code, 5)
        monitor = self.env.monitor()
        self.assertEqual((monitor["status"], monitor["exit_code"], monitor["oom_killed"]), ("finished", 5, False))
        self.assertIsNone(S.Lease(self.env.remote / "jony3" / "runs", self.env.sims["jony3"]).read())
        self.assertEqual(self.env.load_record()["launch_state"], "failed_to_start")

    def test_classify_run_table(self):
        starting = {"status": "starting"}
        running = {"status": "monitoring"}
        self.assertEqual(S.classify_run(None, "inactive", None, 900), "absent")
        self.assertEqual(S.classify_run({"status": "finished"}, "inactive", 5, 900), "terminal")
        self.assertEqual(S.classify_run({"status": "resource_stopped"}, "active", 5, 900), "terminal")
        self.assertEqual(S.classify_run(running, "active", 5000, 900), "running")
        self.assertEqual(S.classify_run(starting, "active", 5, 900), "starting")
        self.assertEqual(S.classify_run(running, "inactive", 5000, 900), "crashed")
        self.assertEqual(S.classify_run(running, "inactive", 10, 900), "unknown")
        self.assertEqual(S.classify_run(running, "unknown", 5000, 900), "unknown")
        self.assertEqual(S.classify_run(running, "inactive", None, 900), "unknown")


# ------------------------------------------------------------------- leases

class LeaseTests(Base):
    def lease(self, host="jony3"):
        return S.Lease(self.env.remote / host / "runs", self.env.sims[host])

    def test_second_launch_is_refused_while_the_first_is_live(self):
        lease = self.lease()
        lease.acquire("a", "s" * 64, "/nowhere", "jony3")
        with self.assertRaises(S.LeaseHeld) as caught:
            lease.acquire("b", "s" * 64, "/nowhere", "jony3")
        self.assertEqual(caught.exception.details["verdict"], "live")
        self.assertEqual(lease.read()["label"], "a")

    def test_same_label_refreshes_instead_of_conflicting(self):
        lease = self.lease()
        first, _ = lease.acquire("a", "s" * 64, "/nowhere", "jony3")
        second, reclaimed = lease.acquire("a", "s" * 64, "/nowhere2", "jony3")
        self.assertIsNone(reclaimed)
        self.assertEqual(second["remote_directory"], "/nowhere2")
        self.assertEqual(second["created_epoch"], first["created_epoch"])

    def test_expired_launch_lease_is_reclaimed_and_archived_without_touching_jobs(self):
        lease = self.lease()
        lease.acquire("a", "s" * 64, "/nowhere", "jony3")
        sim = self.env.sims["jony3"]
        sim.containers["dafoam-two-element-unrelated"] = {"running": True, "state": {"Running": True}, "spec": {},
                                                          "polls_left": 9, "workdir": "/x", "env": {}}
        sim.time += S.Lease.LAUNCH_TTL_SECONDS + 1
        calls_before = len(sim.calls)
        new, reclaimed = lease.acquire("b", "s" * 64, "/nowhere", "jony3")
        self.assertEqual(new["label"], "b")
        self.assertIn("expired", reclaimed["reason"])
        archived = Path(reclaimed["archived_to"])
        self.assertEqual(json.loads((archived / "lease.json").read_text())["label"], "a")
        self.assertTrue(sim.containers["dafoam-two-element-unrelated"]["running"])
        self.assertFalse(any(c[:2] == ["docker", "stop"] for c in sim.calls[calls_before:]))

    def test_partial_lease_directory_is_stale_only_after_a_grace_period(self):
        lease = self.lease()
        os.makedirs(lease.dir)
        self.assertEqual(lease.scan()["verdict"], "live")
        self.env.sims["jony3"].time += 3600 * 24
        os.utime(lease.dir, (self.env.sims["jony3"].time - 1000, self.env.sims["jony3"].time - 1000))
        self.assertEqual(lease.scan()["verdict"], "stale")

    def test_running_study_lease_verdicts_use_monitor_and_unit_state(self):
        self.launched()
        lease = self.lease()
        sim = self.env.sims["jony3"]
        unit = self.env.load_record()["resource_unit"]
        self.assertEqual(lease.scan()["verdict"], "live")                  # unit active, monitor starting
        sim.time += 100000
        self.assertEqual(lease.scan()["verdict"], "live")                  # unit alive keeps the lease despite old heartbeat
        sim.systemctl_down = True
        self.assertEqual(lease.scan()["verdict"], "unknown")               # cannot tell: fail closed
        sim.systemctl_down = False
        sim.units[unit] = "inactive"
        scan = lease.scan()
        self.assertEqual((scan["verdict"], scan["reason"]), ("stale", "driver unit inactive and heartbeat stale"))
        with self.assertRaises(S.LeaseHeld):
            lease.release("someone-else")
        # A finished study reaches a terminal monitor: stale-releasable.
        self.env.sims["jony3"].units[unit] = "active"
        sim.time = self.env.monitor()["heartbeat_epoch"]
        self.assertEqual(lease.scan()["verdict"], "live")

    def test_terminal_monitor_makes_the_lease_stale_and_driver_releases_it(self):
        self.completed()
        self.assertIsNone(self.lease().read())                              # driver released it on finish
        archived = list((self.env.remote / "jony3" / "runs" / S.LEASE_STALE_DIRNAME).iterdir())
        self.assertEqual(len(archived), 1)

    def test_only_one_of_many_concurrent_launches_wins(self):
        wins, losses = [], []

        def worker(index):
            lease = S.Lease(self.env.remote / "jony3" / "runs", self.env.sims["jony3"])
            try:
                lease.acquire(f"label-{index}", "s" * 64, "/nowhere", "jony3")
                wins.append(index)
            except S.LeaseHeld:
                losses.append(index)

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(16)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(len(wins), 1)
        self.assertEqual(len(losses), 15)

    def test_cross_host_scan_refuses_a_live_lease_elsewhere(self):
        other = S.Lease(self.env.remote / "jony4" / "runs", self.env.sims["jony4"])
        other.acquire("rival", "s" * 64, "/nowhere", "jony4")
        with self.assertRaises(S.StudyError) as caught:
            self.env.launch("lab1")
        self.assertIn("jony4 holds a solver lease", str(caught.exception))
        record = self.env.load_record()
        self.assertEqual(record["launch_state"], "failed_before_launch")
        self.assertEqual(self.env.snapshotter.pushes, [])
        self.assertEqual(other.read()["label"], "rival")                    # untouched

    def test_stale_lease_on_another_host_does_not_block(self):
        other = S.Lease(self.env.remote / "jony4" / "runs", self.env.sims["jony4"])
        other.acquire("old", "s" * 64, "/nowhere", "jony4")
        self.env.sims["jony4"].time += S.Lease.LAUNCH_TTL_SECONDS + 5
        self.env.launch("lab1")
        self.assertEqual(self.env.load_record()["launch_state"], "confirmed")
        self.assertEqual(other.read()["label"], "old")                      # left for its own host's reclaim

    def test_unreachable_host_fails_closed_unless_deliberately_ignored(self):
        self.env.transports["jony1"].fail_before["lease-scan"] = True
        with self.assertRaises(S.StudyError) as caught:
            self.env.launch("lab1")
        self.assertIn("fail closed", str(caught.exception))
        self.assertEqual(self.env.snapshotter.pushes, [])
        self.env.launch("lab2", ignore_unreachable=("jony1",))
        record = self.env.load_record("lab2")
        self.assertEqual(record["launch_state"], "confirmed")
        self.assertEqual(record["lease"]["unreachable_ignored"][0]["host"], "jony1")

    def test_cross_host_race_the_earlier_lease_wins(self):
        env = self.env
        real = env.transports["jony4"].agent
        state = {"n": 0}

        def agent(args, timeout=120):
            if args[0] == "lease-scan":
                state["n"] += 1
                if state["n"] == 2:       # a rival appears on jony4 after our scan, with an earlier lease
                    rival = S.Lease(env.remote / "jony4" / "runs", env.sims["jony4"])
                    lease, _ = rival.acquire("rival", "s" * 64, "/nowhere", "jony4")
                    lease["created_epoch"] = env.sims["jony3"].time - 500
                    S.atomic_write_json(rival.file, lease)
            return real(args, timeout)

        env.transports["jony4"].agent = agent
        with self.assertRaises(S.StudyError) as caught:
            env.launch("lab1")
        self.assertIn("Lost the solver-lease race", str(caught.exception))
        self.assertIsNone(S.Lease(env.remote / "jony3" / "runs", env.sims["jony3"]).read())   # ours released
        self.assertEqual(S.Lease(env.remote / "jony4" / "runs", env.sims["jony4"]).read()["label"], "rival")
        self.assertEqual(env.snapshotter.pushes, [])

    def test_cross_host_race_a_later_rival_must_yield(self):
        env = self.env
        real = env.transports["jony4"].agent
        state = {"n": 0}

        def agent(args, timeout=120):
            if args[0] == "lease-scan":
                state["n"] += 1
                if state["n"] == 2:
                    rival = S.Lease(env.remote / "jony4" / "runs", env.sims["jony4"])
                    lease, _ = rival.acquire("rival", "s" * 64, "/nowhere", "jony4")
                    lease["created_epoch"] = env.sims["jony3"].time + 500
                    S.atomic_write_json(rival.file, lease)
            return real(args, timeout)

        env.transports["jony4"].agent = agent
        env.launch("lab1")
        self.assertEqual(env.load_record()["launch_state"], "confirmed")


# ------------------------------------------------------------ launcher flow

class LauncherTests(Base):
    def test_successful_launch_record_matches_the_runner_protocol(self):
        record = self.launched()
        self.assertEqual(record["launch_state"], "confirmed")
        self.assertEqual([s["state"] for s in record["states"]],
                         ["intent", "host_selected", "lease_held", "snapshot_pushed", "launching",
                          "launched_unconfirmed", "confirmed"])
        self.assertEqual(record["label"], "lab1")
        self.assertIn(record["remote_host"], json.loads((self.env.root / "migration/hosts.json").read_text())["hosts"])
        self.assertTrue(Path(record["remote_directory"]).is_absolute())
        self.assertEqual(record["monitor_relative_path"], "logs/study_monitor.json")
        self.assertIsNone(record["container_id"])
        self.assertTrue(record["resource_unit"].startswith("dafoam-topology-study-lab1"))
        self.assertEqual(record["timing_comparable"], True)
        self.assertEqual(record["study"]["declared_case_count"], 4)
        frozen = record["frozen_inputs"]
        self.assertEqual(frozen["study_sha256"], S.sha256_file(self.env.root / self.env.study_path))
        self.assertEqual(frozen["policy_sha256"], self.env.manifest["policy"]["sha256"])
        self.assertEqual(frozen["image_id"], IMAGE_ID)
        self.assertEqual(frozen["seed_record_sha256"], S.sha256_file(self.env.root / SEED_RECORD))
        self.assertEqual(frozen["agent_sha256"], S.sha256_file(ROOT / "migration/topology/study.py"))
        self.assertEqual(len(frozen["source_tree_sha256"]), 64)
        self.assertEqual(len(record["case_input_hashes"]), 4)
        self.assertTrue(record["monitor_commands"])
        self.assertIn("--collect", record["collect_command"])
        self.assertEqual(record["snapshot"]["tree_sha256"], frozen["source_tree_sha256"])
        self.assertEqual(record["resource_limits"]["memory_cap_gib_selected"], 48)
        monitor = self.env.monitor()
        self.assertIn(monitor["status"], ("starting", "monitoring"))
        self.assertIs(monitor["oom_killed"], False)
        self.assertEqual((monitor["label"], monitor["case_dir"]), ("lab1", record["remote_directory"]))

    def test_driver_hashes_equal_the_launcher_hashes(self):
        record = self.launched()
        self.env.run_driver()
        for case_id, expected in record["case_input_hashes"].items():
            self.assertEqual(self.env.status(case_id)["input_hash"], expected)

    def test_intent_record_exists_before_any_external_mutation(self):
        seen = {}

        def selector(registry, manifest):
            path = self.env.record_path("lab1")
            seen["record"] = json.loads(path.read_text())
            seen["remote_mutations"] = [list(t.calls) for t in self.env.transports.values()]
            seen["pushes"] = list(self.env.snapshotter.pushes)
            return self.env.selector(registry, manifest)

        self.env.launcher(selector=selector).launch(self.env.study_path, "lab1", "logs/remote_lab1.json")
        self.assertEqual(seen["record"]["launch_state"], "intent")
        self.assertIn("launch_intent", seen["record"])
        self.assertEqual(seen["remote_mutations"], [[], [], []])
        self.assertEqual(seen["pushes"], [])

    def test_existing_record_is_never_overwritten_or_relaunched(self):
        self.launched()
        before = self.env.record_path("lab1").read_text()
        pushes = list(self.env.snapshotter.pushes)
        with self.assertRaises(S.StudyError) as caught:
            self.env.launch("lab1")
        self.assertEqual(caught.exception.code, 3)
        self.assertEqual(self.env.record_path("lab1").read_text(), before)
        self.assertEqual(self.env.snapshotter.pushes, pushes)

    def test_one_job_across_hosts_second_label_is_refused(self):
        self.launched("lab1")
        with self.assertRaises(S.StudyError):
            self.env.launch("lab2")
        self.assertEqual(self.env.load_record("lab2")["launch_state"], "failed_before_launch")
        self.assertEqual(len(self.env.snapshotter.pushes), 1)

    def test_no_eligible_host(self):
        self.env.selected = None
        with self.assertRaises(S.StudyError) as caught:
            self.env.launch("lab1")
        self.assertEqual(caught.exception.code, 4)
        record = self.env.load_record()
        self.assertEqual(record["launch_state"], "failed_before_launch")
        self.assertEqual(self.env.snapshotter.pushes, [])

    def test_mutable_source_and_pin_drift_are_refused_before_the_intent_record(self):
        self.env.immutable_ok = False
        with self.assertRaises(S.StudyError):
            self.env.launch("lab1")
        self.assertFalse(self.env.record_path("lab1").exists())
        self.env.immutable_ok = True
        (self.env.root / "launch.sh").write_text("#!/bin/sh\necho changed\n")
        with self.assertRaises(S.ManifestError):
            self.env.launch("lab2")
        self.assertFalse(self.env.record_path("lab2").exists())
        self.assertEqual(self.env.snapshotter.pushes, [])

    def test_source_changing_between_validation_and_push_is_refused(self):
        launcher = self.env.launcher()
        original = launcher._push

        def push_after_edit(ctx, data, label, host, remote_dir, transport):
            write(self.env.root / "post/prepare.py", "print('edited after validation')\n")
            return original(ctx, data, label, host, remote_dir, transport)

        launcher._push = push_after_edit
        with self.assertRaises(S.StudyError) as caught:
            launcher.launch(self.env.study_path, "lab1", "logs/remote_lab1.json")
        self.assertIn("changed between validation and the snapshot", str(caught.exception))
        self.assertEqual(self.env.snapshotter.pushes, [])
        self.assertEqual(self.env.load_record()["launch_state"], "failed_before_launch")

    def test_agent_source_must_match_the_snapshot(self):
        (self.env.root / "migration/topology/study.py").write_text("# stale copy\n")
        with self.assertRaises(S.StudyError) as caught:
            self.env.launch("lab1")
        self.assertIn("differs from the pinned source", str(caught.exception))

    def test_snapshot_size_cap(self):
        manifest = copy.deepcopy(self.env.manifest)
        launcher = self.env.launcher()
        real = launcher.snapshot_manifest

        def big(**extra):
            data = real(**extra)
            data["files"][0]["bytes"] = 25 * 2**30
            return data

        launcher.snapshot_manifest = big
        with self.assertRaises(S.StudyError) as caught:
            launcher.launch(self.env.study_path, "lab1", "logs/remote_lab1.json")
        self.assertIn("max_snapshot_gib", str(caught.exception))

    def test_study_must_be_a_versioned_snapshot_visible_file(self):
        write(self.env.root / "logs/x/study.json", json.dumps(self.env.manifest))
        with self.assertRaises(S.StudyError):
            self.env.launcher().launch("logs/x/study.json", "lab1", "logs/remote_lab1.json")
        with self.assertRaises(S.StudyError):
            self.env.launcher().launch("../outside.json", "lab1", "logs/remote_lab1.json")

    def test_record_must_live_under_logs_and_label_must_be_valid(self):
        with self.assertRaises(S.StudyError):
            self.env.launcher().launch(self.env.study_path, "lab1", "elsewhere/rec.json")
        with self.assertRaises(S.StudyError):
            self.env.launch("bad label!")

    # --- infrastructure failures
    def test_push_failure_before_launch_releases_the_lease_and_preserves_remote_data(self):
        self.env.snapshotter.fail = subprocess.CalledProcessError(1, "scp", stderr="Connection reset")
        with self.assertRaises(S.StudyError) as caught:
            self.env.launch("lab1")
        self.assertIn("Infrastructure failure before launch", str(caught.exception))
        record = self.env.load_record()
        self.assertEqual(record["launch_state"], "failed_before_launch")
        self.assertTrue(record["remote_data_preserved"])
        self.assertIsNone(S.Lease(self.env.remote / "jony3" / "runs", self.env.sims["jony3"]).read())

    def test_seed_record_copy_failure(self):
        self.env.transports["jony3"].fail_before["put"] = True
        with self.assertRaises(S.StudyError):
            self.env.launch("lab1")
        self.assertEqual(self.env.load_record()["launch_state"], "failed_before_launch")
        self.assertEqual(self.env.sims["jony3"].units, {})

    def test_remote_verification_failure_blocks_the_start(self):
        launcher = self.env.launcher()
        original = launcher._push

        def tampering_push(ctx, data, label, host, remote_dir, transport):
            original(ctx, data, label, host, remote_dir, transport)
            (Path(remote_dir) / "post/prepare.py").write_text("print('tampered on host')\n")

        launcher._push = tampering_push
        with self.assertRaises(S.StudyError) as caught:
            launcher.launch(self.env.study_path, "lab1", "logs/remote_lab1.json")
        self.assertIn("modified", str(caught.exception.details) + str(caught.exception))
        record = self.env.load_record()
        self.assertEqual(record["launch_state"], "failed_before_launch")
        self.assertFalse((Path(record["remote_directory"]) / S.LAUNCH_MARKER).exists())
        self.assertEqual(self.env.sims["jony3"].units, {})

    def test_launch_disconnect_before_remote_start_is_uncertain_and_resume_starts_once(self):
        self.env.transports["jony3"].fail_before["start"] = True
        with self.assertRaises(S.StudyError) as caught:
            self.env.launch("lab1")
        self.assertEqual(caught.exception.code, 7)
        record = self.env.load_record()
        self.assertEqual(record["launch_state"], "uncertain")
        self.assertIn("--resume-record", record["reconcile"])
        self.assertEqual(self.env.sims["jony3"].units, {})
        del self.env.transports["jony3"].fail_before["start"]
        self.env.launcher().resume("logs/remote_lab1.json", self.env.study_path)
        record = self.env.load_record()
        self.assertEqual(record["launch_state"], "confirmed")
        self.assertEqual(len(self.env.sims["jony3"].units), 1)
        self.assertEqual(record["resumes"][-1]["state"], "started_after_uncertain")

    def test_launch_disconnect_after_remote_start_is_adopted_without_a_second_launch(self):
        self.env.transports["jony3"].fail_after["start"] = True
        with self.assertRaises(S.StudyError) as caught:
            self.env.launch("lab1")
        self.assertEqual(caught.exception.code, 7)
        self.assertEqual(self.env.load_record()["launch_state"], "uncertain")
        self.assertEqual(len(self.env.sims["jony3"].units), 1)
        del self.env.transports["jony3"].fail_after["start"]
        runs = [c for c in self.env.sims["jony3"].calls if c[0] == "systemd-run"]
        self.env.launcher().resume("logs/remote_lab1.json", self.env.study_path)
        record = self.env.load_record()
        self.assertEqual(record["launch_state"], "confirmed")
        self.assertEqual(record["resumes"][-1]["state"], "adopted")
        self.assertEqual([c for c in self.env.sims["jony3"].calls if c[0] == "systemd-run"], runs)
        self.assertEqual(len(self.env.sims["jony3"].units), 1)
        self.assertEqual(record["resource_unit"], next(iter(self.env.sims["jony3"].units)))

    def test_confirmation_failure_is_uncertain_then_reconciled(self):
        self.env.transports["jony3"].fail_before["status"] = True
        with self.assertRaises(S.StudyError) as caught:
            self.env.launch("lab1")
        self.assertEqual(caught.exception.code, 7)
        del self.env.transports["jony3"].fail_before["status"]
        self.env.launcher().resume("logs/remote_lab1.json", self.env.study_path)
        self.assertEqual(self.env.load_record()["launch_state"], "confirmed")
        self.assertEqual(len(self.env.sims["jony3"].units), 1)

    def test_monitor_that_does_not_match_the_launch_is_uncertain(self):
        launcher = self.env.launcher()
        transport = self.env.transports["jony3"]
        real = transport.agent

        def agent(args, timeout=120):
            code, payload = real(args, timeout)
            if args[0] == "status" and payload["monitor"]:
                payload["monitor"]["label"] = "someone-else"
            return code, payload

        transport.agent = agent
        with self.assertRaises(S.StudyError) as caught:
            launcher.launch(self.env.study_path, "lab1", "logs/remote_lab1.json")
        self.assertEqual(caught.exception.code, 7)

    # --- resume
    def test_resume_refuses_a_running_driver_and_launches_no_duplicate(self):
        self.launched()
        units = dict(self.env.sims["jony3"].units)
        with self.assertRaises(S.StudyError) as caught:
            self.env.launcher().resume("logs/remote_lab1.json", self.env.study_path)
        self.assertIn("still running", str(caught.exception))
        self.assertEqual(self.env.sims["jony3"].units, units)
        self.assertEqual(self.env.load_record()["resumes"][-1]["state"], "refused_still_running")

    def test_resume_after_driver_crash_restarts_the_driver_once_with_resume(self):
        record = self.launched()
        sim = self.env.sims["jony3"]
        self.env.run_driver(finish_unit=False)                              # driver gets to the end...
        monitor = self.env.monitor()
        monitor.update(status="monitoring", exit_code=None)                  # ...but the host "crashed" before finishing
        (self.env.remote_dir() / S.MONITOR_RELATIVE_PATH).write_text(json.dumps(monitor))
        sim.units[record["resource_unit"]] = "inactive"
        sim.time += S.Lease.DRIVER_STALE_SECONDS + 10
        self.env.launcher().resume("logs/remote_lab1.json", self.env.study_path)
        after = self.env.load_record()
        self.assertEqual(after["launch_state"], "confirmed")
        self.assertEqual(after["resumes"][-1]["state"], "relaunched")
        self.assertEqual(len(sim.units), 2)
        self.assertNotEqual(after["resource_unit"], record["resource_unit"])
        started = [c for c in sim.calls if c[0] == "systemd-run"][-1]
        self.assertIn("--resume", started)
        code, _ = self.env.run_driver(resume=True)                           # completed cases are reused
        self.assertEqual(code, 0)

    def test_resume_of_a_finished_study_does_nothing(self):
        self.completed()
        units = dict(self.env.sims["jony3"].units)
        self.env.launcher().resume("logs/remote_lab1.json", self.env.study_path)
        self.assertEqual(self.env.sims["jony3"].units, units)
        self.assertEqual(self.env.load_record()["resumes"][-1]["state"], "already_terminal")

    def test_resume_after_a_failure_may_continue_within_the_declared_budget(self):
        self.launched()
        self.env.sim().outcomes["c_use"] = [{"exit": 1}]
        self.env.sim().outcomes["c_use"] += [{"exit": 1}]
        self.assertEqual(self.env.run_driver()[0], 5)
        self.env.launcher().resume("logs/remote_lab1.json", self.env.study_path)
        self.assertEqual(self.env.load_record()["resumes"][-1]["state"], "relaunched")

    def test_resume_refuses_unknown_driver_state_fail_closed(self):
        self.launched()
        self.env.sims["jony3"].systemctl_down = True
        with self.assertRaises(S.StudyError) as caught:
            self.env.launcher().resume("logs/remote_lab1.json", self.env.study_path)
        self.assertEqual(caught.exception.code, 6)
        self.assertEqual(self.env.load_record()["resumes"][-1]["state"], "refused_unknown")

    def test_resume_requires_the_same_frozen_study_and_inputs(self):
        self.launched()
        sim = self.env.sims["jony3"]
        sim.units[next(iter(sim.units))] = "inactive"
        sim.time += 10000
        other = copy.deepcopy(self.env.manifest)
        other["version"] = "1.0.1"
        self.env.write_study(other)
        with self.assertRaises(S.StudyError) as caught:
            self.env.launcher().resume("logs/remote_lab1.json", self.env.study_path)
        self.assertIn("same frozen study", str(caught.exception))
        self.assertEqual(len([c for c in sim.calls if c[0] == "systemd-run"]), 1)

    def test_resume_refuses_dry_run_and_never_started_records(self):
        launcher = self.env.launcher()
        path, _ = launcher.dry_run(self.env.study_path, "lab1", "logs/remote_lab1.json")
        with self.assertRaises(S.StudyError):
            launcher.resume(str(path.relative_to(self.env.root)), self.env.study_path)
        self.env.selected = None
        with self.assertRaises(S.StudyError):
            self.env.launch("lab2")
        with self.assertRaises(S.StudyError) as caught:
            launcher.resume("logs/remote_lab2.json", self.env.study_path)
        self.assertIn("never pushed a snapshot", str(caught.exception))

    def test_resume_of_an_absent_record(self):
        with self.assertRaises((S.StudyError, OSError)):
            self.env.launcher().resume("logs/remote_missing.json", self.env.study_path)

    def test_resume_uses_the_immutable_remote_snapshot_not_the_moved_working_tree(self):
        self.launched()
        sim = self.env.sims["jony3"]
        sim.units[next(iter(sim.units))] = "inactive"
        sim.time += 10000
        write(self.env.root / "post/prepare.py", "print('edited locally after the launch')\n")
        self.env.launcher().resume("logs/remote_lab1.json", self.env.study_path)
        self.assertEqual(self.env.load_record()["launch_state"], "confirmed")

    def test_resume_refuses_a_snapshot_modified_on_the_host(self):
        self.launched()
        sim = self.env.sims["jony3"]
        sim.units[next(iter(sim.units))] = "inactive"
        sim.time += 10000
        (self.env.remote_dir() / "post/prepare.py").write_text("print('edited')\n")
        units = len(sim.units)
        with self.assertRaises(S.StudyError):
            self.env.launcher().resume("logs/remote_lab1.json", self.env.study_path)
        self.assertEqual(len(sim.units), units)

    def test_transport_failure_while_reconciling_changes_nothing(self):
        self.launched()
        self.env.transports["jony3"].fail_before["status"] = True
        with self.assertRaises(S.StudyError):
            self.env.launcher().resume("logs/remote_lab1.json", self.env.study_path)
        self.assertEqual(self.env.load_record()["resumes"][-1]["state"], "transport_failure")
        self.assertEqual(len(self.env.sims["jony3"].units), 1)

    # --- dry run
    def test_dry_run_mutates_nothing_external(self):
        def boom(host):
            raise AssertionError("dry run must not contact a host")

        launcher = self.env.launcher(transport_factory=boom,
                                     selector=lambda r, m: (_ for _ in ()).throw(AssertionError("no probe")))
        path, data = launcher.dry_run(self.env.study_path, "lab1", "logs/remote_lab1.json")
        self.assertEqual(path.name, "remote_lab1_dry_run.json")
        self.assertFalse(self.env.record_path("lab1").exists())
        self.assertEqual(self.env.snapshotter.pushes, [])
        self.assertTrue(data["dry_run"] and data["remote_mutation"] is False and data["docker_started"] is False)
        self.assertEqual(len(data["cases_ordered"]), 4)
        self.assertEqual(data["resource_limits"]["job_budget_seconds"], 7200)
        self.assertTrue(data["planned_sequence"])
        self.assertEqual(data["case_input_hashes"]["c_use"], data["cases_ordered"][2]["input_hash"])

    def test_dry_run_can_probe_hosts_read_only(self):
        _, data = self.env.launcher().dry_run(self.env.study_path, "lab1", "logs/remote_lab1.json", probe_hosts=True)
        self.assertEqual(data["host_selection_probe"]["choice"]["host"], "jony3")
        self.assertEqual(self.env.snapshotter.pushes, [])
        self.assertEqual([t.calls for t in self.env.transports.values()], [[], [], []])

    def test_dry_run_hashes_match_a_real_launch(self):
        _, data = self.env.launcher().dry_run(self.env.study_path, "lab1", "logs/remote_lab1.json")
        record = self.launched("lab2")
        self.assertEqual(data["case_input_hashes"], record["case_input_hashes"])
        self.assertEqual(data["frozen_inputs"]["source_tree_sha256"], record["frozen_inputs"]["source_tree_sha256"])

    # --- CLI
    def test_cli_argument_contract_and_exit_codes(self):
        launcher = self.env.launcher()
        with patch.object(L.Launcher, "__init__", lambda *a, **k: None):
            pass
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = CLI.main(["--study", self.env.study_path, "--label", "lab1", "--record", "logs/remote_lab1.json"],
                            launcher=launcher)
        self.assertEqual(code, 0)
        self.assertTrue(self.env.record_path("lab1").is_file())
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = CLI.main(["--study", self.env.study_path, "--label", "lab1", "--record", "logs/remote_lab1.json"],
                            launcher=launcher)
        self.assertEqual(code, 3)
        self.assertIn("choose a new label", err.getvalue())

    def test_cli_rejects_invalid_mode_combinations(self):
        for argv in ([], ["--study", "s.json"], ["--study", "s.json", "--label", "x"],
                     ["--resume-record", "r.json"], ["--collect", "r.json", "--study", "s.json"],
                     ["--resume-record", "r.json", "--study", "s.json", "--dry-run"],
                     ["--collect", "r.json", "--label", "x", "--record", "r.json"]):
            with self.subTest(argv=argv), contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as caught:
                    CLI.main(argv, launcher=object())
                self.assertEqual(caught.exception.code, 2)

    def test_cli_dry_run_and_error_codes(self):
        launcher = self.env.launcher()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = CLI.main(["--study", self.env.study_path, "--label", "lab1", "--record", "logs/remote_lab1.json",
                             "--dry-run"], launcher=launcher)
        self.assertEqual(code, 0)
        summary = json.loads(out.getvalue())
        self.assertEqual((summary["cases"], summary["remote_mutation"]), (4, False))
        self.env.selected = None
        with contextlib.redirect_stderr(io.StringIO()):
            code = CLI.main(["--study", self.env.study_path, "--label", "lab9", "--record", "logs/remote_lab9.json"],
                            launcher=launcher)
        self.assertEqual(code, 4)
        self.env.selected = "jony3"
        self.env.transports["jony3"].fail_before["start"] = True
        with contextlib.redirect_stderr(io.StringIO()):
            code = CLI.main(["--study", self.env.study_path, "--label", "lab8", "--record", "logs/remote_lab8.json"],
                            launcher=launcher)
        self.assertEqual(code, 7)


# ---------------------------------------------------------------- collector

class CollectorTests(Base):
    def snapshot_remote(self, root):
        return {str(p.relative_to(root)): S.sha256_file(p) for p in sorted(Path(root).rglob("*")) if p.is_file()}

    def test_collect_is_read_only_hashed_and_compact(self):
        self.completed()
        root = self.env.remote_dir()
        write(root / self.env.status("c_base")["attempts"][0]["workdir"] / "logs/pipeline.log",
              "\n".join(f"line {i}" for i in range(500)) + "\n")
        write(root / self.env.status("c_base")["attempts"][0]["workdir"] / "fields/U.json", "{}")
        before = self.snapshot_remote(root)
        for transport in self.env.transports.values():
            transport.calls.clear()
        destination, summary = self.env.launcher().collect("logs/remote_lab1.json")
        self.assertEqual(self.snapshot_remote(root), before)                  # nothing written remotely
        used = {c[0] for c in self.env.transports["jony3"].calls}
        self.assertLessEqual(used, {"status", "list-evidence", "read-tail"})
        self.assertTrue(summary["terminal"] and summary["complete"])
        self.assertEqual(summary["failures"], [])
        for item in summary["files"]:
            self.assertEqual(S.sha256_file(destination / item["path"]) if item["mode"] == "file"
                             else item["sha256"], item["sha256"])
        paths = {item["path"] for item in summary["files"]}
        self.assertIn("logs/study_monitor.json", paths)
        self.assertIn("study/checkpoint_registry.json", paths)
        self.assertTrue(any(p.endswith("results/c_base.json") for p in paths))
        self.assertFalse(any("checkpoints/mesh1" in p for p in paths))        # fields/checkpoints stay remote
        self.assertFalse(any(p.endswith("fields/U.json") for p in paths))
        tail = next(i for i in summary["files"] if i["mode"] == "tail")
        self.assertEqual(len((destination / tail["path"]).read_text().splitlines()), 50)
        self.assertIn("line 499", (destination / tail["path"]).read_text())
        self.assertTrue((destination / "collection.json").is_file())

    def test_collect_detects_corruption_in_transit(self):
        self.completed()
        self.env.transports["jony3"].get_corrupt.add("results/c_base.json")
        _, summary = self.env.launcher().collect("logs/remote_lab1.json")
        self.assertTrue(summary["failures"])
        self.assertEqual(summary["failures"][0]["reason"], "sha256_mismatch_after_copy")
        self.assertFalse(summary["complete"])

    def test_collect_skips_files_over_the_cap_and_never_overwrites(self):
        self.completed()
        root = self.env.remote_dir()
        big = root / self.env.status("c_base")["attempts"][0]["workdir"] / "results/huge.json"
        write(big, "x" * (200000))
        _, summary = self.env.launcher().collect("logs/remote_lab1.json")
        self.assertTrue(any(s["path"].endswith("huge.json") for s in summary["skipped_over_cap"]))
        destination = self.env.root / "logs/analysis/adaptive_topology/lab1/collected"
        existing = next(destination.iterdir())
        with self.assertRaises(S.StudyError):
            self.env.launcher().collect("logs/remote_lab1.json", existing)

    def test_collect_of_a_running_study_is_not_complete(self):
        self.launched()
        _, summary = self.env.launcher().collect("logs/remote_lab1.json")
        self.assertFalse(summary["terminal"] or summary["complete"])

    def test_collect_with_unreachable_host_or_absent_record_changes_nothing(self):
        self.completed()
        self.env.transports["jony3"].fail_before["status"] = True
        with self.assertRaises(S.StudyError):
            self.env.launcher().collect("logs/remote_lab1.json")
        self.assertFalse((self.env.root / "logs/analysis/adaptive_topology").exists())
        with self.assertRaises((S.StudyError, OSError)):
            self.env.launcher().collect("logs/remote_none.json")
        self.assertFalse((self.env.root / "logs/analysis/adaptive_topology").exists())

    def test_collect_refuses_a_monitor_of_another_study(self):
        self.completed()
        monitor = self.env.monitor()
        monitor["label"] = "other"
        (self.env.remote_dir() / S.MONITOR_RELATIVE_PATH).write_text(json.dumps(monitor))
        with self.assertRaises(S.StudyError):
            self.env.launcher().collect("logs/remote_lab1.json")

    def test_read_tail_cannot_escape_the_study(self):
        self.completed()
        with self.assertRaises(S.StudyError):
            S.read_tail(self.env.remote_dir(), "../../etc/passwd.log", 10)
        with self.assertRaises(S.StudyError):
            S.read_tail(self.env.remote_dir(), "migration/hosts.bin", 10)


# --------------------------------------------- real ssh transport and git guard

class FakeRun:
    def __init__(self, results):
        self.results, self.calls = list(results), []

    def __call__(self, argv, **kwargs):
        self.calls.append((list(argv), kwargs))
        result = self.results.pop(0)
        if isinstance(result, Exception):
            raise result
        return subprocess.CompletedProcess(argv, result[0], result[1], result[2])


class SshTransportTests(unittest.TestCase):
    def transport(self, results, args=("-o", "HostName=100.1.1.1", "jony4-anywhere")):
        runner_double = FakeRun(results)
        return L.SshTransport("jony4", list(args), runner=runner_double), runner_double

    def test_agent_command_is_batch_mode_bounded_quoted_and_pipes_the_agent(self):
        payload = json.dumps({"ok": True})
        transport, run = self.transport([(0, "noise\n" + payload + "\n", "")])
        code, data = transport.agent(["lease-scan", "--runs-root", "/runs/with space"])
        self.assertEqual((code, data), (0, {"ok": True}))
        argv, kwargs = run.calls[0]
        self.assertEqual(argv[:6], ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=20", "-o"])
        self.assertEqual(argv[-2], "jony4-anywhere")
        self.assertIn("HostName=100.1.1.1", argv)
        self.assertEqual(argv[-1], "python3 - lease-scan --runs-root '/runs/with space'")
        self.assertEqual(kwargs["input"], Path(S.__file__).read_text())
        self.assertGreater(kwargs["timeout"], 0)

    def test_connection_failures_timeouts_and_garbage_are_transport_errors(self):
        for result, needle in (((255, "", "Connection timed out"), "failed"), (subprocess.TimeoutExpired("ssh", 5), "timed out"),
                               (OSError("no ssh binary"), "could not run"), ((0, "not json", ""), "unparseable"),
                               ((0, "", ""), "unparseable")):
            with self.subTest(needle=needle):
                transport, _ = self.transport([result])
                with self.assertRaises(L.TransportError) as caught:
                    transport.agent(["status"])
                self.assertIn(needle, str(caught.exception))

    def test_remote_refusal_is_not_a_transport_error(self):
        transport, _ = self.transport([(6, json.dumps({"error": "lease held"}) + "\n", "")])
        with self.assertRaises(L.RemoteError) as caught:
            L.call(transport, ["lease-acquire"])
        self.assertEqual(caught.exception.returncode, 6)
        self.assertEqual(str(caught.exception), "lease held")

    def test_scp_failures(self):
        transport, run = self.transport([(1, "", "No route"), (0, "", ""), subprocess.TimeoutExpired("scp", 1)])
        with self.assertRaises(L.TransportError):
            transport.put("a", "/r/a")
        transport.get("/r/b", "b")
        self.assertEqual(run.calls[1][0][-2:], ["jony4-anywhere:/r/b", "b"])
        with self.assertRaises(L.TransportError):
            transport.get("/r/c", "c")


class GitGuardTests(unittest.TestCase):
    def git(self, root, *args):
        subprocess.run(["git", *args], cwd=root, check=True, capture_output=True,
                       env={**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
                            "GIT_COMMITTER_EMAIL": "t@t"})

    def test_immutable_reference_and_handoff_must_equal_the_commit(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write(root / "reference/analytic_cad/a.json", "{}")
            write(root / "handoff/manifest.json", "{}")
            write(root / "other.txt", "x")
            self.git(root, "init", "-q")
            self.git(root, "add", ".")
            self.git(root, "commit", "-qm", "init")
            self.assertTrue(L.git_immutable_clean(root))
            write(root / "other.txt", "changed")                       # unrelated edits do not matter
            self.assertTrue(L.git_immutable_clean(root))
            write(root / "reference/analytic_cad/a.json", '{"edited": true}')
            self.assertFalse(L.git_immutable_clean(root))
            self.git(root, "checkout", "--", "reference")
            write(root / "handoff/new_file.json", "{}")                # an untracked file in handoff/ also counts
            self.assertFalse(L.git_immutable_clean(root))


class EvidenceSafetyTests(Base):
    def test_symlinks_leading_out_of_the_study_are_never_collected(self):
        self.completed()
        root = self.env.remote_dir()
        workdir = root / self.env.status("c_base")["attempts"][0]["workdir"]
        secret = Path(self.temp.name) / "secret.json"
        secret.write_text('{"secret": true}')
        os.symlink(secret, workdir / "results/leak.json")
        listing = S.list_evidence(root, self.env.manifest)
        self.assertFalse(any(e["path"].endswith("leak.json") for e in listing["eligible"]))
        self.assertTrue(any(s["path"].endswith("leak.json") and s["reason"] == "outside_study" for s in listing["skipped"]))

    def test_lease_with_launch_marker_but_no_monitor_is_not_reclaimed(self):
        sim = self.env.sims["jony3"]
        runs = self.env.remote / "jony3" / "runs"
        remote = self.env.remote / "jony3" / "orphan"
        write(remote / S.LAUNCH_MARKER, "{}")
        lease = S.Lease(runs, sim)
        lease.acquire("a", "s" * 64, str(remote), "jony3")
        sim.time += 100000
        self.assertEqual(lease.scan()["verdict"], "unknown")
        with self.assertRaises(S.LeaseHeld):
            lease.acquire("b", "s" * 64, "/x", "jony3")


# -------------------------------------------- the real task runner's protocol

class RunnerProtocolTests(Base):
    """The real tasks/adaptive_topology/runner.py probe_job reads the monitor this tooling writes."""

    def runner_for(self, label="lab1"):
        root = Path(tempfile.mkdtemp(dir=self.temp.name, prefix="runner_ws_"))
        write(root / "migration/hosts.json", json.dumps({"hosts": {"jony3": {"ssh_target": "jony3", "ssh_options": []}}}))
        package = root / runner.PACKAGE
        package.mkdir(parents=True)
        write(package / "common.md", "x")
        write(package / "policy.json", "{}")
        task = {"id": "T01", "title": "job", "kind": "job", "model": None, "effort": None, "depends_on": [],
                "command": ["launcher", "{label}", "{record}"], "accept_exit_codes": [0, 4],
                "acceptance": [{"id": "finished", "description": "done"}]}
        write(package / "plan.json", json.dumps({"id": "p", "schema_version": 1, "state_directory": "logs/tasks/adaptive_topology",
                                                  "tasks": [task]}))
        r = runner.Runner(root)
        active = r.make_active(task)
        directory = root / active["directory"]
        directory.mkdir(parents=True)
        # Use the launcher's own record, relabelled to the runner's attempt label.
        record = self.env.load_record(label)
        record["label"] = active["label"]
        write(root / active["launch_record"], json.dumps(record))
        monitor_path = Path(record["remote_directory"]) / S.MONITOR_RELATIVE_PATH
        monitor = json.loads(monitor_path.read_text())
        monitor["label"] = active["label"]
        monitor_path.write_text(json.dumps(monitor))
        return r, task, active

    def probe(self, r, task, active, require_success=True):
        def fake_run(command, **kwargs):
            script = __import__("shlex").split(command[-1])[2]
            return REAL_RUN([sys.executable, "-c", script], capture_output=True, text=True)

        with patch.object(runner.subprocess, "run", side_effect=fake_run):
            return r.probe_job(task, active, require_success)

    def test_finished_driver_is_accepted(self):
        self.completed()
        r, task, active = self.runner_for()
        data = self.probe(r, task, active)
        self.assertEqual((data["status"], data["exit_code"], data["oom_killed"]), ("finished", 0, False))

    def test_exit_4_diagnostic_is_accepted_as_execution_only(self):
        self.launched()
        self.env.sim().outcomes["c_base"] = [{"exit": 4}]
        self.env.run_driver()
        r, task, active = self.runner_for()
        self.assertEqual(self.probe(r, task, active)["exit_code"], 4)

    def test_nonterminal_monitor_never_counts_as_completion(self):
        self.launched()
        r, task, active = self.runner_for()
        with self.assertRaises(runner.TaskError) as caught:
            self.probe(r, task, active)
        self.assertEqual(caught.exception.code, runner.RUNNING)

    def test_failures_are_not_completion(self):
        for label, outcomes, exit_code in (("oom", [{"exit": 137, "oom": True}], 137), ("fail", [{"exit": 1}] * 2, 5),
                                           ("timeout", [{"hang": True}] * 2, 124)):
            with self.subTest(kind=label):
                env = Env(self.temp.name + "/" + label)
                self.env = env
                env.launch("lab1")
                env.sim().outcomes["c_use"] = outcomes
                env.run_driver()
                r, task, active = self.runner_for()
                with self.assertRaises(runner.TaskError):
                    self.probe(r, task, active)
                self.assertEqual(env.monitor()["exit_code"], exit_code)

    def test_absent_monitor_or_wrong_identity_fails_closed(self):
        self.launched()
        r, task, active = self.runner_for()
        monitor = Path(self.env.load_record()["remote_directory"]) / S.MONITOR_RELATIVE_PATH
        data = json.loads(monitor.read_text())
        monitor.write_text(json.dumps({**data, "label": "another-study"}))
        with self.assertRaises(runner.TaskError):
            self.probe(r, task, active)
        monitor.write_text(json.dumps({**data, "case_dir": "/somewhere/else"}))
        with self.assertRaises(runner.TaskError):
            self.probe(r, task, active)
        monitor.unlink()
        with self.assertRaises(runner.TaskError):
            self.probe(r, task, active)


class AgentCliTests(Base):
    """The agent runs as `python3 - subcommand ...` on the host; exercise that exact path in a subprocess."""

    def test_agent_runs_from_stdin_like_over_ssh(self):
        self.launched()
        root = str(self.env.remote_dir())
        source = Path(S.__file__).read_text()
        done = subprocess.run([sys.executable, "-", "verify-source", "--root", root], input=source,
                              capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        payload = json.loads(done.stdout.strip().splitlines()[-1])
        self.assertEqual(payload["files"], len(json.loads((Path(root) / S.SNAPSHOT_MANIFEST).read_text())["files"]))
        done = subprocess.run([sys.executable, "-", "validate", "--root", root, "--study", self.env.study_path,
                               "--seed-record", f"{SEED}={root}/{S.SEED_RECORD_REMOTE}"], input=source,
                              capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        (Path(root) / "post/prepare.py").write_text("print('x')\n")
        done = subprocess.run([sys.executable, "-", "verify-source", "--root", root], input=source,
                              capture_output=True, text=True)
        self.assertEqual(done.returncode, 6)
        self.assertIn("modified", json.loads(done.stdout.strip().splitlines()[-1])["error"])

    def test_study_module_is_stdlib_only(self):
        text = Path(S.__file__).read_text()
        imports = {line.split()[1].split(".")[0] for line in text.splitlines() if line.startswith(("import ", "from "))
                   and not line.startswith("from __future__")}
        stdlib = set(sys.stdlib_module_names) if hasattr(sys, "stdlib_module_names") else imports
        self.assertTrue(imports <= stdlib, imports - stdlib)


if __name__ == "__main__":
    unittest.main()
