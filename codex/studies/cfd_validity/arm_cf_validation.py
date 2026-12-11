#!/usr/bin/env python3
"""Arm the validation step behind the running optimization (jony3).

When the optimization container exits, a detached host driver selects the
best feasible design from the optimizer history (cf_opt_best.py, inside the
image, one CPU) and runs the polar of that shape on the working mesh: nine
incidences around its design incidence, each from the baseline seed, with
the settings of the baseline calibration polar. One MPI-8 container, never
more than one other codex container. The Mantle +2 check is not part of
this step (it needs new meshes of both shapes).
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
RECORD = RESULTS / 'chain/validation_arm.json'

DRIVER = r'''#!/usr/bin/env bash
# Host driver v4: optimization end -> best feasible design -> polar of that shape.
set -uo pipefail
chain=$1; opt_container=$2; polar_name=$3; image=$4; uid=$5; gid=$6; group=$7
exec >> "$chain/validation.log" 2>&1
note() {
    printf '{"stage":"%s","detail":"%s","time":"%s"}\n' "$1" "${2:-}" "$(date -u +%FT%TZ)" > "$chain/validation_status.json.tmp"
    mv "$chain/validation_status.json.tmp" "$chain/validation_status.json"
    echo "$(date -u +%FT%TZ) $1 ${2:-}"
}
load='source /home/dafoamuser/dafoam/loadDAFoam.sh >/dev/null 2>&1; '
note waiting_for_optimization "$opt_container"
while [ "$(docker inspect -f '{{.State.Running}}' "$opt_container" 2>/dev/null)" = true ]; do
    docker wait "$opt_container" >/dev/null
    sleep 5
done
sleep 20
note best_design
rm -f "$chain/best.json" "$chain/optpolar_plan.json"
docker run --rm --pull never --cpus 1 --memory 2g --memory-swap 2g --user "$uid:$gid" --group-add "$group" \
    --env HOME=/home/dafoamuser --volume "$chain:/chain" --entrypoint bash "$image" \
    -c "${load}python3 /chain/cf_opt_best.py --history /chain/opt/case/OptView.hst \
        --settings /chain/opt/case/logs/optimizer_settings.json --polar-template-plan /chain/polar/pilot_plan.json \
        --output /chain/best.json --polar-plan /chain/optpolar_plan.json"
if [ ! -s "$chain/optpolar_plan.json" ]; then
    note stopped_no_best_design "see best.json and validation.log"
    exit 1
fi
if [ -e "$chain/optpolar" ]; then
    note stopped_optpolar_exists
    exit 1
fi
mkdir "$chain/optpolar"
cp -a "$chain/polar/template" "$chain/optpolar/template"
cp "$chain/polar/cf_pilot_job.py" "$chain/polar/cf_pilot_analysis.py" "$chain/optpolar/"
cp "$chain/optpolar_plan.json" "$chain/optpolar/pilot_plan.json"
until [ "$(docker ps --format '{{.Names}}' | grep -c '^codex-')" -le 1 ]; do sleep 60; done
note optimum_polar "$polar_name"
docker run --rm --name "$polar_name" --pull never --cpus 8 --memory 16g --memory-swap 16g --shm-size 2g \
    --user "$uid:$gid" --group-add "$group" --env HOME=/home/dafoamuser --volume "$chain/optpolar:/campaign" \
    --workdir /campaign --entrypoint bash "$image" \
    -c "${load}command -v mpirun >/dev/null || exit 9; timeout --signal=TERM --kill-after=120 66000 python3 /campaign/cf_pilot_job.py >> /campaign/pilot.log 2>&1"
note finished "optimum polar container exit $?"
'''


def remote(command, timeout=120, **kwargs):
    return subprocess.run(SSH + [command], check=True, capture_output=True, text=True,
                          timeout=timeout, **kwargs).stdout.strip()


def main():
    if RECORD.exists():
        raise SystemExit('validation arm record exists; inspect before another attempt')
    root, opt = CHAIN['root'], CHAIN['containers']['optimization']
    image = PLAN['image']['id']
    if remote(f"ps -eo args | grep '[d]river_v4.sh {root}' || true"):
        raise SystemExit('a validation driver is already running')
    if remote(f"docker inspect -f '{{{{.State.Running}}}}' {opt}") != 'true':
        raise SystemExit('the optimization container is not running; start the validation by hand')
    uploads = [((HERE / 'cf_opt_best.py').read_text(), root + '/cf_opt_best.py'), (DRIVER, root + '/driver_v4.sh')]
    hashes = {}
    for text, target in uploads:
        subprocess.run(SSH + ['cat > ' + shlex.quote(target)], input=text, text=True, check=True, timeout=30)
        digest = hashlib.sha256(text.encode()).hexdigest()
        if remote('sha256sum ' + shlex.quote(target)).split()[0] != digest:
            raise SystemExit('checksum mismatch: ' + target)
        hashes[target] = digest
    remote(f'chmod +x {shlex.quote(root)}/driver_v4.sh')
    uid, gid = remote('id -u'), remote('id -g')
    group = remote('docker run --rm --pull never --entrypoint getent ' + image + ' group dafoamuser').split(':')[2]
    polar_name = opt.replace('cf-opt', 'cf-optpolar')
    args = [root + '/driver_v4.sh', root, opt, polar_name, image, uid, gid, group]
    remote('nohup setsid ' + ' '.join(map(shlex.quote, args)) + ' >/dev/null 2>&1 < /dev/null & echo started')
    record = {'time_utc': datetime.now(timezone.utc).isoformat(), 'root': root, 'optimization': opt,
              'optimum_polar_container': polar_name, 'sha256': hashes,
              'driver': remote(f"ps -eo pid,args | grep '[d]river_v4.sh {root}' | cut -c1-70"),
              'status': remote(f'cat {shlex.quote(root)}/validation_status.json')}
    RECORD.write_text(json.dumps(record, indent=2) + '\n')
    print(json.dumps(record, indent=2))


if __name__ == '__main__':
    main()
