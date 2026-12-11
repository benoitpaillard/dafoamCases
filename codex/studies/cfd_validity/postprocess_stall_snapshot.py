#!/usr/bin/env python3
"""One read-only-source equivalence check on an archived DAFoam state, on jony3.

No primal/adjoint solve: native rhoSimpleFoam -postProcess on a private copy.
The source was already converted to native SA for yPlus; this is a diagnostic
comparison, not proof that native and DAFoam stresses are identical.
"""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess

ROOT = Path('/home/jony/dafoamRuns/codex_stall_audit_20261208')
SOURCE = Path('/home/jony/dafoamRuns/codex_cfd_validity_20261202T150820Z/cases/yp_mantle_a13')
DEST = ROOT / 'equivalence_native/yp_mantle_a13'
IMAGE = 'dafoam/opt-packages:v5.1.0-geograd-stallguard-gmsh'
IMAGE_ID = 'sha256:9ad739b9ae4c3b75528726ae22302f628b7f76121e83092dbd10cdca0f0c92eb'


def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def main():
    actual = subprocess.check_output(['docker', 'image', 'inspect', IMAGE, '--format', '{{.Id}}'], text=True).strip()
    if actual != IMAGE_ID:
        raise SystemExit('unexpected image')
    if DEST.exists():
        raise SystemExit('destination exists; inspect saved result, do not overwrite')
    DEST.mkdir(parents=True)
    manifest = []
    for rel in ('constant', 'system', '0', '6762', 'logs/primary_state.json'):
        src, dst = SOURCE / rel, DEST / rel
        for p in ([src] if src.is_file() else sorted(src.rglob('*'))):
            if p.is_file():
                manifest.append({'source': str(p), 'relative': str(p.relative_to(SOURCE)),
                                 'bytes': p.stat().st_size, 'sha256': digest(p)})
        dst.parent.mkdir(parents=True, exist_ok=True)
        if src.is_dir():
            shutil.copytree(src, dst)
        else:
            shutil.copy2(src, dst)
    for row in manifest:
        assert digest(Path(row['source'])) == row['sha256'] == digest(DEST / row['relative'])
    (DEST / 'source_manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
    command = ['docker', 'run', '--rm', '--name', 'codex-stall-snapshot-postprocess',
               '--cpus', '1', '--memory', '2g', '--memory-swap', '2g',
               '-v', f'{DEST}:/case', '-w', '/case', IMAGE, 'bash', '-lc',
               'source /home/dafoamuser/dafoam/loadDAFoam.sh >/dev/null 2>&1 && '
               'rhoSimpleFoam -postProcess -func wallShearStress -time 6762']
    with (DEST / 'logs/wallShearStress.log').open('w') as stream:
        result = subprocess.run(command, stdout=stream, stderr=subprocess.STDOUT, timeout=180)
    changed = [r['relative'] for r in manifest if digest(DEST / r['relative']) != r['sha256']]
    source_changed = [r['relative'] for r in manifest if digest(Path(r['source'])) != r['sha256']]
    record = {'command': command, 'image_id': actual, 'exit_code': result.returncode,
              'changed_copy_inputs': changed, 'changed_source_inputs': source_changed,
              'no_cfd': True, 'equivalence': 'pending_scalar_comparison'}
    (DEST / 'postprocess_result.json').write_text(json.dumps(record, indent=2) + '\n')
    print(json.dumps(record, indent=2))
    if result.returncode or changed or source_changed:
        raise SystemExit('postprocess failed or input modified; inspect before comparison')


if __name__ == '__main__':
    main()
