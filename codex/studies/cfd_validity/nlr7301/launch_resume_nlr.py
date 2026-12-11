#!/usr/bin/env python3
"""Host-side single-case restart; run on jony3 with a new destination path.

Usage: python3 launch_resume_nlr.py NEW_ROOT
Requires resume_nlr.py alongside this file. Copies and verifies the stopped
checkpoint, retaining its original case and user-stop marker untouched.
"""
import datetime
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys

SOURCE_ROOT = Path('/home/jony/dafoamRuns/codex_nlr7301_20261207T205116Z')
SOURCE = SOURCE_ROOT / 'cases_nlr/nlr_nlr_m_d100_p2_g0.20_a14.1_luv'
IMAGE = 'sha256:9ad739b9ae4c3b75528726ae22302f628b7f76121e83092dbd10cdca0f0c92eb'


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    root = Path(sys.argv[1]).resolve()
    name = root.name.replace('_', '-').lower()
    active = subprocess.check_output(['docker', 'ps', '--format', '{{.Names}}'], text=True).splitlines()
    if any('nlr' in item for item in active):
        raise RuntimeError(f'NLR container already running: {active}')
    record = json.loads((SOURCE_ROOT / 'logs/resource_change_20261208.json').read_text())
    if record['checkpoint_time'] != 1790 or len(record['checkpoint_fields']) != 40:
        raise RuntimeError('Unexpected checkpoint manifest')
    for item in record['checkpoint_fields']:
        if digest(SOURCE / item['path']) != item['sha256']:
            raise RuntimeError(f'Original checkpoint mismatch: {item["path"]}')
    root.mkdir(exist_ok=False)
    shutil.copytree(SOURCE, root / 'case')
    for item in record['checkpoint_fields']:
        if digest(root / 'case' / item['path']) != item['sha256']:
            raise RuntimeError(f'Copied checkpoint mismatch: {item["path"]}')
    (root / 'case/user_stop.json').rename(root / 'original_user_stop.json')
    shutil.copy2(SOURCE_ROOT / 'study/cfdv.py', root / 'cfdv.py')
    for filename in ('resume_nlr.py', 'launch_resume_nlr.py'):
        shutil.copy2(Path(__file__).with_name(filename), root / filename)
    provenance = dict(time_utc=datetime.datetime.now(datetime.timezone.utc).isoformat(),
                      source_case=str(SOURCE), root=str(root), checkpoint_time=1790,
                      checkpoint_fields=record['checkpoint_fields'], image=IMAGE,
                      mpi_ranks=8, cpus=8, memory_gib=16, cap=30000,
                      container=name, initialization='cold uniform branch resumed at 1790',
                      original_case_unchanged=True, lust_queue_restarted=False)
    (root / 'provenance.json').write_text(json.dumps(provenance, indent=2) + '\n')
    manifest = {str(p.relative_to(root)): digest(p) for p in sorted(root.rglob('*')) if p.is_file()}
    (root / 'input_manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
    cmd = ['docker', 'run', '-d', '--name', name, '--cpus', '8', '--memory', '16g',
           '--memory-swap', '16g', '--shm-size', '2g', '--user', '1000:1000',
           '--group-add', '1002', '--env', 'HOME=/home/dafoamuser',
           '--env', 'OMP_NUM_THREADS=1', '--env', 'OPENBLAS_NUM_THREADS=1',
           '--env', 'MKL_NUM_THREADS=1', '--volume', f'{root}:/resume',
           '--workdir', '/resume', '--entrypoint', 'bash', IMAGE, '-c',
           'source /home/dafoamuser/dafoam/loadDAFoam.sh; '
           'exec python3 /resume/resume_nlr.py >> /resume/runner.log 2>&1']
    provenance['container_id'] = subprocess.check_output(cmd, text=True).strip()
    (root / 'launch.json').write_text(json.dumps(provenance, indent=2) + '\n')
    print(json.dumps({k: provenance[k] for k in ('root', 'container', 'container_id')}))


if __name__ == '__main__':
    main()
