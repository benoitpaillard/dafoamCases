#!/usr/bin/env python3
"""Polar of the best feasible design so far, while the optimization still runs.

Uses the free second 8-CPU slot. A copy of the live optimizer history is
read (cf_opt_best.py), and the polar of the selected shape runs with the
same settings as the baseline calibration polar: nine incidences around its
design incidence, each from the baseline seed. Interim evidence only: the
final design may differ, and the armed validation step still runs at the end.
"""
from datetime import datetime, timezone
import json
from pathlib import Path
import shlex
import subprocess

HERE = Path(__file__).resolve().parent
SSH = ['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=10', 'jony3']
RESULTS = HERE / 'results/cf_margin_20261208'
CHAIN = json.loads((RESULTS / 'chain/launch.json').read_text())
PLAN = json.loads((HERE / 'cf_chain_plan.json').read_text())
RECORD = RESULTS / 'chain/interim_polar.json'


def remote(command, timeout=300):
    return subprocess.run(SSH + [command], check=True, capture_output=True, text=True, timeout=timeout).stdout.strip()


def main():
    if RECORD.exists():
        raise SystemExit('interim polar record exists')
    root, image = CHAIN['root'], PLAN['image']['id']
    running = [n for n in remote("docker ps --format '{{.Names}}'").split() if n.startswith('codex-')]
    if len(running) > 1:
        raise SystemExit(f'both codex slots are in use: {running}')
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    work = f'{root}/optpolar_interim_{stamp}'
    name = 'codex-cf-optpolar-interim-' + stamp.lower()
    uid, gid = remote('id -u'), remote('id -g')
    group = remote('docker run --rm --pull never --entrypoint getent ' + image + ' group dafoamuser').split(':')[2]
    load = 'source /home/dafoamuser/dafoam/loadDAFoam.sh >/dev/null 2>&1; '
    remote(f'mkdir {shlex.quote(work)} && cp {shlex.quote(root)}/opt/case/OptView.hst {shlex.quote(work)}/OptView.hst'
           f' && cp -a {shlex.quote(root)}/polar/template {shlex.quote(work)}/template'
           f' && cp {shlex.quote(root)}/polar/cf_pilot_job.py {shlex.quote(root)}/polar/cf_pilot_analysis.py {shlex.quote(work)}/')
    select = ['docker', 'run', '--rm', '--pull', 'never', '--cpus', '1', '--memory', '2g', '--memory-swap', '2g',
              '--user', uid + ':' + gid, '--group-add', group, '--env', 'HOME=/home/dafoamuser',
              '--volume', root + ':/chain:ro', '--volume', work + ':/w', '--entrypoint', 'bash', image, '-c',
              load + 'python3 /chain/cf_opt_best.py --history /w/OptView.hst '
                     '--settings /chain/opt/case/logs/optimizer_settings.json '
                     '--polar-template-plan /chain/polar/pilot_plan.json --output /w/best.json '
                     '--polar-plan /w/pilot_plan.json 2>/dev/null | tail -1']
    selection = json.loads(remote(shlex.join(select)))
    polar = ['docker', 'run', '-d', '--pull', 'never', '--name', name, '--restart', 'no', '--cpus', '8',
             '--memory', '16g', '--memory-swap', '16g', '--shm-size', '2g', '--user', uid + ':' + gid,
             '--group-add', group, '--env', 'HOME=/home/dafoamuser', '--volume', work + ':/campaign',
             '--workdir', '/campaign', '--entrypoint', 'bash', image, '-c',
             load + 'command -v mpirun >/dev/null || exit 9; timeout --signal=TERM --kill-after=120 66000 '
                    'python3 /campaign/cf_pilot_job.py >> /campaign/pilot.log 2>&1']
    record = {'time_utc': datetime.now(timezone.utc).isoformat(), 'root': work, 'container': name,
              'selection': selection, 'scope': 'interim: best feasible design when launched, not the final one'}
    RECORD.write_text(json.dumps(record, indent=2) + '\n')
    record['container_id'] = remote(shlex.join(polar))
    RECORD.write_text(json.dumps(record, indent=2) + '\n')
    print(json.dumps(record, indent=2))


if __name__ == '__main__':
    main()
