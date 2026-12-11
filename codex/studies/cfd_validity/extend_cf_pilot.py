#!/usr/bin/env python3
"""Add two smaller finite-difference steps along flapTranslation y, then re-arm the chain.

9 December 2026. The pilot completed (28 processes). The frozen go rule gave
no-go for one row only: main-element Cf margin along flapTranslation y, where
the central differences are 0.0945 / 0.160 / 0.297 per metre at 0.125 / 0.25 /
0.5 mm against an adjoint of 0.0696. The error falls roughly as h squared and
Richardson extrapolation of the two smallest steps gives 0.0727 (4 % from the
adjoint): the response is strongly curved in this direction and the steps
were too large. Every other row agrees within 0.4 % at its smallest step.

Expectation written before the run: at 0.0625 mm the central difference
should be about 0.076 (error near 9 %), at 0.03125 mm about 0.071. The go
rule itself is unchanged; it is applied to the pilot plus these four legs.
If the error does not fall below 20 %, the no-go stands.

Actions: one MPI-8 container for the four legs (same seed, same settings),
then a host driver merges the results and hands over to driver_v2.sh
(decision, caps from the finished polar, optimization).
"""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shlex
import subprocess

HERE = Path(__file__).resolve().parent
SSH = ['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=10', 'jony3']
RESULTS = HERE / 'results/cf_margin_20261208'
CHAIN = json.loads((RESULTS / 'chain/launch.json').read_text())
PLAN = json.loads((HERE / 'cf_chain_plan.json').read_text())
PILOT_PLAN = json.loads((HERE / 'cf_pilot_plan.json').read_text())
RECORD = RESULTS / 'pilot/extension_launch.json'
STEPS = [0.00003125, 0.0000625]
MEMORY = '32g'

MERGE = r'''
import json, shutil, sys
from pathlib import Path
pilot, ext, merged, plan = map(Path, sys.argv[1:5])
if merged.exists():
    raise SystemExit('merged directory exists')
(merged / 'results').mkdir(parents=True)
count = 0
for root in (pilot, ext):
    for record in sorted((root / 'results').glob('*/record.json')):
        if json.loads(record.read_text()).get('status') != 'completed':
            continue
        target = merged / 'results' / record.parent.name
        target.mkdir()
        for name in ('record.json', 'derivative.json'):
            shutil.copy2(record.parent / name, target / name)
        count += 1
shutil.copy2(plan, merged / 'pilot_plan.json')
shutil.copytree(pilot / 'template/post', merged / 'template/post')
(merged / 'status.json').write_text(json.dumps({'stage': 'merged', 'processes': count}) + '\n')
print('merged', count)
'''

DRIVER = r'''#!/usr/bin/env bash
# Host driver v3: wait for the extension legs, merge, then hand over to driver_v2.sh.
set -uo pipefail
chain=$1; pilot_root=$2; ext_root=$3; ext_container=$4; shift 4
exec >> "$chain/chain.log" 2>&1
note() {
    printf '{"stage":"%s","detail":"%s","time":"%s"}\n' "$1" "${2:-}" "$(date -u +%FT%TZ)" > "$chain/status.json.tmp"
    mv "$chain/status.json.tmp" "$chain/status.json"
    echo "$(date -u +%FT%TZ) $1 ${2:-}"
}
note waiting_for_pilot_extension "$ext_container"
while [ "$(docker inspect -f '{{.State.Running}}' "$ext_container" 2>/dev/null)" = true ]; do
    docker wait "$ext_container" >/dev/null
    sleep 5
done
if ! python3 "$chain/merge_pilot.py" "$pilot_root" "$ext_root" "$chain/pilot_merged" "$chain/merged_plan.json"; then
    note stopped_merge_failed
    exit 1
fi
exec "$chain/driver_v2.sh" "$chain" "$chain/pilot_merged" "$ext_container" "$@"
'''


def remote(command, timeout=120, **kwargs):
    return subprocess.run(SSH + [command], check=True, capture_output=True, text=True,
                          timeout=timeout, **kwargs).stdout.strip()


def leg(h):
    increments = {'patchV': [0.0, 0.0], 'flapRotation': [0.0], 'flapTranslation': [0.0, h],
                  'mainShape': [0.0] * 14, 'flapShape': [0.0] * 10}
    tag = 'p' if h > 0 else 'm'
    return {'id': f'flapty_{tag}{abs(h):g}', 'phase': 1, 'task': 'derivative_point',
            'role': 'finite-difference leg from the seed (extension)', 'direction': 'flapty', 'h': h,
            'legs': [{'label': f'flapty_{tag}{abs(h):g}', 'increments': increments}], 'critical': False}


def main():
    if RECORD.exists():
        raise SystemExit('extension record exists; inspect before another attempt')
    root, pilot_root = CHAIN['root'], CHAIN['pilot_root']
    polar, opt = CHAIN['containers']['polar'], CHAIN['containers']['optimization']
    image = PLAN['image']['id']
    running = remote("docker ps --format '{{.Names}}'").split()
    if any(n.startswith('codex-') for n in running):
        raise SystemExit(f'codex containers already running: {running}')
    if remote(f"ps -eo args | grep '[d]river.*sh {root}' || true"):
        raise SystemExit('a chain driver is still running')
    jobs = [leg(sign * h) for h in STEPS for sign in (1.0, -1.0)]
    ext_plan = {key: PILOT_PLAN[key] for key in ('schema_version', 'image', 'base_state', 'seed', 'sensor',
                                                 'environment', 'primal', 'adjoint')}
    ext_plan.update(name='C03 extension: smaller flapTranslation y steps',
                    frozen='2026-12-09, before launch',
                    expectation='central difference of mainCfMargin near 0.076 at 0.0625 mm and 0.071 at '
                                '0.03125 mm (Richardson 0.0727, adjoint 0.0696); go rule unchanged',
                    budget={'primal_solves': len(jobs), 'adjoint_right_hand_sides': 0, 'deadline_s': 7200,
                            'cpus': 8, 'memory': '16g', 'swap': 'none'}, jobs=jobs)
    merged_plan = json.loads(json.dumps(PILOT_PLAN))
    for direction in merged_plan['directions']:
        if direction['id'] == 'flapty':
            direction['steps'] = sorted(STEPS + direction['steps'])
    merged_plan['jobs'] += jobs
    merged_plan['extension'] = {'date': '2026-12-09', 'added_steps_m': STEPS, 'reason': __doc__.split('\n\n')[1],
                                'expectation': ext_plan['expectation']}
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    ext_root = '/home/jony/dafoamRuns/codex_cf_pilot_ext_' + stamp
    name = 'codex-cf-pilot-ext-' + stamp.lower()
    remote(f'mkdir {shlex.quote(ext_root)} && cp -a {shlex.quote(pilot_root)}/template {shlex.quote(ext_root)}/template')
    hashes = {}
    uploads = [(json.dumps(ext_plan, indent=1) + '\n', ext_root + '/pilot_plan.json'),
               (json.dumps(merged_plan, indent=1) + '\n', root + '/merged_plan.json'),
               (MERGE, root + '/merge_pilot.py'), (DRIVER, root + '/driver_v3.sh'),
               ((HERE / 'cf_pilot_job.py').read_text(), ext_root + '/cf_pilot_job.py'),
               ((HERE / 'cf_pilot_analysis.py').read_text(), ext_root + '/cf_pilot_analysis.py'),
               ((HERE / 'cf_pilot_analysis.py').read_text(), root + '/cf_pilot_analysis.py')]
    for text, target in uploads:
        subprocess.run(SSH + ['cat > ' + shlex.quote(target)], input=text, text=True, check=True, timeout=30)
        digest = hashlib.sha256(text.encode()).hexdigest()
        if remote('sha256sum ' + shlex.quote(target)).split()[0] != digest:
            raise SystemExit('checksum mismatch: ' + target)
        hashes[target] = digest
    remote(f'chmod +x {shlex.quote(root)}/driver_v3.sh')
    uid, gid = remote('id -u'), remote('id -g')
    group = remote('docker run --rm --pull never --entrypoint getent ' + image + ' group dafoamuser').split(':')[2]
    load = 'source /home/dafoamuser/dafoam/loadDAFoam.sh >/dev/null 2>&1; command -v mpirun >/dev/null || exit 9; '
    command = ['docker', 'run', '-d', '--pull', 'never', '--name', name, '--restart', 'no', '--cpus', '8',
               '--memory', '16g', '--memory-swap', '16g', '--shm-size', '2g', '--user', uid + ':' + gid,
               '--group-add', group, '--env', 'HOME=/home/dafoamuser', '--volume', ext_root + ':/campaign',
               '--workdir', '/campaign', '--entrypoint', 'bash', image, '-c',
               load + 'timeout --signal=TERM --kill-after=120 7800 python3 /campaign/cf_pilot_job.py '
                      '>> /campaign/pilot.log 2>&1']
    record = {'time_utc': datetime.now(timezone.utc).isoformat(), 'ext_root': ext_root, 'container': name,
              'steps_m': STEPS, 'expectation': ext_plan['expectation'], 'sha256': hashes, 'state': 'intent'}
    RECORD.write_text(json.dumps(record, indent=2) + '\n')
    record['container_id'] = remote(shlex.join(command))
    env_args = []
    for key, value in PLAN['optimization']['environment'].items():
        env_args += ['--env', f'{key}={value}']
    args = [root + '/driver_v3.sh', root, pilot_root, ext_root, name,
            polar, opt, image, uid, gid, group, str(PLAN['cap_margin_deg']), MEMORY] + env_args
    remote('nohup setsid ' + ' '.join(map(shlex.quote, args)) + ' >/dev/null 2>&1 < /dev/null & echo started')
    record['state'] = 'armed'
    RECORD.write_text(json.dumps(record, indent=2) + '\n')
    print(json.dumps({k: record[k] for k in ('ext_root', 'container', 'state', 'expectation')}, indent=2))


if __name__ == '__main__':
    main()
