#!/usr/bin/env python3
"""Launch only S02 read-only field audit on jony3; never starts CFD or Orchestra."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shlex
import subprocess

HERE = Path(__file__).resolve().parent
SSH = ['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=10', 'jony3']


def remote(args):
    return subprocess.run(SSH + [shlex.join(args)], check=True, capture_output=True, text=True, timeout=30)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--remote-root', default='/home/jony/dafoamRuns/codex_stall_audit_20261208')
    p.add_argument('--record', type=Path, default=HERE / 'results/stall_20261208/field_audit_launch.json')
    a = p.parse_args()
    root = Path(a.remote_root)
    if not root.is_absolute() or root.parent != Path('/home/jony/dafoamRuns') or not root.name.startswith('codex_stall_audit_'):
        raise SystemExit('remote root must be a dedicated codex_stall_audit_* directory')
    unit = 'codex-stall-fields-' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    # Fail before any launch if another instance owns the audit outputs.
    remote(['test', '!', '-e', str(root / 'audit/.lock')])
    remote(['mkdir', '-p', str(root / 'logs')])
    src = HERE / 'audit_stall_fields.py'
    dest = root / 'audit_stall_fields.py'
    subprocess.run(['scp', '-q', str(src), 'jony3:' + str(dest)], check=True, timeout=30)
    digest = hashlib.sha256(src.read_bytes()).hexdigest()
    actual = remote(['sha256sum', str(dest)]).stdout.split()[0]
    if digest != actual:
        raise SystemExit('remote script checksum mismatch')
    command = ['systemd-run', '--user', '--unit', unit,
               '--property=CPUQuota=100%', '--property=MemoryMax=2G',
               '--property=MemorySwapMax=0', '--property=Nice=10',
               '--property=RuntimeMaxSec=7500',
               '--property=StandardOutput=append:' + str(root / 'logs/audit.log'),
               '--property=StandardError=append:' + str(root / 'logs/audit.log'),
               '--working-directory=' + str(root),
               '/usr/bin/env', 'OPENBLAS_NUM_THREADS=1', 'OMP_NUM_THREADS=1',
               '/usr/bin/python3', str(dest), '--output', str(root / 'audit'), '--max-seconds', '7200']
    result = remote(command)
    record = {'launched_at_utc': datetime.now(timezone.utc).isoformat(), 'host': 'jony3',
              'remote_root': str(root), 'unit': unit, 'script_sha256': digest, 'no_cfd': True,
              'command': command, 'launch_stdout': result.stdout, 'launch_stderr': result.stderr,
              'status_command': shlex.join(SSH + [shlex.join(['systemctl', '--user', 'show', unit,
                  '-p', 'ActiveState', '-p', 'SubState', '-p', 'ExecMainStatus'])]),
              'result': str(root / 'audit/status.json'), 'log': str(root / 'logs/audit.log')}
    a.record.parent.mkdir(parents=True, exist_ok=True)
    a.record.write_text(json.dumps(record, indent=2) + '\n')
    print(json.dumps(record, indent=2))


if __name__ == '__main__':
    main()
