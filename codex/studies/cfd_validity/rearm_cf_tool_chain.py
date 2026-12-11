#!/usr/bin/env python3
"""Resume the gradient pilot with more memory and re-arm the chain behind it.

9 December 2026: the pilot's adjoint task was killed by the 16 GiB container
limit (OOM while forming the mesh-coordinate product after the first adjoint
solve). Actions, in this order:

  1. raise the pilot container limit to 32 GiB and restart it (completed
     processes are skipped; the failed attempt is kept aside by the runner)
  2. start the baseline calibration polar now in the second 8-CPU slot
     (primal only, 16 GiB): it does not depend on the pilot verdict
  3. arm a new host driver: pilot verdict -> wait for the polar -> caps ->
     optimization with a 32 GiB limit

The first driver had stopped (analysis script path bug, on a pilot that had
failed anyway). Never more than two codex containers. Never uses Orchestra.
"""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shlex
import subprocess

HERE = Path(__file__).resolve().parent
SSH = ['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=10', 'jony3']
CHAIN = json.loads((HERE / 'results/cf_margin_20261208/chain/launch.json').read_text())
PLAN = json.loads((HERE / 'cf_chain_plan.json').read_text())
RECORD = HERE / 'results/cf_margin_20261208/chain/rearm.json'
MEMORY = '32g'

DRIVER = r'''#!/usr/bin/env bash
# Host driver v2: pilot verdict -> (polar already running) -> caps -> optimization.
set -uo pipefail
chain=$1; pilot_root=$2; pilot_container=$3; polar_container=$4; opt_container=$5; image=$6
uid=$7; gid=$8; group=$9; margin=${10}; memory=${11}
shift 11   # the rest: --env KEY=VALUE pairs of the optimization
exec >> "$chain/chain.log" 2>&1
status() {
    printf '{"stage":"%s","detail":"%s","time":"%s"}\n' "$1" "${2:-}" "$(date -u +%FT%TZ)" > "$chain/status.json.tmp"
    mv "$chain/status.json.tmp" "$chain/status.json"
    echo "$(date -u +%FT%TZ) $1 ${2:-}"
}
wait_container() {
    while [ "$(docker inspect -f '{{.State.Running}}' "$1" 2>/dev/null)" = true ]; do
        docker wait "$1" >/dev/null
        sleep 5
    done
}
load='source /home/dafoamuser/dafoam/loadDAFoam.sh >/dev/null 2>&1; '

status waiting_for_pilot "$pilot_container (driver v2)"
wait_container "$pilot_container"
cp "$pilot_root/status.json" "$chain/pilot_status.json" 2>/dev/null || true

status pilot_decision
rm -f "$chain/pilot_decision.json"
docker run --rm --pull never --cpus 1 --memory 2g --memory-swap 2g --user "$uid:$gid" --group-add "$group" \
    --env HOME=/home/dafoamuser --volume "$pilot_root:/pilot:ro" --volume "$chain:/chain" --entrypoint bash "$image" \
    -c "${load}python3 /chain/cf_pilot_analysis.py --plan /pilot/pilot_plan.json --results /pilot/results \
        --post /pilot/template/post --output /chain/pilot_analysis.json --decision /chain/pilot_decision.json"
if [ ! -s "$chain/pilot_decision.json" ]; then
    status stopped_analysis_failed "no decision file: this is not a no-go"
    exit 1
fi
go=$(python3 -c "import json; print(json.load(open('$chain/pilot_decision.json'))['go'])" 2>/dev/null)
if [ "$go" != True ]; then
    status stopped_no_go "see pilot_decision.json"
    exit 0
fi

status waiting_for_polar "$polar_container"
wait_container "$polar_container"
if ! python3 "$chain/cf_caps_from_polar.py" --results "$chain/polar/results" --margin "$margin" \
        --output "$chain/caps.json"; then
    status stopped_no_caps "see caps.json"
    exit 0
fi

until [ "$(docker ps --format '{{.Names}}' | grep -c '^codex-')" -le 1 ]; do sleep 60; done
status optimization
docker run --rm --name "$opt_container" --pull never --cpus 8 --memory "$memory" --memory-swap "$memory" \
    --shm-size 2g --user "$uid:$gid" --group-add "$group" --env HOME=/home/dafoamuser "$@" \
    --volume "$chain:/campaign" --workdir /campaign --entrypoint bash "$image" \
    -c 'bash /campaign/cf_opt_job.sh >> /campaign/opt/job.log 2>&1'
code=$?
status finished "optimization container exit $code"
'''


def remote(command, timeout=120, **kwargs):
    return subprocess.run(SSH + [command], check=True, capture_output=True, text=True,
                          timeout=timeout, **kwargs).stdout.strip()


def driver_only():
    """Replace the waiting driver with one that carries the amended optimization settings.

    The pilot and polar containers are not touched. Refused once the
    optimization has started.
    """
    record_path = RECORD.with_name('rearm_driver_only.json')
    if record_path.exists():
        raise SystemExit('driver-only record exists; inspect before another attempt')
    root, pilot_root, pilot = CHAIN['root'], CHAIN['pilot_root'], CHAIN['pilot_container']
    polar, opt = CHAIN['containers']['polar'], CHAIN['containers']['optimization']
    image = PLAN['image']['id']
    stage = json.loads(remote(f'cat {shlex.quote(root)}/status.json'))['stage']
    if stage not in ('waiting_for_pilot', 'pilot_decision', 'waiting_for_polar') or remote(
            f"docker ps -a --format '{{{{.Names}}}}' | grep -x {opt} || true"):
        raise SystemExit(f'chain is at stage {stage}: too late to amend the optimization settings')
    remote(f"pkill -f '[d]river_v2.sh {root}' || true")
    cap = str(PLAN['optimization_iteration_cap'])
    edit = (f"sed -i -E 's/^(endTime[[:space:]]+)[0-9.eE+-]+;/\\1{cap};/; "
            f"s/^(writeInterval[[:space:]]+)[0-9.eE+-]+;/\\1{cap};/' {shlex.quote(root)}/opt/case/system/controlDict"
            f" && grep -E '^(endTime|writeInterval)' {shlex.quote(root)}/opt/case/system/controlDict")
    control = remote(edit)
    if control.split() != ['endTime', cap + ';', 'writeInterval', cap + ';']:
        raise SystemExit('controlDict edit failed: ' + control)
    plan_file = HERE / 'cf_chain_plan.json'
    subprocess.run(['scp', '-q', str(plan_file), f'jony3:{root}/chain_plan.json'], check=True, timeout=30)
    uid, gid = remote('id -u'), remote('id -g')
    group = remote('docker run --rm --pull never --entrypoint getent ' + image + ' group dafoamuser').split(':')[2]
    env_args = []
    for key, value in PLAN['optimization']['environment'].items():
        env_args += ['--env', f'{key}={value}']
    args = [root + '/driver_v2.sh', root, pilot_root, pilot, polar, opt, image, uid, gid, group,
            str(PLAN['cap_margin_deg']), MEMORY] + env_args
    remote('nohup setsid ' + ' '.join(map(shlex.quote, args)) + ' >/dev/null 2>&1 < /dev/null & echo started')
    record = {'time_utc': datetime.now(timezone.utc).isoformat(), 'amendments': PLAN.get('amendments'),
              'optimization_environment': PLAN['optimization']['environment'], 'controlDict': control,
              'plan_sha256': hashlib.sha256(plan_file.read_bytes()).hexdigest(),
              'driver': remote(f"ps -eo pid,args | grep '[d]river_v2.sh {root}' | cut -c1-60")}
    record_path.write_text(json.dumps(record, indent=2) + '\n')
    subprocess.run(['scp', '-q', str(record_path), f'jony3:{root}/rearm_driver_only.json'], check=True, timeout=30)
    print(json.dumps({k: record[k] for k in ('time_utc', 'controlDict', 'driver')}, indent=2))


def main():
    import sys
    if '--driver-only' in sys.argv:
        return driver_only()
    if RECORD.exists():
        raise SystemExit('rearm record exists; inspect before another attempt')
    root, pilot_root, pilot = CHAIN['root'], CHAIN['pilot_root'], CHAIN['pilot_container']
    polar, opt = CHAIN['containers']['polar'], CHAIN['containers']['optimization']
    image = PLAN['image']['id']
    running = remote("docker ps --format '{{.Names}}'").split()
    if any(n.startswith('codex-') for n in running):
        raise SystemExit(f'codex containers already running: {running}')
    # The bracket keeps the remote shell's own command line from matching.
    if remote(f"ps -eo args | grep '[d]river.*sh {root}' || true"):
        raise SystemExit('a chain driver is still running')
    # Corrected analysis script for the driver; the pilot keeps its frozen copy.
    source = HERE / 'cf_pilot_analysis.py'
    subprocess.run(['scp', '-q', str(source), f'jony3:{root}/cf_pilot_analysis.py'], check=True, timeout=30)
    if remote(f'sha256sum {shlex.quote(root)}/cf_pilot_analysis.py').split()[0] != hashlib.sha256(source.read_bytes()).hexdigest():
        raise SystemExit('checksum mismatch')
    subprocess.run(SSH + ['cat > ' + shlex.quote(root + '/driver_v2.sh') + ' && chmod +x ' + shlex.quote(root + '/driver_v2.sh')],
                   input=DRIVER, text=True, check=True, timeout=30)
    uid, gid = remote('id -u'), remote('id -g')
    group = remote('docker run --rm --pull never --entrypoint getent ' + image + ' group dafoamuser').split(':')[2]
    record = {'time_utc': datetime.now(timezone.utc).isoformat(), 'reason': 'pilot adjoint task OOM at 16 GiB',
              'memory': MEMORY, 'pilot': pilot, 'polar': polar, 'optimization': opt, 'state': 'intent'}
    RECORD.write_text(json.dumps(record, indent=2) + '\n')
    # 1. pilot: more memory, restart (same plan, same deadline counted from the first start)
    remote(f'docker update --memory {MEMORY} --memory-swap {MEMORY} {pilot}')
    record['pilot_limits'] = remote(f"docker inspect {pilot} --format '{{{{.HostConfig.Memory}}}} {{{{.HostConfig.MemorySwap}}}}'")
    remote(f'docker start {pilot}')
    # 2. calibration polar in the second slot, primal only
    load = 'source /home/dafoamuser/dafoam/loadDAFoam.sh >/dev/null 2>&1; command -v mpirun >/dev/null || exit 9; '
    polar_cmd = ['docker', 'run', '-d', '--pull', 'never', '--name', polar, '--restart', 'no', '--cpus', '8',
                 '--memory', '16g', '--memory-swap', '16g', '--shm-size', '2g', '--user', uid + ':' + gid,
                 '--group-add', group, '--env', 'HOME=/home/dafoamuser', '--volume', root + '/polar:/campaign',
                 '--workdir', '/campaign', '--entrypoint', 'bash', image, '-c',
                 load + 'timeout --signal=TERM --kill-after=120 37200 python3 /campaign/cf_pilot_job.py '
                        '>> /campaign/pilot.log 2>&1']
    record['polar_container_id'] = remote(shlex.join(polar_cmd))
    # 3. driver v2
    env_args = []
    for key, value in PLAN['optimization']['environment'].items():
        env_args += ['--env', f'{key}={value}']
    args = [root + '/driver_v2.sh', root, pilot_root, pilot, polar, opt, image, uid, gid, group,
            str(PLAN['cap_margin_deg']), MEMORY] + env_args
    remote('nohup setsid ' + ' '.join(map(shlex.quote, args)) + ' >/dev/null 2>&1 < /dev/null & echo started')
    record['state'] = 'armed'
    record['containers_running'] = remote("docker ps --format '{{.Names}}'").split()
    RECORD.write_text(json.dumps(record, indent=2) + '\n')
    subprocess.run(['scp', '-q', str(RECORD), f'jony3:{root}/rearm.json'], check=True, timeout=30)
    print(json.dumps(record, indent=2))


if __name__ == '__main__':
    main()
