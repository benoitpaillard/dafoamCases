#!/usr/bin/env python3
"""Copy a checksummed, isolated source snapshot of this case to the solver host.

The snapshot holds tracked and untracked (non-ignored) project files, including
the immutable ``handoff/`` bundle, but never ``logs/``, ``stages/``, caches or
generated working-case state. Every file digest is recorded locally and
verified again on the remote host after extraction. Nothing is launched.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import tarfile
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXCLUDED_PREFIXES = ("logs/", "stages/", ".venv/")

REMOTE_VERIFY = r'''
import hashlib, json, sys
from pathlib import Path
root = Path(sys.argv[1])
manifest = json.loads((root / "logs/source_snapshot.json").read_text())
bad = []
for entry in manifest["files"]:
    path = root / entry["path"]
    if not path.is_file() or path.stat().st_size != entry["bytes"] \
            or hashlib.sha256(path.read_bytes()).hexdigest() != entry["sha256"]:
        bad.append(entry["path"])
if bad:
    raise SystemExit("Remote snapshot verification failed for %d files, e.g. %s" % (len(bad), bad[:3]))
print(len(manifest["files"]))
'''


def snapshot_files(root=ROOT):
    """List project files for the snapshot, relative to the case directory."""
    listed = set()
    for extra in ((), ("--others", "--exclude-standard")):
        output = subprocess.check_output(["git", "ls-files", *extra, "."], cwd=root, text=True)
        listed.update(line for line in output.splitlines() if line)
    files = []
    for name in sorted(listed):
        if name.startswith(EXCLUDED_PREFIXES) or "__pycache__" in name or name.endswith(".pyc"):
            continue
        if (root / name).is_file():
            files.append(name)
    return files


def build_manifest(files, root=ROOT, **extra):
    entries = []
    for name in files:
        data = (root / name).read_bytes()
        entries.append({"path": name, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()})
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()
    dirty = subprocess.run(["git", "status", "--porcelain", "."], cwd=root,
                           capture_output=True, text=True, check=True).stdout.strip() != ""
    return {"created_at": datetime.now(timezone.utc).isoformat(), "source_commit": commit,
            "includes_uncommitted_changes": dirty, **extra, "files": entries}


SSH_OPTIONS = []  # extra ssh/scp options, e.g. -o HostName=... for hosts reached over Tailscale


def ssh(host, command, **kwargs):
    return subprocess.run(["ssh", "-o", "BatchMode=yes", *SSH_OPTIONS, host, command], check=True,
                          capture_output=True, text=True, **kwargs)


def push(host, remote_dir, manifest, manifest_path, root=ROOT):
    remote = Path(remote_dir)
    if not remote.is_absolute() or ".." in remote.parts:
        raise ValueError("Remote directory must be absolute and must not contain '..'")
    probe = ssh(host, f"test -e {remote_dir} && echo exists || echo absent").stdout.strip()
    if probe != "absent":
        raise RuntimeError(f"Remote directory already exists; use a fresh snapshot: {host}:{remote_dir}")
    with tempfile.TemporaryDirectory() as directory:
        payload = Path(directory) / "source_snapshot.tar.gz"
        with tarfile.open(payload, "w:gz") as archive:
            for entry in manifest["files"]:
                archive.add(root / entry["path"], arcname=entry["path"], recursive=False)
        payload_sha = hashlib.sha256(payload.read_bytes()).hexdigest()
        ssh(host, f"mkdir -p {remote_dir}/logs")
        subprocess.run(["scp", "-q", *SSH_OPTIONS, str(payload), str(manifest_path),
                        f"{host}:{remote_dir}/logs/"], check=True)
    ssh(host, " && ".join([
        f"cd {remote_dir}",
        f"echo '{payload_sha}  logs/source_snapshot.tar.gz' | sha256sum -c --quiet",
        f"printf '%s\\n' '{payload_sha}' > logs/source_payload.sha256",
        f"mv logs/{manifest_path.name} logs/source_snapshot.json",
        "tar -xzf logs/source_snapshot.tar.gz",
        "rm logs/source_snapshot.tar.gz",
    ]))
    verified = int(ssh(host, f"python3 - {remote_dir} <<'PY'\n{REMOTE_VERIFY}\nPY").stdout.strip())
    return {"payload_sha256": payload_sha, "remote_files_verified": verified}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", required=True)
    parser.add_argument("--remote-dir", required=True, help="fresh absolute directory on the host")
    parser.add_argument("--label", required=True, help="manifest name: logs/<label>_source_snapshot.json")
    parser.add_argument("--experiment", default="", help="free-text purpose recorded in the manifest")
    parser.add_argument("--mesh-backend", default="snappy")
    parser.add_argument("--ssh-option", action="append", default=[],
                        help="extra option for ssh/scp (repeatable), e.g. --ssh-option=-o --ssh-option=HostName=... (use the = form: values start with '-')")
    args = parser.parse_args()
    SSH_OPTIONS.extend(args.ssh_option)
    files = snapshot_files()
    manifest = build_manifest(files, remote_host=args.host, remote_directory=args.remote_dir,
                              experiment=args.experiment, mesh_backend=args.mesh_backend)
    manifest_path = ROOT / "logs" / f"{args.label}_source_snapshot.json"
    manifest_path.parent.mkdir(exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")
    result = push(args.host, args.remote_dir, manifest, manifest_path)
    if result["remote_files_verified"] != len(files):
        raise SystemExit("Remote verification count does not match the local manifest")
    summary = {"host": args.host, "remote_directory": args.remote_dir, "files": len(files),
               "source_commit": manifest["source_commit"],
               "includes_uncommitted_changes": manifest["includes_uncommitted_changes"],
               "manifest": str(manifest_path.relative_to(ROOT)), **result, "simulation_launched": False}
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
