#!/usr/bin/env python3
"""Incremental evidence and scalar comparison for the single-state capture."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sys

from audit_stall_fields import atomic_json, audit_case, numeric
from summarize_stall_fields import compare_scalar

ROOT = Path('/campaign')
CASE = ROOT / 'case'


def manifest(directory):
    return [{'path': str(p.relative_to(directory)), 'bytes': p.stat().st_size,
             'sha256': hashlib.sha256(p.read_bytes()).hexdigest()}
            for p in sorted(directory.rglob('*')) if p.is_file()]


def qualify(case, expected_aoa=10.):
    primary = json.loads((case / 'logs/primary_state.json').read_text())
    stops = re.findall(r'Minimal residual ([\deE.+-]+) satisfied the prescribed tolerance ([\deE.+-]+)',
                       (case / 'logs/run_primary.log').read_text())
    if not stops or any(float(a) > 1e-10 or float(b) != 1e-10 for a,b in stops):
        raise ValueError('missing/mismatched residual-stop evidence')
    if primary['field_scenario'] != 'high_lift' or primary['stall_probe_enabled']:
        raise ValueError('ambiguous scenario')
    if primary['aoa_deg'] != expected_aoa or primary['primal_stopping']['name'] != 'residual':
        raise ValueError('incorrect incidence/policy')
    return {'native_residual_stops': stops, 'adjoint': 'not_run',
            'continuity': 'recorded in raw run log; not yet independently reviewed',
            'qualification': 'residual_stop_only; not complete CFD/adjoint qualification'}


def main(stage):
    if stage == 'inputs':
        atomic_json(ROOT / 'prepared_inputs.json', manifest(CASE))
    elif stage == 'qualify':
        atomic_json(ROOT / 'primal_qualification.json', qualify(CASE, float(os.environ['BASELINE_AOA'])))
    elif stage == 'copy':
        times = [p for p in CASE.iterdir() if p.is_dir() and numeric(p.name) is not None and numeric(p.name) > 0]
        if len(times) != 1:
            raise ValueError(f'expected one reconstructed final state, got {times}')
        instant = times[0].name
        (ROOT / 'solution_time.txt').write_text(instant+'\n')
        dest = ROOT / 'native'
        if dest.exists():
            raise ValueError('partial native copy exists: inspect before retry')
        for rel in ('constant', 'system', '0', instant, 'logs/primary_state.json'):
            src, dst = CASE / rel, dest / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            if src.is_dir():
                shutil.copytree(src, dst)
            else:
                shutil.copy2(src, dst)
        atomic_json(ROOT / 'native_copy_manifest.json', manifest(dest))
    elif stage == 'compare':
        # Ensure native postprocessing has not rewritten the saved solution or
        # mutated the retained DAFoam fields. Only two dictionary edits allowed.
        before = json.loads((ROOT / 'native_copy_manifest.json').read_text())
        allowed = {'constant/turbulenceProperties', 'system/fvSchemes'}
        for row in before:
            for directory in (CASE, ROOT/'native'):
                if directory.name == 'native' and row['path'] in allowed:
                    continue
                if hashlib.sha256((directory / row['path']).read_bytes()).hexdigest() != row['sha256']:
                    raise ValueError(f'input changed: {directory}/{row["path"]}')
        result = audit_case(ROOT/'native', ROOT/'audit/native')
        comparison = compare_scalar(result)
        atomic_json(ROOT / 'comparison.json', comparison)
        print(json.dumps(comparison, indent=2))
        if not comparison['pass']:
            raise ValueError('scalar equivalence failed; no calibration promotion')
    else:
        raise ValueError(stage)


if __name__ == '__main__':
    main(sys.argv[1])
