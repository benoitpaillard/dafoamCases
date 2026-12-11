#!/usr/bin/env python3
"""Launch the isolated primal+ADR rebuild for the cfMargin option on jony3.

One detached, resource-limited compile container (8 CPUs, 16 GiB, no swap,
12 h deadline, DAFOAM_BUILD_JOBS=4) started from the pinned parent image, and
one detached host-side finalizer that commits the stopped container to a NEW
tag only after a verified success. The reference tag is never overwritten.
Never uses Orchestra. Refuses a second launch while a record exists.
"""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shlex
import subprocess

HERE = Path(__file__).resolve().parent
SOURCE = HERE.parents[1] / 'docker/separation_constraint'
SSH = ['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=10', 'jony3']
PARENT_ID = 'sha256:9ad739b9ae4c3b75528726ae22302f628b7f76121e83092dbd10cdca0f0c92eb'
NEW_TAG = 'dafoam/opt-packages:v5.1.0-geograd-stallguard-gmsh-cfmargin-20261208'
FILES = ('DAFunctionWallShearStressSoftplus.C', 'DAFunctionWallShearStressSoftplus.H',
         'install_wall_shear_constraint.sh', 'build_in_limited_container.sh')
RECORD = HERE / 'results/cf_margin_20261208/build_launch.json'

FINALIZER = r'''#!/usr/bin/env bash
# Host side: wait for the compile container, commit it to a new tag on success.
set -uo pipefail
root=$1; name=$2; parent=$3; tag=$4
exec >> "$root/finalize.log" 2>&1
code=$(docker wait "$name")
echo "$(date -u +%FT%TZ) container exit code: $code"
state=$(cat "$root/status.json" 2>/dev/null || echo '{}')
if [[ "$code" != 0 || "$state" != *'"completed"'* ]]; then
    printf '{"state":"build_failed","exit_code":%s,"status":%s}\n' "$code" "$state" > "$root/image.json"
    exit 1
fi
if docker image inspect "$tag" >/dev/null 2>&1; then
    printf '{"state":"tag_exists_not_overwritten","tag":"%s"}\n' "$tag" > "$root/image.json"
    exit 4
fi
source_hash=$(sha256sum "$root/source.sha256" | cut -d' ' -f1)
docker commit \
    --change 'USER root' --change 'CMD ["bash"]' \
    --change "LABEL org.opencontainers.image.title=\"DAFoam v5.1 stallguard with Gmsh and cfMargin wall-shear option\"" \
    --change "LABEL org.opencontainers.image.description=\"Adds measureMode=cfMargin, directionMode=geometricTangent and chordwiseMask=smoothWindow to wallShearStressSoftplus; legacy options unchanged\"" \
    --change "LABEL codex.parent.image=$parent" \
    --change "LABEL codex.source.manifest.sha256=$source_hash" \
    "$name" "$tag"
id=$(docker image inspect "$tag" --format '{{.Id}}')
printf '{"state":"committed","tag":"%s","image_id":"%s","parent":"%s","source_manifest_sha256":"%s","time":"%s"}\n' \
    "$tag" "$id" "$parent" "$source_hash" "$(date -u +%FT%TZ)" > "$root/image.json"
echo "committed $tag $id"
'''


def remote(command, timeout=60, **kwargs):
    return subprocess.run(SSH + [command], check=True, capture_output=True, text=True,
                          timeout=timeout, **kwargs).stdout.strip()


def main():
    if RECORD.exists():
        raise SystemExit('build launch record exists; inspect the previous build before another attempt')
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    root = '/home/jony/dafoamRuns/codex_cf_margin_build_' + stamp
    name = 'codex-cf-margin-build-' + stamp.lower()
    # Preflight: image identity, free tag, resources, at most one other codex slot.
    if remote('docker image inspect ' + PARENT_ID + ' --format {{.Id}}') != PARENT_ID:
        raise SystemExit('parent image missing')
    if remote('docker image inspect ' + shlex.quote(NEW_TAG) + ' >/dev/null 2>&1 && echo yes || echo no') == 'yes':
        raise SystemExit('target tag already exists; it is never overwritten')
    running = remote("docker ps --format '{{.Names}}'").split()
    codex = [n for n in running if n.startswith('codex-')]
    if len(codex) > 1:
        raise SystemExit(f'campaign limit of two 8-CPU slots: already running {codex}')
    preflight = json.loads(remote(r'''python3 - <<'EOF'
import json, os, shutil
mem = {l.split(':')[0]: int(l.split()[1]) for l in open('/proc/meminfo') if l.startswith('MemAvailable:')}
parent = '/home/jony/dafoamRuns'
print(json.dumps({'disk_free_gib': shutil.disk_usage(parent).free / 2**30,
                  'inodes_free': os.statvfs(parent).f_favail,
                  'mem_available_gib': mem['MemAvailable'] / 2**20,
                  'loadavg': os.getloadavg()}))
EOF'''))
    if preflight['disk_free_gib'] < 32 or preflight['inodes_free'] < 200000 or preflight['mem_available_gib'] < 24:
        raise SystemExit(f'insufficient resources: {preflight}')
    hashes = {f: hashlib.sha256((SOURCE / f).read_bytes()).hexdigest() for f in FILES}
    remote('mkdir ' + shlex.quote(root) + ' ' + shlex.quote(root + '/src'))
    for f in FILES:
        subprocess.run(['scp', '-q', str(SOURCE / f), f'jony3:{root}/src/{f}'], check=True, timeout=30)
    manifest = ''.join(f'{h}  {f}\n' for f, h in hashes.items())
    subprocess.run(SSH + ['cat > ' + shlex.quote(root + '/source.sha256')], input=manifest, text=True,
                   check=True, timeout=30)
    remote('cd ' + shlex.quote(root + '/src') + ' && sha256sum -c ../source.sha256')
    subprocess.run(SSH + ['cat > ' + shlex.quote(root + '/finalize.sh') + ' && chmod +x '
                          + shlex.quote(root + '/finalize.sh')], input=FINALIZER, text=True, check=True, timeout=30)
    command = ['docker', 'run', '-d', '--pull', 'never', '--name', name, '--restart', 'no',
               '--cpus', '8', '--memory', '16g', '--memory-swap', '16g', '--user', 'root',
               '--env', 'DAFOAM_BUILD_JOBS=4', '--volume', root + ':/build', '--workdir', '/build',
               '--entrypoint', 'bash', PARENT_ID, '-c',
               'timeout --signal=TERM --kill-after=60 43200 bash /build/src/build_in_limited_container.sh '
               '> /build/build.log 2>&1']
    record = {'root': root, 'container': name, 'parent_image_id': PARENT_ID, 'target_tag': NEW_TAG,
              'source_sha256': hashes, 'preflight': preflight, 'other_codex_containers': codex,
              'limits': {'cpus': 8, 'memory': '16g', 'memory_swap': '16g', 'build_jobs': 4,
                         'deadline_s': 43200},
              'command': command, 'state': 'launch_intent',
              'note': 'ADF libraries are not rebuilt (as in the parent image, which never carried this function in ADF).'}
    RECORD.parent.mkdir(parents=True, exist_ok=True)
    RECORD.write_text(json.dumps(record, indent=2) + '\n')
    record['container_id'] = remote(shlex.join(command))
    limits = remote('docker inspect ' + name + " --format '{{.HostConfig.NanoCpus}} {{.HostConfig.Memory}} "
                    "{{.HostConfig.MemorySwap}} {{.State.Status}}'").split()
    record['applied_limits'] = {'nano_cpus': int(limits[0]), 'memory_bytes': int(limits[1]),
                                'memory_swap_bytes': int(limits[2])}
    record['state'] = limits[3]
    if record['applied_limits'] != {'nano_cpus': 8 * 10**9, 'memory_bytes': 16 * 2**30,
                                    'memory_swap_bytes': 16 * 2**30}:
        remote('docker stop ' + name, timeout=120)
        record['state'] = 'stopped_limits_not_applied'
        RECORD.write_text(json.dumps(record, indent=2) + '\n')
        raise SystemExit('resource limits were not applied; build stopped')
    finalize = ' '.join(map(shlex.quote, [root + '/finalize.sh', root, name, PARENT_ID, NEW_TAG]))
    remote('nohup setsid ' + finalize + ' >/dev/null 2>&1 < /dev/null & echo started')
    record['finalizer'] = 'detached on host: commits to target_tag only after verified success'
    record['started_utc'] = datetime.now(timezone.utc).isoformat()
    RECORD.write_text(json.dumps(record, indent=2) + '\n')
    subprocess.run(['scp', '-q', str(RECORD), f'jony3:{root}/launch.json'], check=True, timeout=30)
    print(json.dumps(record, indent=2))


if __name__ == '__main__':
    main()
