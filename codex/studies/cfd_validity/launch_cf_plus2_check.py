#!/usr/bin/env python3
"""Mantle +2 check of the baseline and of the optimized shape (jony3, two MPI-8 slots).

Selects the best feasible design from the finished optimization history, then
runs one incidence sweep per shape on the Mantle +2 mesh of the same geometry
(m_d100_p2_g0.20, 173,375 cells). The optimized shape is obtained by the same
FFD/IDWarp deformation applied to the +2 mesh. Each sweep is one process:
cold start at its first incidence, then every incidence continues from the
previous one, upwards. Residual target 1e-7 with an iteration cap of 12000
per incidence: earlier +2 runs reached such a cap with CL stable to 1e-4, so
a capped point is labelled, not treated as converged. No adjoint, no
optimization.
"""
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import shlex
import subprocess

HERE = Path(__file__).resolve().parent
SSH = ['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=10', 'jony3']
RESULTS = HERE / 'results/cf_margin_20261208'
CHAIN = json.loads((RESULTS / 'chain/launch.json').read_text())
PLAN = json.loads((HERE / 'cf_chain_plan.json').read_text())
POLAR = json.loads((HERE / 'cf_polar_plan.json').read_text())
RECORD = RESULTS / 'chain/plus2_launch.json'
MESH = '/home/jony/dafoamRuns/codex_cfd_validity_20261202T150820Z/meshes/m_d100_p2_g0.20/constant/polyMesh'
BASE_AOA = 10.5
SIZES = {'patchV': 2, 'flapRotation': 1, 'flapTranslation': 2, 'mainShape': 14, 'flapShape': 10}
CAP = 12000

PREPARE = r'''
import json, math, re, shutil, sys
from pathlib import Path
chain, mesh, cap = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
first = json.loads(sys.argv[4])
root = chain / 'plus2'
root.mkdir()
for name, alpha in first.items():
    dest = root / name
    shutil.copytree(chain / 'polar/template', dest / 'template', symlinks=True)
    case = dest / 'template'
    shutil.rmtree(case / 'constant/polyMesh')
    shutil.copytree(mesh, case / 'constant/polyMesh')
    # Cold start: uniform fields of the flow model, freestream at the first incidence.
    shutil.rmtree(case / '0')
    shutil.copytree(case / '0.orig', case / '0')
    path = case / '0/U'
    text = path.read_text()
    a = math.radians(alpha)
    text, n = re.subn(r'internalField\s+uniform\s+\([^)]*\);',
                      f'internalField uniform ({50 * math.cos(a):.12g} {50 * math.sin(a):.12g} 0);', text, count=1)
    assert n == 1
    path.write_text(text)
    path = case / 'system/controlDict'
    text = path.read_text()
    text, n1 = re.subn(r'^(endTime\s+)[\d.eE+-]+;', r'\g<1>' + cap + ';', text, flags=re.M)
    text, n2 = re.subn(r'^(writeInterval\s+)[\d.eE+-]+;', r'\g<1>' + cap + ';', text, flags=re.M)
    assert n1 == 1 and n2 == 1
    path.write_text(text)
    for script in ('cf_pilot_job.py', 'cf_pilot_analysis.py'):
        shutil.copy2(chain / 'polar' / script, dest / script)
print('prepared', sorted(first))
'''


def remote(command, timeout=300, **kwargs):
    return subprocess.run(SSH + [command], check=True, capture_output=True, text=True,
                          timeout=timeout, **kwargs).stdout.strip()


def sweep_job(name, design, alphas):
    legs = []
    for alpha in alphas:
        increments = {group: list(design.get(group, [0.0] * size)) for group, size in SIZES.items()}
        increments['patchV'] = [0.0, alpha - BASE_AOA]
        legs.append({'label': f'{name}_aoa_{alpha:g}', 'increments': increments})
    return {'id': name + '_sweep', 'phase': 1, 'task': 'derivative_point', 'critical': False,
            'role': 'upward incidence sweep on Mantle +2, each incidence continued from the previous one',
            'legs': legs}


def main():
    if RECORD.exists():
        raise SystemExit('+2 launch record exists; inspect before another attempt')
    root, image = CHAIN['root'], PLAN['image']['id']
    running = [n for n in remote("docker ps --format '{{.Names}}'").split() if n.startswith('codex-')]
    if running:
        raise SystemExit(f'codex containers still running: {running}')
    uid, gid = remote('id -u'), remote('id -g')
    group = remote('docker run --rm --pull never --entrypoint getent ' + image + ' group dafoamuser').split(':')[2]
    load = 'source /home/dafoamuser/dafoam/loadDAFoam.sh >/dev/null 2>&1; '
    common = ['--pull', 'never', '--user', uid + ':' + gid, '--group-add', group, '--env', 'HOME=/home/dafoamuser']
    select = ['docker', 'run', '--rm', '--cpus', '1', '--memory', '2g', '--memory-swap', '2g'] + common + [
        '--volume', root + ':/chain', '--entrypoint', 'bash', image, '-c',
        load + 'python3 /chain/cf_opt_best.py --history /chain/opt/case/OptView.hst '
               '--settings /chain/opt/case/logs/optimizer_settings.json '
               '--polar-template-plan /chain/polar/pilot_plan.json --output /chain/best.json '
               '--polar-plan /chain/optpolar_plan.json 2>/dev/null | tail -1']
    selection = json.loads(remote(shlex.join(select)))
    best = json.loads(remote(f'cat {shlex.quote(root)}/best.json'))['best']
    design = {k: v for k, v in best['design'].items() if k != 'patchV'}
    design_aoa = best['aoa_deg']
    sweeps = {
        # Baseline: design point 10.5 deg; the +1 maximum was at 11.0 deg and +2 is expected later.
        'base': ({}, [BASE_AOA + d for d in (0.0, 0.5, 1.0, 1.5, 2.0, 2.5, 3.0)]),
        # Optimized shape: from 0.5 deg below its design incidence.
        'opt': (design, [design_aoa + d for d in (-0.5, 0.0, 0.5, 1.0, 1.5, 2.0, 2.5, 3.0)]),
    }
    env = dict(POLAR['environment'], PRIMAL_MIN_RES_TOL='1e-7')
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ').lower()
    first = {name: alphas[0] for name, (_d, alphas) in sweeps.items()}
    prep = subprocess.run(SSH + ['python3 - ' + ' '.join(map(shlex.quote, [root, MESH, str(CAP), json.dumps(first)]))],
                          input=PREPARE, text=True, capture_output=True, check=True, timeout=600)
    record = {'time_utc': datetime.now(timezone.utc).isoformat(), 'root': root + '/plus2', 'mesh': MESH,
              'selection': selection, 'design_aoa_deg': design_aoa, 'design': design,
              'prepare': prep.stdout.strip(), 'containers': {}, 'sweeps': {k: v[1] for k, v in sweeps.items()}}
    RECORD.write_text(json.dumps(record, indent=2) + '\n')
    for name, (shape, alphas) in sweeps.items():
        plan = {'schema_version': 1, 'name': f'Mantle +2 incidence sweep, {name}', 'image': PLAN['image'],
                'mesh': 'Mantle +2 (m_d100_p2_g0.20, 173375 cells), fixed connectivity',
                'seed': 'cold uniform start at the first incidence; then each incidence from the previous one',
                'environment': env,
                'primal': {'residual_target': 1e-7, 'iteration_cap': CAP, 'timeout_s_per_solve': 21600,
                           'mpi_ranks': 8, 'rule': 'a capped or failed incidence is labelled; no cap is adapted'},
                'adjoint': {'timeout_s_total': 0},
                'budget': {'primal_solves': len(alphas), 'adjoint_right_hand_sides': 0, 'deadline_s': 172800,
                           'cpus': 8, 'memory': '16g', 'swap': 'none'},
                'jobs': [sweep_job(name, shape, alphas)]}
        target = f'{root}/plus2/{name}/pilot_plan.json'
        subprocess.run(SSH + ['cat > ' + shlex.quote(target)], input=json.dumps(plan, indent=1) + '\n',
                       text=True, check=True, timeout=30)
        container = f'codex-cf-plus2-{name}-{stamp}'
        command = ['docker', 'run', '-d', '--name', container, '--restart', 'no', '--cpus', '8', '--memory', '16g',
                   '--memory-swap', '16g', '--shm-size', '2g'] + common + [
                   '--volume', f'{root}/plus2/{name}:/campaign', '--workdir', '/campaign', '--entrypoint', 'bash',
                   image, '-c', load + 'command -v mpirun >/dev/null || exit 9; timeout --signal=TERM '
                                      '--kill-after=120 173400 python3 /campaign/cf_pilot_job.py >> /campaign/pilot.log 2>&1']
        record['containers'][name] = {'name': container, 'id': remote(shlex.join(command))}
        RECORD.write_text(json.dumps(record, indent=2) + '\n')
    print(json.dumps({k: record[k] for k in ('root', 'selection', 'design_aoa_deg', 'containers', 'sweeps')}, indent=2))


if __name__ == '__main__':
    main()
