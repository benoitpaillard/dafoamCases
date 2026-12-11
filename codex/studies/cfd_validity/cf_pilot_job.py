#!/usr/bin/env python3
"""C03 runner, inside the solver image: one process per job, always from the seed.

Reads the frozen /campaign/pilot_plan.json. Every job gets a private copy of
/campaign/template (seed), runs runScript.py on 8 ranks, and leaves a small
hashed result directory. Sequential, restartable (completed jobs are skipped
only when their plan hash matches), bounded by the global deadline. A failed
or timed-out solve is recorded as such: no cap is adapted, no gradient is
produced on a failed state. No optimization.
"""
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import tarfile
import time

ROOT = Path('/campaign')
sys.path.insert(0, str(ROOT))
import cf_pilot_analysis as analysis  # noqa: E402

STOP = re.compile(r'Minimal residual ([\deE.+-]+) satisfied the prescribed tolerance ([\deE.+-]+)')
ADJOINT = re.compile(r'\*\*Completed\*\*! Total iterations: (\d+)\. PetscConvergedReason: (-?\d+)\. ([\d.]+) s')


def atomic(path, value):
    temp = path.with_suffix(path.suffix + '.tmp')
    temp.write_text(json.dumps(value, indent=1) + '\n')
    temp.replace(path)


def status(stage, **extra):
    atomic(ROOT / 'status.json', dict(stage=stage, time=time.strftime('%FT%TZ', time.gmtime()), **extra))


def run_job(job, plan, plan_sha, remaining):
    out = ROOT / 'results' / job['id']
    record_path = out / 'record.json'
    if record_path.is_file():
        previous = json.loads(record_path.read_text())
        if previous.get('status') == 'completed' and previous.get('plan_sha256') == plan_sha:
            return previous
        # A failed attempt is kept for inspection; never silently overwritten.
        shutil.move(str(out), str(out) + '.attempt_' + time.strftime('%Y%m%dT%H%M%SZ', time.gmtime()))
    out.mkdir(parents=True)
    work = ROOT / 'work' / job['id']
    if work.exists():
        shutil.rmtree(work)
    shutil.copytree(ROOT / 'template', work, symlinks=True)
    (work / 'logs').mkdir(exist_ok=True)
    point = {'purpose': job['role'], 'legs': job['legs']}
    (work / 'logs/derivative_point.json').write_text(json.dumps(point, indent=1) + '\n')
    env = dict(os.environ)
    env.update(plan['environment'])
    env.update(DERIVATIVE_POINT_FILE=str(work / 'logs/derivative_point.json'),
               DERIVATIVE_OUTPUT=str(work / 'derivative.json'), N_PROCS=str(plan['primal']['mpi_ranks']))
    if job.get('totals_of'):
        env['DERIVATIVE_TOTALS_OF'] = ','.join(job['totals_of'])
    limit = plan['primal']['timeout_s_per_solve'] * len(job['legs'])
    if job['task'] == 'derivative_totals':
        limit += plan['adjoint']['timeout_s_total']
    limit = min(limit, max(remaining, 0))
    record = {'job': job['id'], 'task': job['task'], 'plan_sha256': plan_sha, 'timeout_s': limit,
              'started': time.strftime('%FT%TZ', time.gmtime()), 'legs': [l['label'] for l in job['legs']]}
    log = work / 'logs/run.log'
    start = time.monotonic()
    command = ['mpirun', '--use-hwthread-cpus', '--bind-to', 'none', '-np', str(plan['primal']['mpi_ranks']),
               'python3', 'runScript.py', '-task', job['task']]
    with log.open('wb') as stream:
        process = subprocess.Popen(command, cwd=work, env=env, stdout=stream, stderr=subprocess.STDOUT,
                                   stdin=subprocess.DEVNULL, start_new_session=True)
        try:
            code = process.wait(timeout=limit) if limit > 0 else None
            timed_out = limit <= 0
            if timed_out:
                raise subprocess.TimeoutExpired(command, limit)
        except subprocess.TimeoutExpired:
            timed_out = True
            os.killpg(process.pid, signal.SIGTERM)
            try:
                process.wait(timeout=60)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait()
            code = process.returncode
    record.update(wall_s=time.monotonic() - start, exit_code=code, timed_out=timed_out)
    text = log.read_text(errors='replace')
    stops = STOP.findall(text)
    adjoints = [{'iterations': int(a), 'petsc_reason': int(b), 'clock_s': float(c)} for a, b, c in ADJOINT.findall(text)]
    record.update(residual_stops=stops, adjoint_solves=adjoints)
    with gzip.open(out / 'run.log.gz', 'wb') as stream:
        stream.write(log.read_bytes())
    for name in ('primal_stopping_policy.json', 'flow_model.json', 'primal_state_provenance.json'):
        if (work / 'logs' / name).is_file():
            shutil.copy2(work / 'logs' / name, out / name)
    problems = []
    derivative = work / 'derivative.json'
    if timed_out:
        problems.append('timeout: budget/infrastructure failure, not a physical conclusion')
    if code != 0:
        problems.append(f'exit code {code}')
    if not derivative.is_file():
        problems.append('no derivative.json')
    else:
        shutil.copy2(derivative, out / 'derivative.json')
        report = json.loads(derivative.read_text())
        errors = [l['label'] for l in report['legs'] if l.get('analysis_error')]
        if errors or len(report['legs']) != len(job['legs']):
            problems.append(f'analysis error or missing legs: {errors}')
        target = plan['primal']['residual_target']
        good = [s for s in stops if float(s[0]) <= target and float(s[1]) == target]
        if len(good) < len(job['legs']):
            problems.append(f'residual-stop evidence for {len(good)} of {len(job["legs"])} solves')
        if job['task'] == 'derivative_totals':
            wanted = set(job.get('totals_of', []))
            if not wanted.issubset(report.get('totals', {})):
                problems.append('adjoint totals missing')
            # One linear solve per right-hand side is expected; every reported one must have converged.
            if len(adjoints) < len(wanted) or any(a['petsc_reason'] <= 0 for a in adjoints):
                problems.append(f'adjoint convergence evidence insufficient: {adjoints}')
    # Final decomposed fields of the last state, for later offline maps.
    try:
        with tarfile.open(out / 'final_fields.tar.gz', 'w:gz') as archive:
            for processor in sorted(work.glob('processor[0-9]*')):
                times = sorted((p for p in processor.iterdir() if p.is_dir() and re.fullmatch(r'[0-9.eE+-]+', p.name)
                                and float(p.name) > 0), key=lambda p: float(p.name))
                if times:
                    archive.add(times[-1], arcname=f'{processor.name}/{times[-1].name}')
    except (OSError, ValueError) as error:
        record['final_fields_error'] = str(error)
    record.update(status='completed' if not problems else 'failed', problems=problems,
                  outputs={p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(out.iterdir())
                           if p.is_file()})
    atomic(record_path, record)
    shutil.rmtree(work, ignore_errors=True)
    return record


def main():
    plan_bytes = (ROOT / 'pilot_plan.json').read_bytes()
    plan = json.loads(plan_bytes)
    plan_sha = hashlib.sha256(plan_bytes).hexdigest()
    clock = ROOT / 'campaign_start.txt'
    if not clock.is_file():
        clock.write_text(str(time.time()) + '\n')
    begin = float(clock.read_text())
    deadline = begin + plan['budget']['deadline_s']
    (ROOT / 'results').mkdir(exist_ok=True)
    phase2_checked = False
    for job in plan['jobs']:
        if job['phase'] == 2 and not phase2_checked:
            reports = analysis.load_results(ROOT / 'results')
            result = analysis.analyse(plan, reports, ROOT / 'template/post', directions=['main10'])
            decision = analysis.continuation(result)
            atomic(ROOT / 'results/phase1_analysis.json', result)
            atomic(ROOT / 'results/continuation.json', decision)
            phase2_checked = True
            if not decision['proceed']:
                status('stopped_before_phase2', reason=decision['reason'])
                return 0
        remaining = deadline - time.time()
        if remaining <= 60:
            status('deadline_reached', next_job=job['id'])
            return 0
        status('running', job=job['id'])
        record = run_job(job, plan, plan_sha, remaining)
        print(job['id'], record['status'], 'wall %.0f s' % record.get('wall_s', 0), record.get('problems'), flush=True)
        if record['status'] != 'completed' and job['critical']:
            status('stopped_critical_job_failed', job=job['id'], problems=record['problems'])
            return 1
    if plan.get('directions'):  # derivative pilots only; a polar plan has no directions
        reports = analysis.load_results(ROOT / 'results')
        atomic(ROOT / 'results/final_analysis.json', analysis.analyse(plan, reports, ROOT / 'template/post'))
    status('completed')
    return 0


if __name__ == '__main__':
    sys.exit(main())
