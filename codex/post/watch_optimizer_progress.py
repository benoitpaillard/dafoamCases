#!/usr/bin/env python3
"""Terminate a wedged optimizer evaluation while preserving completed history.

The optimizer has two useful progress boundaries in ``pipeline.log``:

* OpenMDAO's driver debug line starts a new function evaluation.
* DAFoam's ``DAInputVolCoord`` line proves that IDWarp completed the volume
  deformation and handed coordinates to the solver.

This watcher uses a short timeout before the second boundary and a longer
no-output timeout afterwards.  It only terminates a verified ``mpirun`` parent
whose complete set of rank PID files belongs to ``run_driver``.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import signal
import time
from pathlib import Path


EVALUATION_PATTERN = re.compile(r"Driver debug print for iter coord:.*[|]([0-9]+)")
SOLVER_ENTRY_MARKER = "DAInputVolCoord."


def parse_args():
    parser = argparse.ArgumentParser()
    parser.add_argument("--log", type=Path, default=Path("logs/pipeline.log"))
    parser.add_argument("--history", type=Path, default=Path("OptView.hst"))
    parser.add_argument("--pid-dir", type=Path, default=Path("logs/optimizer_pids"))
    parser.add_argument(
        "--state-file", type=Path, default=Path("logs/optimizer_watchdog.json")
    )
    parser.add_argument(
        "--stop-file", type=Path, default=Path("logs/optimizer_watchdog_stop.json")
    )
    parser.add_argument("--expected-pids", type=int, required=True)
    parser.add_argument("--pre-solver-timeout", type=float, default=300.0)
    parser.add_argument("--idle-timeout", type=float, default=1200.0)
    parser.add_argument("--kill-after", type=float, default=30.0)
    parser.add_argument("--poll-seconds", type=float, default=5.0)
    args = parser.parse_args()
    if args.expected_pids < 1:
        parser.error("expected-pids must be positive")
    if min(
        args.pre_solver_timeout,
        args.idle_timeout,
        args.kill_after,
        args.poll_seconds,
    ) <= 0.0:
        parser.error("all timeout and polling values must be positive")
    return args


def timestamp(now=None):
    return time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(now))


def atomic_json(path: Path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def process_command(pid: int):
    try:
        return Path(f"/proc/{pid}/cmdline").read_bytes().replace(b"\0", b" ")
    except OSError:
        return b""


def optimizer_pids(pid_dir: Path, expected: int):
    pids = []
    for path in sorted(pid_dir.glob("rank_*.pid")):
        try:
            pid = int(path.read_text(encoding="utf-8").strip())
        except (OSError, ValueError):
            continue
        command = process_command(pid)
        if b"runScript.py" in command and b"run_driver" in command:
            pids.append(pid)
    return pids if len(pids) == expected else []


def parent_pid(pid: int):
    try:
        # The comm field is parenthesized and may contain spaces. Everything
        # following the last ')' starts with state, then PPID.
        fields = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8").rsplit(")", 1)[1].split()
        return int(fields[1])
    except (OSError, ValueError, IndexError):
        return None


class ProgressTracker:
    def __init__(self, now: float):
        self.started_at = now
        self.last_activity_at = now
        self.evaluation = None
        self.evaluation_started_at = None
        self.phase = "waiting_for_optimizer"

    def consume_log(self, text: str, now: float):
        if not text:
            return
        self.last_activity_at = now
        # Preserve event order when one polling read contains the end of one
        # evaluation and the start of the next. A solver marker from the older
        # evaluation must not clear the new evaluation's short mesh timeout.
        for line in text.splitlines():
            match = EVALUATION_PATTERN.search(line)
            if match:
                self.evaluation = int(match.group(1))
                self.evaluation_started_at = now
                self.phase = "pre_solver_mesh_deformation"
            elif SOLVER_ENTRY_MARKER in line and self.evaluation_started_at is not None:
                self.phase = "solver_or_derivatives"

    def note_history_activity(self, now: float):
        self.last_activity_at = now
        # A committed history record proves the active evaluation returned.
        # Do not keep applying the short IDWarp timeout while UNO chooses its
        # next trial point.
        self.evaluation_started_at = None
        self.phase = "optimizer_update"

    def timeout_reason(self, now: float, pre_solver_timeout: float, idle_timeout: float):
        if (
            self.phase == "pre_solver_mesh_deformation"
            and self.evaluation_started_at is not None
            and now - self.evaluation_started_at >= pre_solver_timeout
        ):
            return "pre_solver_mesh_deformation_timeout"
        if self.phase != "waiting_for_optimizer" and now - self.last_activity_at >= idle_timeout:
            return "optimizer_output_idle_timeout"
        return None

    def state(self, now: float, args, pids):
        evaluation_elapsed = None
        if self.evaluation_started_at is not None:
            evaluation_elapsed = now - self.evaluation_started_at
        return {
            "status": "monitoring" if pids else "waiting_for_optimizer",
            "phase": self.phase,
            "evaluation": self.evaluation,
            "evaluation_elapsed_seconds": evaluation_elapsed,
            "output_idle_seconds": now - self.last_activity_at,
            "rank_pids_seen": len(pids),
            "expected_rank_pids": args.expected_pids,
            "thresholds": {
                "pre_solver_timeout_seconds": args.pre_solver_timeout,
                "idle_timeout_seconds": args.idle_timeout,
                "kill_after_seconds": args.kill_after,
            },
            "checked_at": timestamp(now),
        }


def terminate_optimizer(pids, kill_after: float):
    parents = {parent_pid(pid) for pid in pids}
    parents.discard(None)
    verified_parents = sorted(
        pid
        for pid in parents
        if b"mpirun" in process_command(pid) and b"run_driver" in process_command(pid)
    )
    signaled = verified_parents + list(pids)
    for pid in signaled:
        try:
            os.kill(pid, signal.SIGTERM)
        except ProcessLookupError:
            pass

    deadline = time.monotonic() + kill_after
    while time.monotonic() < deadline:
        survivors = [pid for pid in signaled if process_command(pid)]
        if not survivors:
            return verified_parents, []
        time.sleep(min(0.5, max(deadline - time.monotonic(), 0.0)))

    survivors = [pid for pid in signaled if process_command(pid)]
    for pid in survivors:
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    return verified_parents, survivors


def main():
    args = parse_args()
    now = time.time()
    tracker = ProgressTracker(now)
    log_offset = args.log.stat().st_size if args.log.exists() else 0
    history_signature = None
    ranks_seen = False

    while True:
        now = time.time()
        pids = optimizer_pids(args.pid_dir, args.expected_pids)
        ranks_seen = ranks_seen or bool(pids)

        try:
            size = args.log.stat().st_size
            if size < log_offset:
                log_offset = 0
            if size > log_offset:
                with args.log.open("r", encoding="utf-8", errors="replace") as handle:
                    handle.seek(log_offset)
                    tracker.consume_log(handle.read(), now)
                    log_offset = handle.tell()
        except OSError:
            pass

        try:
            stat = args.history.stat()
            signature = (stat.st_ino, stat.st_size, stat.st_mtime_ns)
        except OSError:
            signature = None
        if history_signature is None:
            history_signature = signature
        elif signature is not None and signature != history_signature:
            tracker.note_history_activity(now)
            history_signature = signature

        state = tracker.state(now, args, pids)
        atomic_json(args.state_file, state)

        if ranks_seen and not pids:
            state["status"] = "optimizer_exited"
            state["checked_at"] = timestamp(now)
            atomic_json(args.state_file, state)
            return

        reason = tracker.timeout_reason(
            now, args.pre_solver_timeout, args.idle_timeout
        )
        if reason and pids:
            stop = dict(state)
            stop.update(
                {
                    "status": "timeout_detected",
                    "reason": reason,
                    "rank_pids": pids,
                    "detected_at": timestamp(now),
                }
            )
            atomic_json(args.stop_file, stop)
            parents, force_killed = terminate_optimizer(pids, args.kill_after)
            stop.update(
                {
                    "status": "optimizer_terminated",
                    "mpirun_pids": parents,
                    "force_killed_pids": force_killed,
                    "terminated_at": timestamp(),
                }
            )
            atomic_json(args.stop_file, stop)
            atomic_json(args.state_file, stop)
            print(
                f"Optimizer watchdog terminated evaluation {tracker.evaluation}: {reason}",
                flush=True,
            )
            return

        time.sleep(max(args.poll_seconds, 0.1))


if __name__ == "__main__":
    main()
