#!/usr/bin/env python3
"""Probe the solver hosts in migration/hosts.json and pick one for a run.

    solver_hosts.py probe [HOST ...] [--json]
    solver_hosts.py select --cores N --ram-gib G [--disk-gib D] [--seed NAME]
                           [--allow-shared] [--prefer HOST] [--host HOST] [--json]
    solver_hosts.py ssh-args HOST          # ssh options + target, one per line

Selection never launches anything. A host is eligible when it is reachable,
has Docker, the exact handoff image, a user systemd session that survives the
launching SSH session (linger, or a persistent login), enough available
RAM/disk/inodes and physical cores, the requested seed checkpoint, and no
running container of this case. Containers from other projects make the host
"shared": excluded unless --allow-shared, and never timing-comparable. The
memory cap for the run is derived from the host's available RAM.
"""

from __future__ import annotations

import argparse
import json
import math
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REGISTRY = ROOT / "migration/hosts.json"

PROBE_SCRIPT = r'''
set +e
export LC_ALL=C   # decimal points, not locale commas (jony3/jony4 run fr_FR)
img="$1"; prefix="$2"; shift 2
py=$(command -v python3)
cores=$(( $(lscpu | awk -F: '/^Core\(s\) per socket/{c=$2} /^Socket\(s\)/{s=$2} END{print c*s}') ))
mem=$(awk '/MemAvailable/{printf "%.2f", $2/1048576}' /proc/meminfo)
read -r _ _ _ _ _ < /proc/loadavg; load=$(cut -d" " -f1 /proc/loadavg)
disk=$(df -k "$HOME" | awk 'NR==2{printf "%.2f", $4/1048576}')
inodes=$(df -i "$HOME" | awk 'NR==2{print $4}')
docker_ok=false; image_id=""; running=""
if command -v docker >/dev/null && docker version --format '{{.Server.Version}}' >/dev/null 2>&1; then
    docker_ok=true
    image_id=$(docker image inspect --format '{{.Id}}' "$img" 2>/dev/null)
    running=$(docker ps --format '{{.Names}}' | paste -sd, -)
fi
systemd_ok=false; systemctl --user show-environment >/dev/null 2>&1 && systemd_ok=true
# Without linger the user manager, and with it the detached monitor unit whose
# ExecStopPost stops the container, exits when the last session closes. A
# persistent seat login (e.g. a desktop on tty2) keeps it alive instead.
linger=$(loginctl show-user "$(id -un)" -p Linger --value 2>/dev/null)
seat_sessions=$(loginctl list-sessions --no-legend 2>/dev/null | awk -v u="$(id -un)" '$3==u && $4 ~ /^seat/' | wc -l)
seeds=""
for s in "$@"; do [[ -d "$s/polyMesh" && -d "$s/0" ]] && seeds="$seeds,$s"; done
printf '{"hostname":"%s","logical_cpus":%s,"physical_cores":%s,"mem_available_gib":%s,"load1":%s,"disk_free_gib":%s,"inodes_free":%s,"docker_ok":%s,"image_id":"%s","running_containers":"%s","user_systemd":%s,"user_linger":%s,"seat_sessions":%s,"seed_dirs":"%s"}\n' \
    "$(hostname)" "$(nproc)" "$cores" "$mem" "$load" "$disk" "$inodes" "$docker_ok" "$image_id" "$running" "$systemd_ok" "$([[ $linger == yes ]] && echo true || echo false)" "${seat_sessions:-0}" "${seeds#,}"
'''


def load_registry(path=REGISTRY):
    return json.loads(Path(path).read_text())


def expected_image_id(registry):
    record = ROOT / registry["image_id_record"]
    return json.loads(record.read_text())["image"]["Id"]


def ssh_args(registry, name):
    host = registry["hosts"][name]
    return list(host.get("ssh_options", [])) + [host["ssh_target"]]


def seed_candidates(registry, name, seed):
    host = registry["hosts"][name]
    root = host.get("runs_root", registry["defaults"]["runs_root"])
    paths = []
    if seed and seed in host.get("seed_paths", {}):
        paths.append(host["seed_paths"][seed])
    if seed and seed in registry["seeds"]:
        paths.append(f"{root}/{registry['seeds'][seed]['portable_subdir']}")
    return paths


def probe_host(registry, name, seed=None, timeout=30):
    """Run the probe script on one host; unreachable hosts return reachable=false."""
    host = registry["hosts"][name]
    command = ["ssh", "-o", "BatchMode=yes", "-o", f"ConnectTimeout={timeout}", *ssh_args(registry, name),
               "bash -s -- " + " ".join(subprocess.list2cmdline([x]) for x in
                                        [registry["image"], registry["container_prefix"], *seed_candidates(registry, name, seed)])]
    try:
        result = subprocess.run(command, input=PROBE_SCRIPT, capture_output=True, text=True, timeout=timeout + 15)
    except subprocess.TimeoutExpired:
        return {"host": name, "reachable": False, "error": "timeout"}
    if result.returncode != 0 or not result.stdout.strip():
        return {"host": name, "reachable": False, "error": (result.stderr or "no output").strip()[-200:]}
    try:
        data = json.loads(result.stdout.strip().splitlines()[-1])
    except json.JSONDecodeError:
        return {"host": name, "reachable": False, "error": "unparseable probe output"}
    data.update({"host": name, "reachable": True,
                 "running_containers": [c for c in data["running_containers"].split(",") if c],
                 "seed_dirs": [s for s in data["seed_dirs"].split(",") if s]})
    return data


def probe_all(registry, names=None, seed=None):
    names = names or list(registry["hosts"])
    with ThreadPoolExecutor(max_workers=len(names)) as pool:
        return list(pool.map(lambda n: probe_host(registry, n, seed), names))


def memory_cap_gib(available_gib, defaults):
    cap = math.floor(available_gib * defaults["memory_cap_fraction_of_available"])
    return min(defaults["memory_cap_max_gib"], cap)


def evaluate(registry, probe, cores, ram_gib, disk_gib=None, seed=None, allow_shared=False):
    """Return (eligible, reasons, info) for one probe against the requirements."""
    defaults = registry["defaults"]
    prefix = registry["container_prefix"]
    reasons = []
    if registry.get("compute_host") and probe["host"] != registry["compute_host"]:
        reasons.append(f"computation host is pinned to {registry['compute_host']}")
    if not probe.get("reachable"):
        return False, [f"unreachable: {probe.get('error', '')}"], {}
    if not probe["docker_ok"]:
        reasons.append("docker unavailable")
    if probe["image_id"] != expected_image_id(registry):
        reasons.append("exact solver image missing" if not probe["image_id"] else "solver image ID differs")
    if not probe["user_systemd"]:
        reasons.append("no user systemd session (resource monitor)")
    elif probe.get("user_linger") is False and not probe.get("seat_sessions"):
        reasons.append("user systemd stops when the launching SSH session ends (no linger, no persistent "
                       "login), killing the monitor and its container; run `loginctl enable-linger` on the host")
    if probe["physical_cores"] < cores:
        reasons.append(f"{probe['physical_cores']} physical cores < {cores} ranks")
    if probe["mem_available_gib"] < ram_gib:
        reasons.append(f"{probe['mem_available_gib']} GiB available < {ram_gib} GiB required")
    min_disk = disk_gib if disk_gib is not None else defaults["min_free_disk_gib"]
    if probe["disk_free_gib"] < min_disk:
        reasons.append(f"{probe['disk_free_gib']} GiB free disk < {min_disk} GiB")
    if probe["inodes_free"] < defaults["min_free_inodes"]:
        reasons.append("too few free inodes")
    own = [c for c in probe["running_containers"] if c.startswith(prefix)]
    others = [c for c in probe["running_containers"] if not c.startswith(prefix)]
    if own:
        reasons.append("this case is already running: " + ",".join(own))
    if others and not allow_shared:
        reasons.append("busy with other containers: " + ",".join(others) + " (ALLOW_SHARED_HOST=1 to share)")
    seed_state = probe["seed_dirs"][0] if probe["seed_dirs"] else None
    if seed and not seed_state:
        reasons.append(f"seed checkpoint '{seed}' not present")
    cap = memory_cap_gib(probe["mem_available_gib"], defaults)
    if cap < max(defaults["memory_cap_min_gib"], ram_gib):
        reasons.append(f"derived memory cap {cap} GiB too small")
    info = {"shared_with": others, "memory_cap_gib": cap, "seed_state": seed_state,
            "timing_comparable": probe["host"] == registry["reference_host"] and not others,
            "idle_cores": max(0.0, probe["physical_cores"] - float(probe["load1"]))}
    return not reasons, reasons, info


def rank_key(registry, probe, info, prefer):
    # Lower sorts first: explicit preference, timing-comparable reference host,
    # not shared, more idle cores, more free RAM.
    return (0 if probe["host"] == prefer else 1,
            0 if info["timing_comparable"] else 1,
            len(info["shared_with"]),
            -info["idle_cores"],
            -probe["mem_available_gib"])


def select(registry, probes, cores, ram_gib, disk_gib=None, seed=None, allow_shared=False, prefer=None):
    verdicts = {}
    eligible = []
    for probe in probes:
        ok, reasons, info = evaluate(registry, probe, cores, ram_gib, disk_gib, seed, allow_shared)
        verdicts[probe["host"]] = {"eligible": ok, "reasons": reasons, **info}
        if ok:
            eligible.append((rank_key(registry, probe, info, prefer), probe, info))
    if not eligible:
        return None, verdicts
    eligible.sort(key=lambda item: item[0])
    _, probe, info = eligible[0]
    choice = {"host": probe["host"], "ssh_args": ssh_args(registry, probe["host"]),
              "runs_root": registry["hosts"][probe["host"]].get("runs_root", registry["defaults"]["runs_root"]),
              "physical_cores": probe["physical_cores"], "mem_available_gib": probe["mem_available_gib"],
              "load1": probe["load1"], **info, "verdicts": verdicts}
    return choice, verdicts


def format_table(registry, probes):
    expected = expected_image_id(registry)
    rows = [("host", "reach", "cores", "RAM avail", "disk free", "load1", "image", "systemd", "containers", "seed")]
    for p in probes:
        if not p.get("reachable"):
            rows.append((p["host"], "no", "-", "-", "-", "-", "-", "-", p.get("error", "")[:30], "-"))
            continue
        image = "exact" if p["image_id"] == expected else ("other" if p["image_id"] else "missing")
        rows.append((p["host"], "yes", str(p["physical_cores"]), f"{p['mem_available_gib']} GiB",
                     f"{p['disk_free_gib']} GiB", str(p["load1"]), image, ("no" if not p["user_systemd"] else "linger" if p.get("user_linger")
                                                     else "seat" if p.get("seat_sessions") else "session-only"),
                     ",".join(p["running_containers"]) or "none", "yes" if p["seed_dirs"] else "no"))
    widths = [max(len(r[i]) for r in rows) for i in range(len(rows[0]))]
    return "\n".join("  ".join(c.ljust(widths[i]) for i, c in enumerate(r)) for r in rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--registry", type=Path, default=REGISTRY)
    sub = parser.add_subparsers(dest="command", required=True)
    probe = sub.add_parser("probe")
    probe.add_argument("hosts", nargs="*")
    probe.add_argument("--seed")
    probe.add_argument("--json", action="store_true")
    sel = sub.add_parser("select")
    sel.add_argument("--cores", type=int, required=True)
    sel.add_argument("--ram-gib", type=float, required=True)
    sel.add_argument("--disk-gib", type=float)
    sel.add_argument("--seed")
    sel.add_argument("--allow-shared", action="store_true")
    sel.add_argument("--prefer")
    sel.add_argument("--host", help="consider only this host")
    sel.add_argument("--json", action="store_true")
    sa = sub.add_parser("ssh-args")
    sa.add_argument("host")
    args = parser.parse_args()
    registry = load_registry(args.registry)
    if args.command == "ssh-args":
        print("\n".join(ssh_args(registry, args.host)))
        return
    if args.command == "probe":
        probes = probe_all(registry, args.hosts or None, args.seed)
        print(json.dumps(probes, indent=2) if args.json else format_table(registry, probes))
        return
    names = [args.host] if args.host else None
    probes = probe_all(registry, names, args.seed)
    choice, verdicts = select(registry, probes, args.cores, args.ram_gib, args.disk_gib, args.seed,
                              args.allow_shared, args.prefer)
    if args.json:
        print(json.dumps({"choice": choice, "verdicts": verdicts}, indent=2))
    else:
        print(format_table(registry, probes))
        for host, v in verdicts.items():
            print(f"  {host}: " + ("eligible" if v["eligible"] else "; ".join(v["reasons"])))
        print("selected:", choice["host"] if choice else "none")
    sys.exit(0 if choice else 1)


if __name__ == "__main__":
    main()
