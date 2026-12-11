#!/usr/bin/env python3
"""Launch the frozen C03 gradient pilot on jony3: one MPI-8 container, 24 h.

Seed template = private copy of the qualified 10.5 deg capture (original mesh,
saved final fields as start fields) with the current project code. The
runner (cf_pilot_job.py) executes the jobs of cf_pilot_plan.json one after
the other, each from the seed. No optimization. Never uses Orchestra.
Refuses a second launch while a local record exists.
"""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shlex
import subprocess

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
SSH = ['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=10', 'jony3']
RECORD = HERE / 'results/cf_margin_20261208/pilot/launch.json'
PLAN = HERE / 'cf_pilot_plan.json'
SCRIPTS = ('cf_pilot_job.py', 'cf_pilot_analysis.py')

PREPARE = r'''
import hashlib, json, os, shutil, sys
from pathlib import Path
root = Path(sys.argv[1]); case = Path(sys.argv[2]); instant = sys.argv[3]
if shutil.disk_usage(root.parent).free < 32 * 1024**3:
    raise SystemExit('need 32 GiB free disk')
if os.statvfs(root.parent).f_favail < 200000:
    raise SystemExit('need 200000 free inodes')
mem = {l.split(':')[0]: int(l.split()[1]) for l in open('/proc/meminfo') if l.startswith('MemAvailable:')}
if mem['MemAvailable'] < 24 * 1024**2:
    raise SystemExit('need 24 GiB available memory')
dest = root / 'template'
dest.mkdir(parents=True)
rows = []
def copy(source, target):
    target.parent.mkdir(parents=True, exist_ok=True)
    if source.is_dir():
        shutil.copytree(source, target)
        files = [(p, target / p.relative_to(source)) for p in sorted(source.rglob('*')) if p.is_file()]
    else:
        shutil.copy2(source, target)
        files = [(source, target)]
    for a, b in files:
        ha, hb = (hashlib.sha256(p.read_bytes()).hexdigest() for p in (a, b))
        assert ha == hb
        rows.append({'source': str(a), 'target': str(b.relative_to(root)), 'sha256': ha})
# Geometry, FFD, fairness reference, dictionaries and the ORIGINAL mesh of the capture.
for rel in ('cad', 'FFD', 'reference', 'mesh', 'system', 'flow_models', '0.orig', 'constant'):
    copy(case / rel, dest / rel)
# Seed: saved final fields of the base state become the start fields of every process.
for field in ('U', 'p', 'nuTilda', 'nut', 'phi'):
    copy(case / instant / (field + '.gz'), dest / '0' / (field + '.gz'))
copy(case / 'logs/primary_state.json', root / 'base_primary_state.json')
assert (dest / 'reference/analytic_cad/reference.json').is_file()
control = (dest / 'system/controlDict').read_text()
import re
end = float(re.search(r'^endTime\s+([\d.eE+-]+);', control, re.M).group(1))
write = float(re.search(r'^writeInterval\s+([\d.eE+-]+);', control, re.M).group(1))
assert end == 24000 and write == 24000, (end, write)
(root / 'template_manifest.json').write_text(json.dumps(rows, indent=1) + '\n')
print(json.dumps({'files': len(rows), 'endTime': end, 'writeInterval': write}))
'''


def remote(command, timeout=120, **kwargs):
    return subprocess.run(SSH + [command], check=True, capture_output=True, text=True,
                          timeout=timeout, **kwargs).stdout.strip()


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    if RECORD.exists():
        raise SystemExit('pilot launch record exists; inspect the previous run before another attempt')
    plan = json.loads(PLAN.read_text())
    image = plan['image']
    if remote('docker image inspect ' + shlex.quote(image['tag']) + ' --format {{.Id}}') != image['id']:
        raise SystemExit('pilot image missing or different from the frozen plan')
    running = remote("docker ps --format '{{.Names}}'").split()
    codex = [n for n in running if n.startswith('codex-')]
    if len(codex) > 1:
        raise SystemExit(f'campaign limit of two 8-CPU slots: already running {codex}')
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    root = '/home/jony/dafoamRuns/codex_cf_pilot_' + stamp
    name = 'codex-cf-pilot-' + stamp.lower()
    base = plan['base_state']
    prep = subprocess.run(SSH + ['python3 - ' + ' '.join(map(shlex.quote, [root, base['source_case'], base['time']]))],
                          input=PREPARE, text=True, capture_output=True, check=True, timeout=300)
    hashes = {'runScript.py': sha(PROJECT / 'runScript.py'), 'cf_pilot_plan.json': sha(PLAN)}
    subprocess.run(['rsync', '-a', '-e', 'ssh -o BatchMode=yes', '--exclude', '__pycache__',
                    str(PROJECT / 'runScript.py'), str(PROJECT / 'post'), f'jony3:{root}/template/'],
                   check=True, timeout=300)
    if remote(f'sha256sum {shlex.quote(root)}/template/runScript.py').split()[0] != hashes['runScript.py']:
        raise SystemExit('run script checksum mismatch')
    subprocess.run(['scp', '-q', str(PLAN), f'jony3:{root}/pilot_plan.json'], check=True, timeout=30)
    for script in SCRIPTS:
        subprocess.run(['scp', '-q', str(HERE / script), f'jony3:{root}/{script}'], check=True, timeout=30)
        hashes[script] = sha(HERE / script)
        if remote(f'sha256sum {shlex.quote(root)}/{script}').split()[0] != hashes[script]:
            raise SystemExit('script checksum mismatch')
    if remote(f'sha256sum {shlex.quote(root)}/pilot_plan.json').split()[0] != hashes['cf_pilot_plan.json']:
        raise SystemExit('plan checksum mismatch')
    uid, gid = remote('id -u'), remote('id -g')
    # The committed image keeps bash as its entrypoint: call getent explicitly.
    group = remote('docker run --rm --pull never --entrypoint getent ' + image['id']
                   + ' group dafoamuser').split(':')[2]
    deadline = plan['budget']['deadline_s']
    # The vendor environment script returns nonzero probes: source it without errexit.
    inner = ('source /home/dafoamuser/dafoam/loadDAFoam.sh >/dev/null 2>&1; command -v mpirun >/dev/null || exit 9; '
             f'timeout --signal=TERM --kill-after=120 {deadline + 600} python3 /campaign/cf_pilot_job.py '
             '>> /campaign/pilot.log 2>&1')
    command = ['docker', 'run', '-d', '--pull', 'never', '--name', name, '--restart', 'no',
               '--cpus', str(plan['budget']['cpus']), '--memory', plan['budget']['memory'],
               '--memory-swap', plan['budget']['memory'], '--shm-size', '2g',
               '--user', uid + ':' + gid, '--group-add', group, '--env', 'HOME=/home/dafoamuser',
               '--volume', root + ':/campaign', '--workdir', '/campaign', '--entrypoint', 'bash',
               image['id'], '-c', inner]
    record = {'root': root, 'container': name, 'image': image, 'plan_sha256': hashes['cf_pilot_plan.json'],
              'code_sha256': hashes, 'template': json.loads(prep.stdout), 'other_codex_containers': codex,
              'command': command, 'no_optimization': True, 'state': 'launch_intent'}
    RECORD.parent.mkdir(parents=True, exist_ok=True)
    RECORD.write_text(json.dumps(record, indent=2) + '\n')
    record['container_id'] = remote(shlex.join(command))
    limits = remote('docker inspect ' + name + " --format '{{.HostConfig.NanoCpus}} {{.HostConfig.Memory}} "
                    "{{.HostConfig.MemorySwap}} {{.State.Status}}'").split()
    record['applied_limits'] = {'nano_cpus': int(limits[0]), 'memory_bytes': int(limits[1]),
                                'memory_swap_bytes': int(limits[2])}
    record['state'] = limits[3]
    record['started_utc'] = datetime.now(timezone.utc).isoformat()
    RECORD.write_text(json.dumps(record, indent=2) + '\n')
    subprocess.run(['scp', '-q', str(RECORD), f'jony3:{root}/launch.json'], check=True, timeout=30)
    print(json.dumps({k: record[k] for k in ('root', 'container', 'state', 'applied_limits', 'started_utc')}, indent=2))


if __name__ == '__main__':
    main()
