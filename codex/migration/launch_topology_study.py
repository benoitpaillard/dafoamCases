#!/usr/bin/env python3
"""Launch, resume or collect a bounded adaptive-topology study on one solver host.

    python3 migration/launch_topology_study.py --study studies/adaptive_topology/<name>.json \\
        --label <unique-label> --record logs/remote_<unique-label>.json [--dry-run]
    python3 migration/launch_topology_study.py --resume-record logs/remote_<label>.json --study <same study>
    python3 migration/launch_topology_study.py --collect logs/remote_<label>.json [--collect-dir DIR]

A launch writes its intent record before any external mutation, takes a cross-host solver lease, pushes an
immutable checksummed snapshot, starts a detached driver unit on the host and returns once the monitor confirms
it. The driver runs the ordered cases independently of this process. Exit codes: 0 confirmed/ok, 2 invalid
study or arguments, 3 missing prerequisite or existing record, 4 no eligible host, 5 failed to start,
6 refused (lease/resume/mismatch/preflight), 7 uncertain launch (reconcile with --resume-record).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from migration.topology import launch as L  # noqa: E402
from migration.topology import study as S  # noqa: E402


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--study", help="frozen study manifest (repo-relative, under studies/)")
    parser.add_argument("--label", help="unique label (alphanumeric/underscore/dash)")
    parser.add_argument("--record", help="local launch record, under logs/")
    parser.add_argument("--dry-run", action="store_true", help="validate, pin and plan; no snapshot push, lease or launch")
    parser.add_argument("--probe-hosts", action="store_true", help="with --dry-run: read-only host probe/selection")
    parser.add_argument("--resume-record", help="reconcile/resume a recorded launch of the same frozen study")
    parser.add_argument("--collect", help="read-only collection of compact evidence for a recorded launch")
    parser.add_argument("--collect-dir", help="empty destination (default logs/analysis/adaptive_topology/<label>/collected/<utc>)")
    parser.add_argument("--host", help="consider only this registered host")
    parser.add_argument("--prefer", help="preferred host among eligible ones")
    parser.add_argument("--allow-shared", action="store_true", help="allow a host running other projects' containers")
    parser.add_argument("--ignore-unreachable-host", action="append", default=[],
                        help="deliberately ignore an unreachable host when scanning solver leases (recorded)")
    return parser


def main(argv=None, launcher=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    modes = [bool(args.resume_record), bool(args.collect), bool(args.label or args.record)]
    if sum(modes) != 1:
        parser.error("choose exactly one of: --label/--record (launch), --resume-record, --collect")
    if args.collect and (args.study or args.dry_run):
        parser.error("--collect is read-only and takes no --study/--dry-run")
    if args.resume_record and (not args.study or args.dry_run):
        parser.error("--resume-record needs the same --study and cannot be a dry run")
    if args.label or args.record:
        if not (args.study and args.label and args.record):
            parser.error("a launch needs --study, --label and --record")
    launcher = launcher or L.Launcher(ROOT, host=args.host, allow_shared=args.allow_shared, prefer=args.prefer,
                                      ignore_unreachable=args.ignore_unreachable_host)
    try:
        if args.collect:
            destination, summary = launcher.collect(args.collect, args.collect_dir)
            print(json.dumps({"collected_to": str(destination), "files": len(summary["files"]),
                              "terminal": summary["terminal"], "complete": summary["complete"],
                              "failures": summary["failures"]}, indent=2))
            return 0 if not summary["failures"] else S.EXIT_REFUSED
        if args.resume_record:
            return launcher.resume(args.resume_record, args.study)
        if args.dry_run:
            path, data = launcher.dry_run(args.study, args.label, args.record, args.probe_hosts)
            print(json.dumps({"dry_run_record": str(path.relative_to(launcher.root)), "role": data["study"]["role"],
                              "cases": data["study"]["declared_case_count"],
                              "snapshot_files": data["frozen_inputs"]["snapshot_files"],
                              "remote_mutation": False}, indent=2))
            return 0
        return launcher.launch(args.study, args.label, args.record)
    except (S.StudyError, L.TransportError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        details = getattr(exc, "details", None)
        if details:
            print(json.dumps(details, indent=2, default=str)[:2000], file=sys.stderr)
        return getattr(exc, "code", S.EXIT_REFUSED)


if __name__ == "__main__":
    sys.exit(main())
