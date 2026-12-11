#!/usr/bin/env python3
"""Read-only, hashed collection of saved states for the Cf-margin/H study.

Copies wall and volume fields plus mesh and metadata of already finished
cases from jony3. No solver, no remote write. A file is accepted only when
the remote and local SHA-256 agree. The stopped/active NLR +2 14.1 deg case
is excluded on purpose.
"""
import argparse
import hashlib
import json
from pathlib import Path
import shlex
import subprocess

HERE = Path(__file__).resolve().parent
HOST = 'jony3'
SSH = ['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=10', HOST]
RUNS = '/home/jony/dafoamRuns/'
FIELDS = ('U', 'p', 'nut', 'wallShearStress', 'yPlus')
MESH = ('points', 'faces', 'owner', 'neighbour', 'boundary')
SOURCES = {
    'codex_capture_a10': {
        'root': RUNS + 'codex_stall_capture_20261208T093615Z', 'cases': ['native'],
        'extra': ['primal_qualification.json', 'solution_time.txt', 'launch.json']},
    'codex_capture_a10p5': {
        'root': RUNS + 'codex_stall_capture_20261208T133421Z', 'cases': ['native'],
        'extra': ['primal_qualification.json', 'comparison.json', 'solution_time.txt', 'launch.json']},
    'nlr7301': {
        'root': RUNS + 'codex_nlr7301_20261207T205116Z/cases_nlr', 'cases': None,
        'exclude': ['nlr_nlr_m_d100_p2_g0.20_a14.1_luv'], 'extra': []},
}


def remote(command, timeout=120):
    return subprocess.run(SSH + [command], check=True, capture_output=True, text=True,
                          timeout=timeout).stdout


def wanted(root, cases, exclude):
    """List remote files: last positive time's fields, mesh, small metadata."""
    script = r'''
import json, os, sys
root, cases, exclude, fields, mesh = json.loads(sys.argv[1])
out = []
names = cases or sorted(d for d in os.listdir(root) if os.path.isdir(os.path.join(root, d)))
for case in names:
    if case in exclude:
        continue
    base = os.path.join(root, case)
    times = []
    for d in os.listdir(base):
        try:
            v = float(d)
        except ValueError:
            continue
        if v > 0 and os.path.isdir(os.path.join(base, d)):
            times.append((v, d))
    if not times:
        continue
    instant = max(times)[1]
    rels = [instant + '/' + f for f in fields] + [instant + '/polyMesh/points']
    rels += ['constant/polyMesh/' + f for f in mesh]
    rels += ['meta.json', 'result.json', 'logs/primary_state.json', 'cp.json']
    for rel in rels:
        for suffix in ('', '.gz'):
            if os.path.isfile(os.path.join(base, rel + suffix)):
                out.append(case + '/' + rel + suffix)
print(json.dumps(out))
'''
    payload = json.dumps([root, cases, exclude, FIELDS, MESH])
    return json.loads(remote('python3 -c ' + shlex.quote(script) + ' ' + shlex.quote(payload)))


def sha(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as stream:
        for block in iter(lambda: stream.read(1 << 20), b''):
            digest.update(block)
    return digest.hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path,
                        default=HERE / 'results/cf_margin_20261208/inputs')
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    manifest = []
    for name, spec in SOURCES.items():
        files = wanted(spec['root'], spec['cases'], spec.get('exclude', [])) + spec['extra']
        dest = args.output / name
        dest.mkdir(exist_ok=True)
        listing = '\n'.join(files) + '\n'
        subprocess.run(['rsync', '-a', '--files-from=-', '-e', 'ssh -o BatchMode=yes',
                        f'{HOST}:{spec["root"]}/', str(dest) + '/'],
                       input=listing, text=True, check=True, timeout=1800)
        sums = remote('cd ' + shlex.quote(spec['root']) + ' && sha256sum -- '
                      + ' '.join(map(shlex.quote, files)), timeout=600)
        expected = {line.split(None, 1)[1].strip(): line.split()[0] for line in sums.splitlines()}
        for rel in files:
            local = dest / rel
            digest = sha(local)
            if digest != expected[rel]:
                raise SystemExit(f'checksum mismatch: {name}/{rel}')
            manifest.append({'source': f'{HOST}:{spec["root"]}/{rel}', 'local': f'{name}/{rel}',
                             'bytes': local.stat().st_size, 'sha256': digest})
        print(f'{name}: {len(files)} files verified', flush=True)
    record = {'files': len(manifest), 'bytes': sum(r['bytes'] for r in manifest),
              'excluded': {k: v.get('exclude', []) for k, v in SOURCES.items()},
              'no_cfd': True, 'entries': manifest}
    temp = args.output / 'source_manifest.json.tmp'
    temp.write_text(json.dumps(record, indent=2) + '\n')
    temp.replace(args.output / 'source_manifest.json')
    print(json.dumps({k: record[k] for k in ('files', 'bytes')}))


if __name__ == '__main__':
    main()
