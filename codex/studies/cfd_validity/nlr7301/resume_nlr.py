#!/usr/bin/env python3
"""Resume an already decomposed NLR case inside the pinned solver image.

Run after sourcing loadDAFoam.sh. Never initializes or deletes a case. Uses
the archived cfdv.py, original 2000-step checks and absolute iteration cap.
Restart the same container to continue from its latest complete checkpoint.
"""
import datetime
import json
from pathlib import Path
import subprocess
import traceback

ROOT = Path('/resume')
CASE = ROOT / 'case'


def write(path, data):
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(data, indent=2) + '\n')
    temporary.replace(path)


def status(stage, **values):
    write(ROOT / 'status.json', dict(stage=stage,
          time_utc=datetime.datetime.now(datetime.timezone.utc).isoformat(), **values))


def latest():
    times = []
    for rank in range(8):
        processor = CASE / f'processor{rank}'
        t = max(int(p.name) for p in processor.iterdir()
                if p.is_dir() and p.name.isdigit())
        for field in ('U', 'p', 'nuTilda', 'nut', 'phi'):
            if not (processor / str(t) / field).is_file():
                raise RuntimeError(f'Incomplete checkpoint: {processor}/{t}/{field}')
        times.append(t)
    if len(set(times)) != 1 or times[0] < 1790:
        raise RuntimeError(f'Inconsistent checkpoint times: {times}')
    return times[0]


def run(args, logfile):
    with (CASE / 'logs' / logfile).open('a') as log:
        return subprocess.run(args, cwd=CASE, stdout=log, stderr=subprocess.STDOUT).returncode


def set_control(key, value):
    subprocess.run(['foamDictionary', 'system/controlDict', '-entry', key,
                    '-set', str(value)], cwd=CASE, check=True, stdout=subprocess.DEVNULL)


def assess():
    rc = run(['python3', str(ROOT / 'cfdv.py'), 'clwindow', '--case', '.',
              '--window', '500', '--output', 'clwindow.json'], 'resume_clwindow.log')
    if rc not in (0, 1) or not (CASE / 'clwindow.json').exists():
        raise RuntimeError('CL window assessment failed')
    return json.loads((CASE / 'clwindow.json').read_text())


def main():
    if (ROOT / 'status.json').exists():
        if json.loads((ROOT / 'status.json').read_text()).get('stage') == 'completed':
            return
    cap = int(json.loads((CASE / 'meta.json').read_text())['end_cap'])
    if cap != 30000:
        raise RuntimeError('Unexpected original iteration cap')
    set_control('startFrom', 'latestTime')
    set_control('stopAt', 'endTime')
    current = latest()
    window = assess()
    while current < cap:
        if current % 2000 == 0 and window.get('label') == 'converged':
            break
        target = min((current // 2000 + 1) * 2000, cap)
        set_control('endTime', target)
        status('primal', checkpoint=current, target=target, cap=cap, mpi_ranks=8)
        rc = run(['mpirun', '--bind-to', 'none', '-np', '8', 'simpleFoam', '-parallel'],
                 'resume_solver.log')
        if rc:
            raise RuntimeError(f'simpleFoam exited {rc}; fields retained')
        current = latest()
        window = assess()
        write(ROOT / f'clwindow_{current}.json', window)
        if current != target:
            status('stopped_before_target', checkpoint=current, target=target, clwindow=window)
            return
    status('postprocessing', checkpoint=current, clwindow=window)
    reconstruction = run(['reconstructPar', '-latestTime'], 'resume_reconstructPar.log')
    result = json.loads((CASE / 'meta.json').read_text())
    result.update(window)
    result.update(resume_from=1790, source_case=json.loads((ROOT / 'provenance.json').read_text())['source_case'],
                  classification_scope='CL-only; not full validation or adjoint qualification',
                  residual_status='logged; not an acceptance criterion in this campaign',
                  continuity_status='logged; requires review', adjoint_status='not_run',
                  reconstruct_exit_code=reconstruction, decomposed_fields_preserved=True)
    write(CASE / 'result.json', result)
    status('completed' if reconstruction == 0 else 'postprocessing_failed',
           checkpoint=current, clwindow=window, reconstruct_exit_code=reconstruction)


if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        status('failed', error=str(error))
        traceback.print_exc()
        raise
