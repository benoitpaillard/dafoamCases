#!/usr/bin/env python3
"""Read-only bounded collection of existing pilot evidence from jony3.

Writes only the local destination. The JSON manifest carries remote SHA-256,
source paths and missing inputs. No solver, service or remote mutation.
"""
import argparse
import base64
import hashlib
import json
from pathlib import Path
import subprocess

REMOTE = r'''
import base64, hashlib, json
from datetime import datetime, timezone
from pathlib import Path
root = Path('/home/jony/dafoamRuns/codex_pilot_20261205T102947Z')
files, cases = [], []
for case in sorted((root / 'cases').iterdir()):
    if not (case / 'derivative.json').is_file(): continue
    entry = {'case': case.name, 'path': str(case), 'identity': {}, 'missing': []}
    for rel in ('derivative.json', 'meta.json', 'logs/pilot_inputs.sha256',
                'logs/primal_stops.jsonl', 'logs/flow_model.json', 'logs/pilot_hook.txt',
                'logs/run.log', 'logs/primal_stopping_policy.json',
                'logs/primal_state_provenance.json', 'runScript.py'):
        path = case / rel
        if not path.is_file(): entry['missing'].append(rel); continue
        if path.stat().st_size > 8 * 1024**2: raise RuntimeError('oversize input: ' + str(path))
        before = path.stat()
        data = path.read_bytes()
        after = path.stat()
        if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
            raise RuntimeError('input changed: ' + str(path))
        files.append({'path': case.name + '/' + rel, 'source': str(path),
                      'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest(),
                      'data': base64.b64encode(data).decode()})
    for rel in ('FFD/twoElementFFD.xyz', 'cad/main.dat', 'cad/flap.dat',
                'system/fvSchemes', 'system/fvSolution', 'constant/turbulenceProperties',
                'constant/transportProperties', 'runScript.py', 'post/dafoam_context.py'):
        path = case / rel
        entry['identity'][rel] = hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None
    entry['numeric_time_directories'] = sorted(p.name for p in case.iterdir()
         if p.is_dir() and p.name.replace('.', '', 1).isdigit())
    cases.append(entry)
print(json.dumps({'schema_version': 1, 'collected_at_utc': datetime.now(timezone.utc).isoformat(),
                  'host': 'jony3', 'source_root': str(root), 'cases': cases, 'files': files}))
'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    result = subprocess.run(['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=10',
                             'jony3', 'python3 -'], input=REMOTE, text=True,
                            capture_output=True, check=True, timeout=120)
    manifest = json.loads(result.stdout)
    for entry in manifest['files']:
        data = base64.b64decode(entry.pop('data'), validate=True)
        if hashlib.sha256(data).hexdigest() != entry['sha256']:
            raise ValueError('checksum mismatch: ' + entry['path'])
        rel = Path(entry['path'])
        if rel.is_absolute() or '..' in rel.parts:
            raise ValueError('unsafe remote path')
        dest = args.output / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.exists() and dest.read_bytes() != data:
            raise ValueError('refusing to overwrite changed evidence: ' + str(dest))
        dest.write_bytes(data)
    (args.output / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
    print(json.dumps({'cases': len(manifest['cases']), 'files': len(manifest['files']),
                      'manifest': str(args.output / 'manifest.json')}))


if __name__ == '__main__':
    main()
