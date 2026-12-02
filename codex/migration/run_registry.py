#!/usr/bin/env python3
"""Index of the run snapshots on a solver host (default jony3). Read-only.

    run_registry.py [--host jony3] [--json] [--write-local PATH] [--update-remote]
    run_registry.py --retention-plan [--host jony3] [--json]

One SSH call runs a collector (python3 on the host, stdin) that only reads:
snapshot directory, created time (from the directory name), the experiment and
commit of logs/source_snapshot.json, container exit state (final_docker_inspect*
.json, else `docker inspect` when the container still exists), the resource
watchdog status, the validated CL of remesh_validation/validation.json, `du -sk`
and the large subdirectories. The table also says whether compact evidence is
already under logs/analysis/ locally.

`--update-remote` writes the resulting index to <runs_root>/index.json on the
host (one `cat >` of that file; the only write this tool can make).
`--retention-plan` only PROPOSES what could be removed from finished snapshots
(processor*, dRdWColoring_*, cold_start_seed, incoming_branch_source,
branch_source) and never deletes anything: it prints sizes and the keep list.
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import re
import shlex
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "migration"))
import solver_hosts  # noqa: E402

SNAPSHOT_RE = re.compile(r"^(?P<slug>.+)-(?P<stamp>\d{8}T\d{6}Z)$")
PREFIX = "multi-element-"
LARGE_PATTERNS = ["processor*", "dRdWColoring_*", "cold_start_seed", "incoming_branch_source", "branch_source"]
KEEP = ["case_state", "CAD/FFD (cad/, FFD/)", "reports", "logs"]
# Never propose removal while a snapshot could still be used or is not finished.
# A policy rejection (exit 4) is a completed diagnostic once its evidence is local.
REMOVABLE_STATES = {"finished", "rejected"}
EVIDENCE_JSON_MAX_BYTES = 2 * 1024 * 1024

# Runs on the host: stdlib only, read-only.
REMOTE_COLLECTOR = r'''
import glob, json, os, subprocess, sys
root, patterns = sys.argv[1], json.loads(sys.argv[2])
if not os.path.isdir(root):
    print(json.dumps({"runs_root": root, "snapshots": [], "runs_root_missing": True}))
    sys.exit(0)
def load(path):
    try:
        with open(path) as f:
            return json.load(f)
    except Exception:
        return None
def du(path):
    try:
        out = subprocess.run(["du", "-sk", path], capture_output=True, text=True).stdout.split()
        return int(out[0]) * 1024
    except Exception:
        return None
out = {"runs_root": root, "snapshots": []}
for name in sorted(os.listdir(root)):
    d = os.path.join(root, name)
    if not (os.path.isdir(d) and name.startswith("multi-element-")):
        continue
    logs = os.path.join(d, "logs")
    rec = {"name": name, "source_snapshot": None, "watchdog": None, "inspect": None,
           "inspect_file": None, "container_id": None, "validation": None,
           "validation_file": None, "size_bytes": du(d), "large_dirs": []}
    ss = load(os.path.join(logs, "source_snapshot.json"))
    if ss:
        rec["source_snapshot"] = {k: ss.get(k) for k in ("created_at", "source_commit", "includes_uncommitted_changes", "experiment")}
    rec["watchdog"] = load(os.path.join(logs, "resource_watchdog.json"))
    try:
        rec["container_id"] = open(os.path.join(logs, "container.id")).read().strip()
    except Exception:
        pass
    for f in sorted(glob.glob(os.path.join(logs, "final_docker_inspect*.json"))):
        data = load(f)
        if data:
            rec["inspect"] = data[0] if isinstance(data, list) and data else data
            rec["inspect_file"] = os.path.basename(f)
            if isinstance(rec["inspect"], dict):
                rec["inspect"] = {"State": rec["inspect"].get("State")}
            break
    if rec["inspect"] is None and rec["container_id"]:
        try:
            r = subprocess.run(["docker", "inspect", rec["container_id"]], capture_output=True, text=True)
            if r.returncode == 0:
                data = json.loads(r.stdout)
                rec["inspect"] = {"State": data[0].get("State")}
                rec["inspect_file"] = "docker inspect"
        except Exception:
            pass
    vals = sorted(glob.glob(os.path.join(d, "stages", "*", "*", "remesh_validation", "validation.json")))
    if not vals:
        vals = sorted(glob.glob(os.path.join(d, "stages", "*", "*", "remesh_validation", "candidates", "*", "validation.json")))
    if vals:
        v = load(vals[-1])
        if v:
            rec["validation"] = {k: v.get(k) for k in ("validated", "validated_cl", "optimizer_cl", "validation_tier")}
            rec["validation_file"] = os.path.relpath(vals[-1], d)
    for dirpath, dirnames, _ in os.walk(d):
        keep = []
        for dn in dirnames:
            if any(__import__("fnmatch").fnmatch(dn, p) for p in patterns):
                p = os.path.join(dirpath, dn)
                rec["large_dirs"].append({"path": os.path.relpath(p, d), "bytes": du(p)})
            else:
                keep.append(dn)
        dirnames[:] = keep
    out["snapshots"].append(rec)
print(json.dumps(out))
'''


def created_from_name(name):
    m = SNAPSHOT_RE.match(name)
    if not m:
        return None
    return datetime.strptime(m["stamp"], "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc).isoformat()


def slug_from_name(name):
    m = SNAPSHOT_RE.match(name)
    slug = m["slug"] if m else name
    return slug[len(PREFIX):] if slug.startswith(PREFIX) else slug


POLICY_REJECTION_EXIT = 4  # robust_validation_workflow.sh: remeshed baseline failed validation


def container_state(record):
    """Return (state, exit_code, oom).

    state: running | finished | rejected (policy exit 4) | failed | oom |
    removed (a container id is recorded but Docker no longer has it and no
    exit was recorded) | no_container (nothing was launched: dry run or
    mesh-only step) | unknown.
    """
    state = ((record.get("inspect") or {}).get("State")) or {}
    wd = record.get("watchdog") or {}
    if state:
        if state.get("Running"):
            return "running", None, False
        code = state.get("ExitCode")
        oom = bool(state.get("OOMKilled"))
    elif wd.get("status") in ("finished", "oom", "resource_stop", "stopped"):
        code, oom = wd.get("exit_code"), bool(wd.get("oom_killed"))
    elif wd.get("status") in ("running", "monitoring"):
        # A live monitor record with no container: the container was torn
        # down before it finished (e.g. the user manager stopped) and removed.
        return ("removed" if record.get("container_id") else "unknown"), None, False
    elif record.get("container_id"):
        return "removed", None, False
    else:
        return "no_container", None, False
    if oom:
        return "oom", code, True
    if code == 0:
        return "finished", 0, False
    if code == POLICY_REJECTION_EXIT:
        return "rejected", code, False
    return ("failed" if code is not None else "unknown"), code, False


def local_evidence(record, analysis_dir):
    """logs/analysis directories whose JSON records name this exact snapshot.

    Matching by the full snapshot name (not a slug prefix) keeps an aborted
    attempt's evidence from being credited to its relaunch.
    """
    name = record["name"]
    if not analysis_dir.is_dir():
        return []
    found = []
    for directory in sorted(p for p in analysis_dir.iterdir() if p.is_dir()):
        for candidate in (list(directory.glob("*.json")) + list(directory.glob("*/*.json"))
                          + list(directory.glob("*/*/*.json"))):
            try:
                if candidate.stat().st_size > EVIDENCE_JSON_MAX_BYTES:
                    continue
                if name in candidate.read_text(errors="ignore"):
                    found.append(directory.name)
                    break
            except OSError:
                continue
    return found


def summarize(record, analysis_dir):
    state, code, _ = container_state(record)
    snap = record.get("source_snapshot") or {}
    val = record.get("validation") or {}
    evidence = local_evidence(record, analysis_dir)
    large = record.get("large_dirs") or []
    return {
        "name": record["name"],
        "host": record.get("host"),
        "created": created_from_name(record["name"]),
        "experiment": snap.get("experiment"),
        "commit": (snap.get("source_commit") or "")[:7] or None,
        "uncommitted": snap.get("includes_uncommitted_changes"),
        "container": state,
        "exit_code": code,
        "watchdog": (record.get("watchdog") or {}).get("status"),
        "validated": val.get("validated"),
        "validated_cl": val.get("validated_cl"),
        "size_bytes": record.get("size_bytes"),
        "large_bytes": sum(d.get("bytes") or 0 for d in large),
        "local_evidence": evidence,
    }


def build_index(collected, analysis_dir):
    return {
        "schema_version": 1,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "runs_root": collected.get("runs_root"),
        "snapshots": [summarize(r, analysis_dir) for r in collected["snapshots"]],
    }


def protected_snapshots(registry):
    """Snapshot names that hold a registered seed checkpoint: never pruned."""
    names = set()
    for host in registry["hosts"].values():
        root = host.get("runs_root", registry["defaults"]["runs_root"]).rstrip("/") + "/"
        for path in host.get("seed_paths", {}).values():
            if path.startswith(root):
                names.add(path[len(root):].split("/", 1)[0])
    return names


def retention_plan(collected, analysis_dir, protected=()):
    """Proposal only. Finished or policy-rejected snapshots with local evidence;
    snapshots holding a registered seed checkpoint are protected entirely."""
    plan = []
    for record in collected["snapshots"]:
        state, _, _ = container_state(record)
        evidence = local_evidence(record, analysis_dir)
        large = sorted(record.get("large_dirs") or [], key=lambda d: -(d.get("bytes") or 0))
        total = sum(d.get("bytes") or 0 for d in large)
        if record["name"] in protected:
            verdict, reason = "protected", "holds the registered reference checkpoint (migration/hosts.json seed_paths)"
        elif state not in REMOVABLE_STATES:
            verdict, reason = "keep", f"container state is {state}, not finished/rejected"
        elif not evidence:
            verdict, reason = "keep", "no compact evidence under logs/analysis/ yet; collect it first"
        elif not large:
            verdict, reason = "nothing", "no large subdirectories"
        else:
            verdict, reason = "candidate", "finished, evidence collected locally"
        plan.append({"name": record["name"], "host": record.get("host"), "verdict": verdict, "reason": reason,
                     "size_bytes": record.get("size_bytes"), "reclaimable_bytes": total if verdict == "candidate" else 0,
                     "directories": large, "keep": KEEP})
    return plan


def human(n):
    if n is None:
        return "?"
    for unit in ("B", "KiB", "MiB", "GiB"):
        if n < 1024 or unit == "GiB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024


def table(index):
    multi = len({s.get("host") for s in index["snapshots"]}) > 1
    cols = (["host"] if multi else []) + ["snapshot", "created", "experiment", "commit", "container", "wd", "valid CL", "size", "evidence"]
    rows = []
    for s in index["snapshots"]:
        cl = f"{s['validated_cl']:.6f}" if isinstance(s["validated_cl"], (int, float)) else "-"
        if s["validated"] is False:
            cl += " (not validated)"
        exit_txt = s["container"] + (f"({s['exit_code']})" if s["exit_code"] not in (None, 0) else "")
        rows.append(([s.get("host") or "-"] if multi else []) +
                    [s["name"].removeprefix(PREFIX), (s["created"] or "")[:16], (s["experiment"] or "-")[:44],
                     (s["commit"] or "-") + ("+" if s["uncommitted"] else ""), exit_txt, s["watchdog"] or "-",
                     cl, human(s["size_bytes"]), ",".join(s["local_evidence"]) or "no"])
    widths = [max(len(c), *(len(r[i]) for r in rows)) if rows else len(c) for i, c in enumerate(cols)]
    fmt = "  ".join(f"{{:<{w}}}" for w in widths)
    return "\n".join([fmt.format(*cols), fmt.format(*("-" * w for w in widths))] + [fmt.format(*r) for r in rows])


def plan_text(plan):
    lines = ["Retention plan (proposal only; nothing is deleted). Always kept: " + ", ".join(KEEP) + "."]
    total = 0
    for p in plan:
        where = f"{p['host']}:" if p.get("host") else ""
        lines.append(f"\n{where}{p['name'].removeprefix(PREFIX)}  [{p['verdict']}] {p['reason']}  (snapshot {human(p['size_bytes'])})")
        groups = {}
        for d in p["directories"]:
            # Group by kind (processor*, cold_start_seed, ...) under the same parent.
            base = d["path"].rsplit("/", 1)[-1]
            kind = next((pat for pat in LARGE_PATTERNS if fnmatch.fnmatch(base, pat)), base)
            parent = d["path"].rsplit("/", 1)[0] if "/" in d["path"] else "."
            if kind == "cold_start_seed" or kind == "processor*":
                parent = "(any)" if kind == "processor*" else "candidates/*"
            g = groups.setdefault((parent, kind), [0, 0])
            g[0] += 1
            g[1] += d.get("bytes") or 0
        for (parent, kind), (count, size) in sorted(groups.items(), key=lambda kv: -kv[1][1]):
            mark = "remove?" if p["verdict"] == "candidate" else "keep   "
            lines.append(f"    {mark} {human(size):>10}  {kind} x{count}  [{parent}]")
        total += p["reclaimable_bytes"]
    lines.append(f"\nReclaimable if every candidate is accepted: {human(total)}")
    return "\n".join(lines)


def collect(registry, host, runs_root=None):
    runs_root = runs_root or registry["hosts"][host].get("runs_root", registry["defaults"]["runs_root"])
    cmd = ["ssh", *solver_hosts.ssh_args(registry, host), "python3", "-", shlex.quote(runs_root), shlex.quote(json.dumps(LARGE_PATTERNS))]
    result = subprocess.run(cmd, input=REMOTE_COLLECTOR, capture_output=True, text=True, timeout=600)
    if result.returncode != 0:
        raise SystemExit(f"collector failed on {host}: {result.stderr.strip()}")
    return json.loads(result.stdout)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--host", default=None, help="registry host, or 'all' (default: reference_host)")
    ap.add_argument("--retention-plan", action="store_true")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--write-local", metavar="PATH", help="also write the (combined) index JSON locally")
    ap.add_argument("--update-remote", action="store_true", help="write <runs_root>/index.json on each indexed host")
    args = ap.parse_args(argv)
    registry = solver_hosts.load_registry()
    hosts = list(registry["hosts"]) if args.host == "all" else [args.host or registry["reference_host"]]
    per_host = {}
    for host in hosts:
        try:
            collected = collect(registry, host)
        except (SystemExit, subprocess.TimeoutExpired) as error:
            print(f"warning: {host} skipped ({error})", file=sys.stderr)
            continue
        for record in collected["snapshots"]:
            record["host"] = host
        per_host[host] = collected
    combined = {"runs_root": {h: c["runs_root"] for h, c in per_host.items()},
                "snapshots": [r for c in per_host.values() for r in c["snapshots"]]}
    analysis_dir = ROOT / "logs/analysis"
    if args.retention_plan:
        plan = retention_plan(combined, analysis_dir, protected_snapshots(registry))
        print(json.dumps(plan, indent=2) if args.json else plan_text(plan))
        return 0
    index = build_index(combined, analysis_dir)
    index["hosts"] = list(per_host)
    index["protected"] = sorted(protected_snapshots(registry))
    text = json.dumps(index, indent=2) + "\n"
    if args.write_local:
        Path(args.write_local).write_text(text)
    if args.update_remote:
        for host, collected in per_host.items():
            if collected.get("runs_root_missing"):
                continue
            subset = dict(index, host=host, snapshots=[s for s in index["snapshots"] if s["host"] == host])
            cmd = ["ssh", *solver_hosts.ssh_args(registry, host), f"cat > '{collected['runs_root']}/index.json'"]
            subprocess.run(cmd, input=json.dumps(subset, indent=2) + "\n", text=True, check=True)
    print(text if args.json else table(index))
    return 0


if __name__ == "__main__":
    sys.exit(main())
