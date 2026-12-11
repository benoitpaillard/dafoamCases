#!/usr/bin/env python3
"""Launch the C02 frozen-field function comparison on jony3 (no primal).

Private copies of the two qualified incompressible captures (10 and 10.5
deg) receive their saved final state as the start fields. The old and the
new image then evaluate every DAFoam function with `-task function_values`,
on 1 and 8 ranks. One 8-CPU slot, the two images run one after the other.
Sources are read only. Never uses Orchestra.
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
OLD_ID = 'sha256:9ad739b9ae4c3b75528726ae22302f628b7f76121e83092dbd10cdca0f0c92eb'
NEW_TAG = 'dafoam/opt-packages:v5.1.0-geograd-stallguard-gmsh-cfmargin-20261208'
RECORD = HERE / 'results/cf_margin_20261208/equivalence_launch.json'
STATES = {'a10': ('/home/jony/dafoamRuns/codex_stall_capture_20261208T093615Z/case', '8102'),
          'a10p5': ('/home/jony/dafoamRuns/codex_stall_capture_20261208T133421Z/case', '8699')}
ENV = {'HOME': '/home/dafoamuser', 'FLOW_MODEL': 'incompressible', 'PRIMAL_STOP_POLICY': 'residual',
       'PRIMAL_MIN_RES_TOL': '1e-10', 'ENABLE_STALL_SLOPE_CONSTRAINT': '0',
       'ENABLE_SEPARATION_CONSTRAINT': '1', 'SEPARATION_MEASURE_MODE': 'separatedAreaFraction',
       'SEPARATION_TAU_REF': '1', 'SEPARATION_SOFTPLUS_BETA': '10', 'IDWARP_USE_ROTATIONS': '0',
       'PROFILE_FAIRNESS_REFERENCE_DIR': 'reference/analytic_cad', 'OMP_NUM_THREADS': '1',
       'OPENBLAS_NUM_THREADS': '1', 'MALLOC_ARENA_MAX': '2'}

PREPARE = r'''
import hashlib, json, shutil, sys
from pathlib import Path
root = Path(sys.argv[1]); states = json.loads(sys.argv[2])
if shutil.disk_usage(root.parent).free < 32 * 1024**3:
    raise SystemExit('need 32 GiB free disk')
(root / 'templates').mkdir(parents=True)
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
for name, (case, instant) in states.items():
    case = Path(case); dest = root / 'templates' / name
    for rel in ('cad', 'FFD', 'reference', 'mesh', 'system', 'flow_models', '0.orig'):
        copy(case / rel, dest / rel)
    for p in (case / 'constant').iterdir():
        if p.name != 'polyMesh':
            copy(p, dest / 'constant' / p.name)
    for p in (case / 'constant/polyMesh').iterdir():
        if not p.name.startswith('points'):
            copy(p, dest / 'constant/polyMesh' / p.name)
    # Mesh coordinates and fields of the saved final state become the start state.
    copy(case / instant / 'polyMesh/points.gz', dest / 'constant/polyMesh/points.gz')
    for field in ('U', 'p', 'nuTilda', 'nut', 'phi'):
        copy(case / instant / (field + '.gz'), dest / '0' / (field + '.gz'))
    copy(case / 'logs/primary_state.json', dest / 'recorded_primary_state.json')
(root / 'template_manifest.json').write_text(json.dumps(rows, indent=1) + '\n')
print(json.dumps({'files': len(rows)}))
'''

DRIVER = r'''#!/usr/bin/env bash
# Host driver: old image, then new image; one 8-CPU slot, sequential.
set -uo pipefail
root=$1; uid=$2; gid=$3; group=$4; old=$5; new=$6; shift 6
exec >> "$root/driver.log" 2>&1
for role in old new; do
    image=$old; [[ $role == new ]] && image=$new
    echo "$(date -u +%FT%TZ) start $role $image"
    docker run --rm --pull never --name "$(basename "$root" | tr 'A-Z_' 'a-z-')-$role" \
        --cpus 8 --memory 16g --memory-swap 16g --shm-size 2g \
        --user "$uid:$gid" --group-add "$group" --volume "$root:/campaign" --workdir /campaign \
        --env ROLE=$role "$@" --entrypoint bash "$image" \
        -c 'timeout --signal=TERM --kill-after=60 14400 bash /campaign/function_equivalence_job.sh >> /campaign/job_'$role'.log 2>&1'
    code=$?
    echo "$(date -u +%FT%TZ) end $role exit $code"
    if [[ $code != 0 ]]; then
        printf '{"state":"failed","role":"%s","exit_code":%s}\n' "$role" "$code" > "$root/status.json"
        exit 1
    fi
done
printf '{"state":"completed","time":"%s"}\n' "$(date -u +%FT%TZ)" > "$root/status.json"
'''


def remote(command, timeout=120, **kwargs):
    return subprocess.run(SSH + [command], check=True, capture_output=True, text=True,
                          timeout=timeout, **kwargs).stdout.strip()


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    if RECORD.exists():
        raise SystemExit('equivalence launch record exists; inspect the previous job first')
    if remote('docker image inspect ' + OLD_ID + ' --format {{.Id}}') != OLD_ID:
        raise SystemExit('reference image missing')
    new_id = remote('docker image inspect ' + shlex.quote(NEW_TAG) + ' --format {{.Id}}')
    running = remote("docker ps --format '{{.Names}}'").split()
    codex = [n for n in running if n.startswith('codex-')]
    if len(codex) > 1:
        raise SystemExit(f'campaign limit of two 8-CPU slots: already running {codex}')
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    root = '/home/jony/dafoamRuns/codex_cf_equivalence_' + stamp
    prep = subprocess.run(SSH + ['python3 - ' + shlex.quote(root) + ' ' + shlex.quote(json.dumps(STATES))],
                          input=PREPARE, text=True, capture_output=True, check=True, timeout=300)
    # Current project code (run script and post/) into every template.
    code_hashes = {'runScript.py': sha(PROJECT / 'runScript.py')}
    for state in STATES:
        dest = f'jony3:{root}/templates/{state}/'
        subprocess.run(['rsync', '-a', '-e', 'ssh -o BatchMode=yes', '--exclude', '__pycache__',
                        str(PROJECT / 'runScript.py'), str(PROJECT / 'post'), dest], check=True, timeout=300)
        if remote(f'sha256sum {shlex.quote(root)}/templates/{state}/runScript.py').split()[0] != code_hashes['runScript.py']:
            raise SystemExit('run script checksum mismatch')
    job = HERE / 'function_equivalence_job.sh'
    subprocess.run(['scp', '-q', str(job), f'jony3:{root}/function_equivalence_job.sh'], check=True, timeout=30)
    code_hashes['function_equivalence_job.sh'] = sha(job)
    subprocess.run(SSH + ['cat > ' + shlex.quote(root + '/driver.sh') + ' && chmod +x ' + shlex.quote(root + '/driver.sh')],
                   input=DRIVER, text=True, check=True, timeout=30)
    uid, gid = remote('id -u'), remote('id -g')
    group = remote('docker run --rm --pull never ' + OLD_ID + ' getent group dafoamuser').split(':')[2]
    # tauRef/(beta q): the cfMargin limit that must reproduce the witness.
    state = json.loads(remote(f'cat {shlex.quote(root)}/templates/a10/recorded_primary_state.json'))
    flow = state['flow_model']
    limit_width = flow['tau_to_solver'] * 1.0 / (10.0 * flow['dynamic_pressure'])
    env = dict(ENV, LIMIT_WIDTH=repr(limit_width))
    args = [root + '/driver.sh', root, uid, gid, group, OLD_ID, new_id]
    for key, value in env.items():
        args += ['--env', f'{key}={value}']
    record = {'root': root, 'old_image_id': OLD_ID, 'new_image_tag': NEW_TAG, 'new_image_id': new_id,
              'states': STATES, 'environment': env, 'code_sha256': code_hashes,
              'templates': json.loads(prep.stdout), 'other_codex_containers': codex,
              'no_primal': True, 'no_adjoint': True, 'state': 'launch_intent'}
    RECORD.parent.mkdir(parents=True, exist_ok=True)
    RECORD.write_text(json.dumps(record, indent=2) + '\n')
    remote('nohup setsid ' + ' '.join(map(shlex.quote, args)) + ' >/dev/null 2>&1 < /dev/null & echo started')
    record['state'] = 'started'
    record['started_utc'] = datetime.now(timezone.utc).isoformat()
    RECORD.write_text(json.dumps(record, indent=2) + '\n')
    subprocess.run(['scp', '-q', str(RECORD), f'jony3:{root}/launch.json'], check=True, timeout=30)
    print(json.dumps({k: record[k] for k in ('root', 'state', 'new_image_id', 'started_utc')}, indent=2))


if __name__ == '__main__':
    main()
