#!/usr/bin/env python3
"""Classify the C03 pilot with the repository derivative contract (no CFD).

Used inside the runner for the phase-2 continuation rule and afterwards for
the full table. Raw values are never recentred. A status here is numerical;
it does not qualify directions, incidences or responses that were not run.
"""
import argparse
import json
import math
from pathlib import Path
import sys

PREFIX = 'high_lift.aero_post.'
RESPONSES = [PREFIX + n for n in ('mainCfMargin', 'flapCfMargin', 'mainSeparation', 'flapSeparation', 'CL', 'CD')]
NOISE_SET = (('base', 0), ('noise_main10_p3mm', 1), ('noise_main10_m3mm', 1))


def scalar(leg, name):
    value = leg.get('responses', {}).get(name, leg.get('values', {}).get(name))
    while isinstance(value, list) and len(value) == 1:
        value = value[0]
    if not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return float(value)


def applied_increment(report, leg):
    """Actually applied physical increments, from the recorded design values."""
    out = []
    for group, base in report['base_design_variables'].items():
        value = leg['values'][group]
        for i, (a, b) in enumerate(zip(value, base)):
            if a != b:
                out.append((group, i, float(a - b)))
    return out


def load_results(results):
    reports = {}
    for path in sorted(Path(results).glob('*/record.json')):
        record = json.loads(path.read_text())
        if record.get('status') != 'completed':
            continue
        reports[record['job']] = json.loads((path.parent / 'derivative.json').read_text())
    return reports


def analyse(plan, reports, post_dir, directions=None):
    sys.path.insert(0, str(post_dir))
    from topology.derivatives import classify_component  # noqa: E402
    cls = plan['classification']
    out = {'missing_jobs': [j['id'] for j in plan['jobs'] if j['id'] not in reports], 'rows': [],
           'noise': {}, 'identical_start': {}, 'activity': {}, 'applied_steps': []}
    if any(j not in reports for j in ('base', 'adjoint')):
        out['status'] = 'base or adjoint task missing'
        return out
    adjoint = reports['adjoint']
    if adjoint.get('totals_driver_scaling') is not False or 'totals' not in adjoint:
        out['status'] = 'adjoint totals missing or scaled'
        return out
    base_leg = adjoint['legs'][-1]
    for response in RESPONSES:
        samples = []
        for job, index in NOISE_SET:
            if job in reports:
                value = scalar(reports[job]['legs'][index], response)
                if value is not None:
                    samples.append({'job': job, 'leg': index, 'value': value})
        measured = (max(s['value'] for s in samples) - min(s['value'] for s in samples)) if len(samples) >= 2 else None
        prior = cls['noise_priors'].get(response)
        out['noise'][response] = {'samples': samples, 'measured_range': measured, 'prior': prior,
                                  'u_R': None if measured is None else max(measured, prior or 0.0)}
        checks = {}
        for job, fd in (('noise_main10_p3mm', 'main10_p0.003'), ('noise_main10_m3mm', 'main10_m0.003')):
            if job in reports and fd in reports:
                a, b = scalar(reports[job]['legs'][0], response), scalar(reports[fd]['legs'][0], response)
                if a is not None and b is not None:
                    checks[fd + ' repeat'] = abs(a - b)
        a, b = scalar(base_leg, response), scalar(reports['base']['legs'][0], response)
        if a is not None and b is not None:
            checks['adjoint-task base repeat'] = abs(a - b)
        out['identical_start'][response] = {'differences': checks, 'limit': cls['identical_start_limit'],
                                            'pass': all(v <= cls['identical_start_limit'] for v in checks.values())}
    for element in ('main', 'flap'):
        value = scalar(base_leg, PREFIX + element + 'CfMargin')
        cap, scaler = plan['candidate_caps'][element], plan['candidate_caps']['scalers'][element]
        if value is not None:
            slack = scaler * (cap - value)
            out['activity'][element + 'CfMargin'] = {'base_value': value, 'cap': cap, 'scaler': scaler,
                                                     'scaled_slack': slack, 'active': slack <= 0.05}
    for direction in plan['directions']:
        if directions and direction['id'] not in directions:
            continue
        group, index = direction['group'], direction['index']
        legs = {}
        for job in plan['jobs']:
            if job.get('direction') != direction['id'] or job['id'] not in reports:
                continue
            report = reports[job['id']]
            leg = report['legs'][0]
            delta = applied_increment(report, leg)
            ok = len(delta) == 1 and delta[0][:2] == (group, index) and math.isclose(
                delta[0][2], job['h'], rel_tol=1e-9, abs_tol=1e-14)
            surface = leg.get('surface')
            out['applied_steps'].append({'job': job['id'], 'planned': job['h'], 'applied': delta,
                                         'matches_plan': ok, 'surface': surface})
            if ok and not leg.get('analysis_error'):
                legs[job['h']] = leg
        for response in RESPONSES:
            row = {'response': response, 'direction': direction['id'], 'unit': direction['unit']}
            levels = [{'h': h, 'plus': scalar(legs[h], response) if h in legs else None,
                       'minus': scalar(legs[-h], response) if -h in legs else None}
                      for h in sorted(direction['steps'])]
            row['fd'] = [{'h': lv['h'], 'D': (lv['plus'] - lv['minus']) / (2 * lv['h'])
                          if lv['plus'] is not None and lv['minus'] is not None else None} for lv in levels]
            matrix = adjoint['totals'].get(response, {}).get(group)
            if matrix is None:
                row['status'] = 'no_adjoint_in_this_pilot'
                out['rows'].append(row)
                continue
            # The driver totals carry only the incidence component of patchV.
            column = 0 if group == 'patchV' else index
            slope = float(matrix[0][column])
            noise = out['noise'][response]['u_R']
            row['adjoint'] = slope
            if not noise:
                row['status'] = 'noise_unresolved'
                row['reason'] = 'zero or missing measured range is not zero uncertainty'
                out['rows'].append(row)
                continue
            result = classify_component(levels, slope, scalar(base_leg, response), noise,
                                        cls['coverage_factor_k'], cls['relative_error_ceiling'],
                                        cls['relative_error_target'], False)
            row.update(status=result['status'], clear_disagreement=result['clear_disagreement'],
                       within_uncertainty=result['within_uncertainty'], detail=result)
            out['rows'].append(row)
    out['status'] = 'analysed'
    return out


def continuation(analysis):
    """Phase-2 rule of the frozen plan: no clear disagreement of mainCfMargin along main10."""
    rows = [r for r in analysis.get('rows', []) if r['response'] == PREFIX + 'mainCfMargin' and r['direction'] == 'main10']
    if analysis.get('status') != 'analysed' or not rows:
        return {'proceed': False, 'reason': 'phase-1 analysis unavailable: ' + str(analysis.get('status'))}
    row = rows[0]
    if row.get('clear_disagreement'):
        return {'proceed': False, 'reason': 'clear disagreement of mainCfMargin along main10', 'status': row['status']}
    return {'proceed': True, 'reason': 'no clear disagreement of mainCfMargin along main10', 'status': row['status']}


def tool_decision(analysis, limit=0.20):
    """Go rule for using the sensor as an optimization constraint (user decision, 8 December 2026).

    No-go only if the main-element Cf-margin gradient has a wrong sign, or is off
    by more than `limit` at every resolved step, in a direction that was run.
    This is looser than the 5 % contract status, which stays reported.
    """
    if analysis.get('status') != 'analysed':
        return {'go': False, 'reason': 'pilot analysis unavailable: ' + str(analysis.get('status')), 'directions': {}}
    verdicts = {}
    for element in ('main', 'flap'):
        for row in analysis['rows']:
            if row['response'] != PREFIX + element + 'CfMargin':
                continue
            detail = row.get('detail')
            levels = [lv for lv in (detail or {}).get('levels', []) if lv.get('status') != 'missing']
            resolved = [lv for lv in levels if lv.get('meaningful') and 'e_rel' in lv]
            if not levels:
                verdict = {'verdict': 'unavailable'}
            elif any(lv.get('sign_mismatch') for lv in levels):
                verdict = {'verdict': 'bad_sign'}
            elif not resolved:
                verdict = {'verdict': 'unresolved'}
            else:
                best = min(lv['e_rel'] for lv in resolved)
                verdict = {'verdict': 'ok' if best <= limit else 'bad', 'best_relative_error': best,
                           'relative_errors': {str(lv['h']): lv['e_rel'] for lv in resolved}}
            verdict['contract_status'] = row.get('status')
            verdicts[f'{element}:{row["direction"]}'] = verdict
    main = {k: v for k, v in verdicts.items() if k.startswith('main:')}
    bad = sorted(k for k, v in main.items() if v['verdict'].startswith('bad'))
    if 'main:main10' not in main or main['main:main10']['verdict'] == 'unavailable':
        return {'go': False, 'reason': 'main-element result along main10 unavailable', 'directions': verdicts}
    if bad:
        return {'go': False, 'reason': 'main-element gradient wrong or off by more than %g: %s' % (limit, bad),
                'directions': verdicts}
    return {'go': True, 'reason': 'no wrong sign and no resolved error above %g on the main element' % limit,
            'limit': limit, 'directions': verdicts,
            'flap_note': 'flap rows are reported, not gating: its response is far from its cap in this pilot'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--decision', type=Path, help='also write the tool go/no-go decision here')
    parser.add_argument('--plan', type=Path, required=True)
    parser.add_argument('--results', type=Path, required=True)
    parser.add_argument('--post', type=Path, help='project post/ directory (default: two levels above this file)')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    plan = json.loads(args.plan.read_text())
    # Resolved only when needed: the script also runs from a flat campaign directory.
    post = args.post or Path(__file__).resolve().parents[2] / 'post'
    analysis = analyse(plan, load_results(args.results), post)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(analysis, indent=1) + '\n')
    if args.decision:
        decision = tool_decision(analysis)
        args.decision.write_text(json.dumps(decision, indent=1) + '\n')
        print(json.dumps({k: decision[k] for k in ('go', 'reason')}))
    for row in analysis.get('rows', []):
        fd = ' '.join('%.5g' % f['D'] if f['D'] is not None else 'missing' for f in row['fd'])
        print(f"{row['response'].split('.')[-1]:15} {row['direction']:8} {row['status']:26} "
              f"adjoint {row.get('adjoint', float('nan')):+.5g} | FD {fd}")
    print(json.dumps({'status': analysis.get('status'), 'missing_jobs': analysis.get('missing_jobs'),
                      'activity': analysis.get('activity')}, indent=1))


if __name__ == '__main__':
    main()
