#!/usr/bin/env python3
"""Launch one bounded, logged S02 capture on jony3. Never uses Orchestra."""
from datetime import datetime, timezone
import argparse
import hashlib
import json
import math
from pathlib import Path
import shlex
import subprocess

HERE = Path(__file__).resolve().parent
SSH = ['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=10', 'jony3']
IMAGE = 'dafoam/opt-packages:v5.1.0-geograd-stallguard-gmsh'
IMAGE_ID = 'sha256:9ad739b9ae4c3b75528726ae22302f628b7f76121e83092dbd10cdca0f0c92eb'


def remote(args):
    return subprocess.run(SSH + [shlex.join(args)], check=True, capture_output=True, text=True, timeout=30).stdout.strip()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--aoa', type=float, default=10.)
    parser.add_argument('--record', type=Path, default=HERE / 'results/stall_20261208/capture_launch.json')
    args = parser.parse_args()
    if not math.isfinite(args.aoa) or not 0 <= args.aoa <= 22:
        raise SystemExit('incidence must be finite and within [0,22] degrees')
    local = args.record
    if local.exists():
        raise SystemExit('capture launch record exists; inspect prior job before another attempt')
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    root = '/home/jony/dafoamRuns/codex_stall_capture_' + stamp
    name = 'codex-stall-capture-' + stamp.lower()
    if remote(['docker', 'image', 'inspect', IMAGE, '--format', '{{.Id}}']) != IMAGE_ID:
        raise SystemExit('unexpected image')
    # Freeze archived C2 code/CAD/FFD, but use the original undeformed mesh and
    # freshly generated uniform incompressible fields, never a derivative leg.
    prepare = '''
from pathlib import Path
import hashlib,json,math,re,shutil,os
root=Path(ROOT)
parent=root.parent
if shutil.disk_usage(parent).free < 32*1024**3: raise SystemExit('need 32 GiB free disk')
if os.statvfs(parent).f_favail < 200000: raise SystemExit('need 200000 free inodes')
mem={l.split(':')[0]:int(l.split()[1]) for l in Path('/proc/meminfo').read_text().splitlines() if l.startswith('MemAvailable:')}
if mem['MemAvailable'] < 24*1024**2: raise SystemExit('need 24 GiB available memory')
root.mkdir()
case=root/'case';case.mkdir()
src=Path('/home/jony/dafoamRuns/codex_pilot_20261205T102947Z/cases/pilot_c2_tol1e10_a10')
mesh=src.parents[1]/'meshes/m_d100_p1/constant/polyMesh'
rows=[]
def copy(source,target):
    files=[source] if source.is_file() else sorted(p for p in source.rglob('*') if p.is_file())
    records=[{'source':str(p),'relative':str((target if source.is_file() else target/p.relative_to(source)).relative_to(case)),
              'sha256':hashlib.sha256(p.read_bytes()).hexdigest(),'bytes':p.stat().st_size} for p in files]
    target.parent.mkdir(parents=True,exist_ok=True)
    if source.is_dir():shutil.copytree(source,target)
    else:shutil.copy2(source,target)
    for r in records:
        assert hashlib.sha256(Path(r['source']).read_bytes()).hexdigest()==r['sha256']==hashlib.sha256((case/r['relative']).read_bytes()).hexdigest()
    rows.extend(records)
for rel in ('runScript.py','post','cad','FFD','reference','mesh','system','flow_models','0.orig'):
    copy(src/rel,case/rel)
(case/'constant').mkdir()
for p in (src/'constant').iterdir():
    if p.name!='polyMesh':copy(p,case/'constant'/p.name)
copy(mesh,case/'constant/polyMesh')
(root/'source_manifest.json').write_text(json.dumps(rows,indent=2)+'\\n')
assert (case/'reference/analytic_cad/reference.json').is_file()
assert hashlib.sha256((case/'FFD/twoElementFFD.xyz').read_bytes()).hexdigest()=='0533210d4c2bed8104861efcb64b9c20dcb4b270d89f1cff44ae0bd78fc32eba'
shutil.copytree(case/'0.orig',case/'0')
p=case/'0/U';txt=p.read_text();alpha=math.radians(AOA)
txt,n=re.subn(r'internalField\\s+uniform\\s+\\([^)]*\\);',f'internalField uniform ({50*math.cos(alpha):.12g} {50*math.sin(alpha):.12g} 0);',txt,count=1)
assert n==1;p.write_text(txt)
(case/'logs').mkdir()
print(json.dumps({'root':str(root),'source_files':len(rows),'source_bytes':sum(r['bytes'] for r in rows)}))
'''
    prep = subprocess.run(SSH + ['python3 -'], input='ROOT='+repr(root)+'\nAOA='+repr(args.aoa)+'\n'+prepare,
                          text=True, capture_output=True, check=True, timeout=60)
    files = ('capture_stall_state.sh', 'capture_stall_support.py', 'audit_stall_fields.py', 'summarize_stall_fields.py')
    hashes = {}
    for filename in files:
        src = HERE / filename
        subprocess.run(['scp', '-q', str(src), 'jony3:'+root+'/'+filename], check=True, timeout=30)
        hashes[filename] = hashlib.sha256(src.read_bytes()).hexdigest()
        if remote(['sha256sum', root+'/'+filename]).split()[0] != hashes[filename]:
            raise SystemExit('script checksum mismatch')
    uid, gid = remote(['id', '-u']), remote(['id', '-g'])
    group = remote(['docker', 'run', '--rm', IMAGE, 'getent', 'group', 'dafoamuser']).split(':')[2]
    env = {'HOME': '/home/dafoamuser', 'FLOW_MODEL': 'incompressible',
           'BASELINE_AOA': str(args.aoa), 'PRIMAL_STOP_POLICY': 'residual', 'PRIMAL_MIN_RES_TOL': '1e-10',
           'ENABLE_STALL_SLOPE_CONSTRAINT': '0', 'ENABLE_SEPARATION_CONSTRAINT': '1',
           'SEPARATION_MEASURE_MODE': 'separatedAreaFraction', 'SEPARATION_TAU_REF': '1',
           'SEPARATION_SOFTPLUS_BETA': '10', 'IDWARP_USE_ROTATIONS': '0',
           'PROFILE_FAIRNESS_REFERENCE_DIR': 'reference/analytic_cad',
           'OMP_NUM_THREADS': '1', 'OPENBLAS_NUM_THREADS': '1', 'MALLOC_ARENA_MAX': '2', 'N_PROCS': '8'}
    command = ['docker', 'run', '-d', '--name', name, '--restart', 'no', '--cpus', '8',
               '--memory', '16g', '--memory-swap', '16g', '--shm-size', '2g',
               '--user', uid+':'+gid, '--group-add', group,
               '--volume', root+':/campaign', '--workdir', '/campaign', '--entrypoint', 'bash']
    for key,value in env.items():
        command.extend(['--env', key+'='+value])
    command.extend([IMAGE, '-c', 'timeout --signal=TERM --kill-after=60 15000 bash /campaign/capture_stall_state.sh >> /campaign/capture.log 2>&1'])
    # Write a local launch intent before the detached call so an SSH interruption
    # cannot silently cause a duplicate launch on retry.
    record = {'root': root, 'container': name, 'image_id': IMAGE_ID, 'environment': env,
              'source': 'archived C2 code/CAD/FFD; original m_d100_p1 mesh; uniform 0.orig',
              'preparation': json.loads(prep.stdout), 'script_hashes': hashes, 'command': command,
              'no_adjoint': True, 'no_optimization': True, 'state': 'launch_intent'}
    local.parent.mkdir(parents=True, exist_ok=True)
    if local.exists():
        raise SystemExit('capture launch record exists; inspect prior job before another attempt')
    local.write_text(json.dumps(record, indent=2)+'\n')
    record['container_id'] = remote(command)
    record['state'] = remote(['docker', 'inspect', name, '--format', '{{.State.Status}}'])
    local.write_text(json.dumps(record, indent=2)+'\n')
    subprocess.run(['scp', '-q', str(local), 'jony3:'+root+'/launch.json'], check=True, timeout=30)
    print(json.dumps(record, indent=2))


if __name__ == '__main__':
    main()
