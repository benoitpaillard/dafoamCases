#!/usr/bin/env python3
"""Keep the per-evaluation FFD watcher attached across active remesh cycles."""

from __future__ import annotations

import re
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
CYCLE_STATUS = re.compile(r"cycle\s+(\d+)/(\d+):\s+jointly optimizing")
STOP_REQUESTED = False


def request_stop(_signum, _frame):
    global STOP_REQUESTED
    STOP_REQUESTED = True


def read_text(path):
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def stop_child(child):
    if child is None or child.poll() is not None:
        return
    child.terminate()
    try:
        child.wait(timeout=15)
    except subprocess.TimeoutExpired:
        child.kill()
        child.wait()


def finalize_cycle(run_dir, cycle, child):
    stop_child(child)
    output_dir = run_dir / f"{cycle:02d}_joint" / "ffd_snapshots"
    if (ROOT / "OptView.hst").is_file():
        log_path = output_dir / "watcher.log"
        with log_path.open("a", encoding="utf-8") as log:
            subprocess.run(
                [
                    sys.executable,
                    str(ROOT / "post" / "export_ffd_history.py"),
                    "--history",
                    str(ROOT / "OptView.hst"),
                    "--output-dir",
                    str(output_dir),
                ],
                stdout=log,
                stderr=subprocess.STDOUT,
                check=False,
            )
    native_dir = run_dir / f"{cycle:02d}_joint" / "native_ffd_snapshots"
    native_dir.mkdir(parents=True, exist_ok=True)
    for pattern in ("deformedFFDs_[0-9]*.xyz", "deformedFFDs_[0-9]*.dat"):
        for source in ROOT.glob(pattern):
            shutil.move(str(source), native_dir / source.name)


def main():
    signal.signal(signal.SIGTERM, request_stop)
    signal.signal(signal.SIGINT, request_stop)
    child = None
    child_cycle = None
    child_run_dir = None
    try:
        while not STOP_REQUESTED:
            status = read_text(ROOT / "logs" / "staged_status.txt")
            match = CYCLE_STATUS.search(status)
            run_relative = read_text(ROOT / "logs" / "staged_run_dir")
            run_dir = ROOT / run_relative if run_relative else None

            if match and run_dir is not None and (ROOT / "OptView.hst").is_file():
                cycle = int(match.group(1))
                if child_cycle != cycle or child is None or child.poll() is not None:
                    stop_child(child)
                    output_dir = run_dir / f"{cycle:02d}_joint" / "ffd_snapshots"
                    output_dir.mkdir(parents=True, exist_ok=True)
                    log = (output_dir / "watcher.log").open("a", encoding="utf-8")
                    child = subprocess.Popen(
                        [
                            sys.executable,
                            str(ROOT / "post" / "export_ffd_history.py"),
                            "--history",
                            str(ROOT / "OptView.hst"),
                            "--output-dir",
                            str(output_dir),
                            "--watch",
                            "--poll-seconds",
                            "10",
                            "--exit-on-history-replaced",
                        ],
                        stdout=log,
                        stderr=subprocess.STDOUT,
                    )
                    log.close()
                    child_cycle = cycle
                    child_run_dir = run_dir
                    print(f"Attached FFD watcher to joint cycle {cycle}", flush=True)
            elif child_cycle is not None:
                finalize_cycle(child_run_dir, child_cycle, child)
                print(f"Finalized FFD exports for joint cycle {child_cycle}", flush=True)
                child = None
                child_cycle = None
                child_run_dir = None
            time.sleep(5)
    finally:
        if child_cycle is not None and child_run_dir is not None:
            finalize_cycle(child_run_dir, child_cycle, child)
        else:
            stop_child(child)


if __name__ == "__main__":
    main()
