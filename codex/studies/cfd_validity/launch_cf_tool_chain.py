#!/usr/bin/env python3
"""Prepare and arm the stall-limited optimization chain on jony3.

A detached host driver waits for the gradient pilot, applies the frozen go
rule, runs the baseline calibration polar, computes the caps and launches
one bounded optimization. One 8-CPU container at a time, and never more than
one other codex container running. Every stage writes its status; a no-go, a
failed calibration or a failed stage stops the chain. Never uses Orchestra.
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
RECORD = HERE / 'results/cf_margin_20261208/chain/launch.json'
PILOT_RECORD = HERE / 'results/cf_margin_20261208/pilot/launch.json'
CHAIN_PLAN = HERE / 'cf_chain_plan.json'
POLAR_PLAN = HERE / 'cf_polar_plan.json'
SCRIPTS = ('cf_pilot_job.py', 'cf_pilot_analysis.py', 'cf_caps_from_polar.py', 'cf_opt_job.sh')

PREPARE = r'''
import hashlib, json, re, shutil, sys
from pathlib import Path
root = Path(sys.argv[1]); case = Path(sys.argv[2]); instant = sys.argv[3]; cap = sys.argv[4]
if shutil.disk_usage(root.parent).free < 32 * 1024**3:
    raise SystemExit('need 32 GiB free disk')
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
for dest in (root / 'polar/template', root / 'opt/case'):
    dest.mkdir(parents=True)
    # Geometry, FFD, fairness reference, dictionaries and the ORIGINAL mesh of the capture.
    for rel in ('cad', 'FFD', 'reference', 'mesh', 'system', 'flow_models', '0.orig', 'constant'):
        copy(case / rel, dest / rel)
    # Seed: saved final fields of the base state are the start fields.
    for field in ('U', 'p', 'nuTilda', 'nut', 'phi'):
        copy(case / instant / (field + '.gz'), dest / '0' / (field + '.gz'))
    assert (dest / 'reference/analytic_cad/reference.json').is_file()
    # Iteration cap: a trial that does not converge fails fast (recorded edit).
    path = dest / 'system/controlDict'
    text = path.read_text()
    text, n1 = re.subn(r'^(endTime\s+)[\d.eE+-]+;', r'\g<1>' + cap + ';', text, flags=re.M)
    text, n2 = re.subn(r'^(writeInterval\s+)[\d.eE+-]+;', r'\g<1>' + cap + ';', text, flags=re.M)
    assert n1 == 1 and n2 == 1
    path.write_text(text)
(root / 'template_manifest.json').write_text(json.dumps(rows, indent=1) + '\n')
print(json.dumps({'files': len(rows), 'iteration_cap': cap}))
'''

DRIVER = r'''#!/usr/bin/env bash
# Host driver of the chain: pilot verdict -> calibration polar -> caps -> optimization.
set -uo pipefail
chain=$1; pilot_root=$2; pilot_container=$3; image=$4; uid=$5; gid=$6; group=$7; stamp=$8; margin=$9
shift 9   # the rest: --env KEY=VALUE pairs of the optimization
exec >> "$chain/chain.log" 2>&1
status() {
    printf '{"stage":"%s","detail":"%s","time":"%s"}\n' "$1" "${2:-}" "$(date -u +%FT%TZ)" > "$chain/status.json.tmp"
    mv "$chain/status.json.tmp" "$chain/status.json"
    echo "$(date -u +%FT%TZ) $1 ${2:-}"
}
limits=(--pull never --cpus 8 --memory 16g --memory-swap 16g --shm-size 2g --user "$uid:$gid"
        --group-add "$group" --env HOME=/home/dafoamuser)
load='source /home/dafoamuser/dafoam/loadDAFoam.sh >/dev/null 2>&1; command -v mpirun >/dev/null || exit 9; '
wait_slot() {  # never more than one other codex container
    until [ "$(docker ps --format '{{.Names}}' | grep -c '^codex-')" -le 1 ]; do sleep 60; done
}

status waiting_for_pilot "$pilot_container"
while [ "$(docker inspect -f '{{.State.Running}}' "$pilot_container" 2>/dev/null)" = true ]; do
    docker wait "$pilot_container" >/dev/null
    sleep 5
done
cp "$pilot_root/status.json" "$chain/pilot_status.json" 2>/dev/null || true

status pilot_decision
docker run --rm --pull never --cpus 1 --memory 2g --memory-swap 2g --user "$uid:$gid" --group-add "$group" \
    --env HOME=/home/dafoamuser --volume "$pilot_root:/pilot:ro" --volume "$chain:/chain" --entrypoint bash "$image" \
    -c "${load}python3 /chain/cf_pilot_analysis.py --plan /pilot/pilot_plan.json --results /pilot/results \
        --post /pilot/template/post --output /chain/pilot_analysis.json --decision /chain/pilot_decision.json"
go=$(python3 -c "import json; print(json.load(open('$chain/pilot_decision.json'))['go'])" 2>/dev/null)
if [ "$go" != True ]; then
    status stopped_no_go "see pilot_decision.json"
    exit 0
fi

wait_slot
status calibration_polar
docker run --rm --name "codex-cf-polar-$stamp" "${limits[@]}" --volume "$chain/polar:/campaign" \
    --workdir /campaign --entrypoint bash "$image" \
    -c "${load}timeout --signal=TERM --kill-after=120 37200 python3 /campaign/cf_pilot_job.py >> /campaign/pilot.log 2>&1"
echo "polar container exit $?"
if ! python3 "$chain/cf_caps_from_polar.py" --results "$chain/polar/results" --margin "$margin" \
        --output "$chain/caps.json"; then
    status stopped_no_caps "see caps.json"
    exit 0
fi

wait_slot
status optimization
docker run --rm --name "codex-cf-opt-$stamp" "${limits[@]}" "$@" --volume "$chain:/campaign" \
    --workdir /campaign --entrypoint bash "$image" \
    -c 'bash /campaign/cf_opt_job.sh >> /campaign/opt/job.log 2>&1'
code=$?
status finished "optimization container exit $code"
'''

SETUP_CHECK = ('source /home/dafoamuser/dafoam/loadDAFoam.sh >/dev/null 2>&1; set -e; cp -a /campaign/opt/case /tmp/check; '
               'cd /tmp/check; CF_MARGIN_MAIN_CAP=0.12 CF_MARGIN_FLAP_CAP=0.12 python3 runScript.py -task setup_only '
               '-optimizer Uno > /campaign/setup_check.log 2>&1 || true; '
               'grep -q "setup completed successfully" /campaign/setup_check.log && echo "setup completed successfully" '
               '|| { echo SETUP_FAILED; grep -v "matplotlib\\|warnings.warn" /campaign/setup_check.log | tail -15; }')


def remote(command, timeout=120, **kwargs):
    return subprocess.run(SSH + [command], check=True, capture_output=True, text=True,
                          timeout=timeout, **kwargs).stdout.strip()


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    if RECORD.exists():
        raise SystemExit('chain launch record exists; inspect the previous chain first')
    plan = json.loads(CHAIN_PLAN.read_text())
    pilot = json.loads(PILOT_RECORD.read_text())
    image = plan['image']
    if remote('docker image inspect ' + shlex.quote(image['tag']) + ' --format {{.Id}}') != image['id']:
        raise SystemExit('image missing or different from the frozen plan')
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ').lower()
    root = '/home/jony/dafoamRuns/codex_cf_chain_' + stamp.upper()
    base = plan['base_state']
    prep = subprocess.run(
        SSH + ['python3 - ' + ' '.join(map(shlex.quote, [root, base['source_case'], base['time'],
                                                         str(plan['iteration_cap'])]))],
        input=PREPARE, text=True, capture_output=True, check=True, timeout=300)
    hashes = {'runScript.py': sha(PROJECT / 'runScript.py'), 'cf_chain_plan.json': sha(CHAIN_PLAN),
              'cf_polar_plan.json': sha(POLAR_PLAN)}
    for dest in ('polar/template', 'opt/case'):
        subprocess.run(['rsync', '-a', '-e', 'ssh -o BatchMode=yes', '--exclude', '__pycache__',
                        str(PROJECT / 'runScript.py'), str(PROJECT / 'post'), f'jony3:{root}/{dest}/'],
                       check=True, timeout=300)
        if remote(f'sha256sum {shlex.quote(root)}/{dest}/runScript.py').split()[0] != hashes['runScript.py']:
            raise SystemExit('run script checksum mismatch')
    copies = [(CHAIN_PLAN, 'chain_plan.json'), (POLAR_PLAN, 'polar/pilot_plan.json')]
    copies += [(HERE / s, s) for s in SCRIPTS]
    copies += [(HERE / s, 'polar/' + s) for s in ('cf_pilot_job.py', 'cf_pilot_analysis.py')]
    for source, target in copies:
        subprocess.run(['scp', '-q', str(source), f'jony3:{root}/{target}'], check=True, timeout=30)
        if remote(f'sha256sum {shlex.quote(root)}/{target}').split()[0] != sha(source):
            raise SystemExit('checksum mismatch: ' + target)
        hashes[target] = sha(source)
    subprocess.run(SSH + ['cat > ' + shlex.quote(root + '/driver.sh') + ' && chmod +x ' + shlex.quote(root + '/driver.sh')],
                   input=DRIVER, text=True, check=True, timeout=30)
    uid, gid = remote('id -u'), remote('id -g')
    group = remote('docker run --rm --pull never --entrypoint getent ' + image['id'] + ' group dafoamuser').split(':')[2]
    env = plan['optimization']['environment']
    env_args = []
    for key, value in env.items():
        env_args += ['--env', f'{key}={value}']
    # One-CPU model-construction check of the optimization problem (no primal).
    check = ['docker', 'run', '--rm', '--pull', 'never', '--cpus', '1', '--memory', '6g', '--memory-swap', '6g',
             '--user', uid + ':' + gid, '--group-add', group] + env_args + [
             '--volume', root + ':/campaign', '--entrypoint', 'bash', image['id'], '-c', SETUP_CHECK]
    setup = remote(shlex.join(check), timeout=900)
    if 'setup completed successfully' not in setup:
        raise SystemExit('optimization model construction check failed: ' + setup)
    args = [root + '/driver.sh', root, pilot['root'], pilot['container'], image['id'], uid, gid, group, stamp,
            str(plan['cap_margin_deg'])] + env_args
    record = {'root': root, 'pilot_root': pilot['root'], 'pilot_container': pilot['container'], 'image': image,
              'code_sha256': hashes, 'template': json.loads(prep.stdout), 'setup_check': setup,
              'containers': {'polar': 'codex-cf-polar-' + stamp, 'optimization': 'codex-cf-opt-' + stamp},
              'state': 'launch_intent'}
    RECORD.parent.mkdir(parents=True, exist_ok=True)
    RECORD.write_text(json.dumps(record, indent=2) + '\n')
    remote('nohup setsid ' + ' '.join(map(shlex.quote, args)) + ' >/dev/null 2>&1 < /dev/null & echo started')
    record['state'] = 'armed'
    record['armed_utc'] = datetime.now(timezone.utc).isoformat()
    RECORD.write_text(json.dumps(record, indent=2) + '\n')
    subprocess.run(['scp', '-q', str(RECORD), f'jony3:{root}/launch.json'], check=True, timeout=30)
    print(json.dumps({k: record[k] for k in ('root', 'state', 'setup_check', 'containers', 'armed_utc')}, indent=2))


if __name__ == '__main__':
    main()
