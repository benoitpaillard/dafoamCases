#!/usr/bin/env python3
"""Monitor one detached case, retaining evidence when a resource bound stops it."""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import shutil
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path


def guard_reason(elapsed, free_bytes, free_inodes, case_bytes, max_seconds,
                 min_free_bytes, min_free_inodes, max_case_bytes):
    if elapsed >= max_seconds:
        return "wall_clock_limit"
    if free_bytes < min_free_bytes:
        return "filesystem_free_bytes"
    if free_inodes < min_free_inodes:
        return "filesystem_free_inodes"
    if case_bytes > max_case_bytes:
        return "case_size_limit"
    return None


def started_timestamp(value):
    """Docker emits nanoseconds; Python 3.10 fromisoformat accepts microseconds."""
    value = re.sub(r"(\.\d{6})\d+(?=Z|[+-])", r"\1", value)
    return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()


def inspect_case(container_id, case_dir):
    result = subprocess.run(["docker", "inspect", container_id], check=True,
                            capture_output=True, text=True, timeout=15)
    info = json.loads(result.stdout)[0]
    if info["Id"] != container_id or not any(
        mount.get("Type") == "bind" and mount.get("Destination") == "/work"
        and Path(mount["Source"]).resolve() == case_dir
        for mount in info.get("Mounts", [])
    ):
        raise ValueError("Refusing to monitor/stop a container for a different case")
    return info


def write_report(path, report):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(report, indent=2) + "\n")
    temporary.replace(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case-dir", type=Path, required=True)
    parser.add_argument("--container-id", required=True)
    parser.add_argument("--max-seconds", type=int, default=7200)
    parser.add_argument("--min-free-gib", type=float, default=20)
    parser.add_argument("--min-free-inodes", type=int, default=100000)
    parser.add_argument("--max-case-gib", type=float, default=20)
    parser.add_argument("--interval", type=int, default=30)
    args = parser.parse_args()
    if min(args.max_seconds, args.min_free_gib, args.min_free_inodes,
           args.max_case_gib, args.interval) <= 0:
        parser.error("Resource bounds and polling interval must be positive")
    case_dir = args.case_dir.resolve()
    output = case_dir / "logs/resource_watchdog.json"
    info = inspect_case(args.container_id, case_dir)
    # Count from Docker's actual launch, including any monitor restart.
    started = started_timestamp(info["State"]["StartedAt"])
    report = {"container_id": args.container_id, "case_dir": str(case_dir),
              "started_at": info["State"]["StartedAt"], "status": "monitoring",
              "memory_limit_bytes": info["HostConfig"]["Memory"],
              "memory_swap_limit_bytes": info["HostConfig"]["MemorySwap"],
              "max_seconds": args.max_seconds, "min_free_gib": args.min_free_gib,
              "min_free_inodes": args.min_free_inodes, "max_case_gib": args.max_case_gib}
    write_report(output, report)
    with (case_dir / "logs/resource_usage.csv").open("a", newline="") as stream:
        writer = csv.writer(stream)
        if stream.tell() == 0:
            writer.writerow(["utc", "elapsed_seconds", "free_bytes", "free_inodes",
                             "case_bytes", "docker_memory", "docker_memory_percent"])
        while True:
            info = inspect_case(args.container_id, case_dir)
            if not info["State"]["Running"]:
                report.update(status="finished", exit_code=info["State"]["ExitCode"],
                              oom_killed=info["State"]["OOMKilled"], finished_at=info["State"]["FinishedAt"])
                write_report(output, report)
                return info["State"]["ExitCode"]
            elapsed = max(0, time.time() - started)
            free_bytes = shutil.disk_usage(case_dir).free
            free_inodes = os.statvfs(case_dir).f_favail
            size = subprocess.run(["du", "-sb", str(case_dir)], check=True,
                                  capture_output=True, text=True, timeout=30)
            case_bytes = int(size.stdout.split()[0])
            memory, percent = None, None
            try:
                stats = subprocess.run(["docker", "stats", "--no-stream", "--format", "{{json .}}",
                                        args.container_id], check=True, capture_output=True, text=True, timeout=10)
                usage = json.loads(stats.stdout)
                memory, percent = usage.get("MemUsage"), usage.get("MemPerc")
            except (subprocess.SubprocessError, ValueError):
                pass  # Docker enforces the hard memory cap even without stats.
            now = datetime.now(timezone.utc).isoformat()
            writer.writerow([now, round(elapsed, 1), free_bytes, free_inodes,
                             case_bytes, memory, percent])
            stream.flush()
            reason = guard_reason(elapsed, free_bytes, free_inodes, case_bytes,
                                  args.max_seconds, args.min_free_gib * 2**30,
                                  args.min_free_inodes, args.max_case_gib * 2**30)
            if reason:
                report.update(status="stopping", reason=reason, stopped_at=now,
                              elapsed_seconds=elapsed, free_bytes=free_bytes,
                              free_inodes=free_inodes, case_bytes=case_bytes)
                write_report(output, report)
                inspect_case(args.container_id, case_dir)
                subprocess.run(["docker", "stop", "--time", "30", args.container_id], check=True, timeout=45)
                info = inspect_case(args.container_id, case_dir)
                report.update(status="resource_stopped", exit_code=info["State"]["ExitCode"],
                              oom_killed=info["State"]["OOMKilled"])
                write_report(output, report)
                return 124
            time.sleep(args.interval)


if __name__ == "__main__":
    raise SystemExit(main())
