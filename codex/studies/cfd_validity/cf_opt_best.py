#!/usr/bin/env python3
"""Best feasible design of the optimization history, and its validation polar plan.

Runs inside the solver image (needs pyoptsparse). Reads OptView.hst, converts
the driver-scaled values to physical units with the scalers recorded in
logs/optimizer_settings.json, keeps the evaluations whose every constraint is
satisfied within `tolerance` (scaled units), and selects the largest CL.
Writes best.json and a polar plan (schema of cf_pilot_job.py) in which every
incidence of the selected shape starts from the baseline seed.

The selection is a bookkeeping step: the polar decides whether the lift gain
and the stall margin are real.
"""
import argparse
import json
from pathlib import Path

import numpy as np
from pyoptsparse import History

SIZES = {'patchV': 2, 'flapRotation': 1, 'flapTranslation': 2, 'mainShape': 14, 'flapShape': 10}
SCALER_KEYS = {'patchV': 'aoa', 'flapRotation': 'flap_rotation', 'flapTranslation': 'flap_translation',
               'mainShape': 'main_shape', 'flapShape': 'flap_shape'}
PREFIX = 'high_lift.aero_post.'
OFFSETS = [-1.0, -0.5, -0.25, 0.0, 0.25, 0.5, 0.75, 1.0, 1.5]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--history', type=Path, required=True)
    parser.add_argument('--settings', type=Path, required=True, help='logs/optimizer_settings.json')
    parser.add_argument('--polar-template-plan', type=Path, required=True, help='baseline polar plan to copy settings from')
    parser.add_argument('--base-aoa', type=float, default=10.5)
    parser.add_argument('--tolerance', type=float, default=2.0e-3)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--polar-plan', type=Path, required=True)
    args = parser.parse_args()
    settings = json.loads(args.settings.read_text())
    scalers = settings['design_variable_scalers']
    caps = settings['cf_margin_caps']
    history = History(str(args.history))
    con_info = history.getConInfo()
    names = list(SIZES) + [PREFIX + 'CL'] + list(con_info)
    values = history.getValues(names=names, major=False, scale=False)
    count = len(values[PREFIX + 'CL'])
    rows = []
    for i in range(count):
        worst, worst_name = 0.0, None
        for name, info in con_info.items():
            v = np.atleast_1d(np.asarray(values[name][i], dtype=float))
            lower = np.broadcast_to(np.asarray(info['lower'], dtype=float), v.shape)
            upper = np.broadcast_to(np.asarray(info['upper'], dtype=float), v.shape)
            violation = float(max(np.max(lower - v), np.max(v - upper), 0.0))
            if violation > worst:
                worst, worst_name = violation, name
        design = {}
        for group, size in SIZES.items():
            scaled = np.atleast_1d(np.asarray(values[group][i], dtype=float))
            physical = scaled / scalers[SCALER_KEYS[group]]
            design[group] = physical.tolist()
        rows.append({'evaluation': i, 'CL': -float(np.ravel(values[PREFIX + 'CL'][i])[0]),
                     'aoa_deg': design['patchV'][0],
                     'mainCfMargin': float(np.ravel(values[PREFIX + 'mainCfMargin'][i])[0]) * caps['main'],
                     'flapCfMargin': float(np.ravel(values[PREFIX + 'flapCfMargin'][i])[0]) * caps['flap'],
                     'worst_scaled_violation': worst, 'worst_constraint': worst_name,
                     'feasible': worst <= args.tolerance, 'design': design})
    feasible = [r for r in rows if r['feasible']]
    result = {'evaluations': count, 'tolerance_scaled': args.tolerance, 'caps': caps,
              'table': [{k: v for k, v in r.items() if k != 'design'} for r in rows]}
    if not feasible:
        result['error'] = 'no evaluation satisfies every constraint within the tolerance'
        args.output.write_text(json.dumps(result, indent=1) + '\n')
        raise SystemExit(1)
    best = max(feasible, key=lambda r: r['CL'])
    baseline = rows[0]
    result.update(best=best, baseline={k: v for k, v in baseline.items() if k != 'design'},
                  gain_CL=best['CL'] - baseline['CL'],
                  note='selected from the optimizer history; not validated until its polar is examined')
    args.output.write_text(json.dumps(result, indent=1) + '\n')
    # Polar of the selected shape: same settings as the baseline calibration polar.
    plan = json.loads(args.polar_template_plan.read_text())
    design = best['design']
    jobs = []
    for offset in OFFSETS:
        alpha = best['aoa_deg'] + offset
        increments = {'patchV': [0.0, alpha - args.base_aoa], 'flapRotation': design['flapRotation'],
                      'flapTranslation': design['flapTranslation'], 'mainShape': design['mainShape'],
                      'flapShape': design['flapShape']}
        label = f'opt_aoa_{offset:+g}'
        jobs.append({'id': label, 'phase': 1, 'task': 'derivative_point', 'critical': False,
                     'role': 'polar point of the selected optimized shape, from the baseline seed',
                     'offset_deg': offset, 'legs': [{'label': label, 'increments': increments}]})
    plan.update(name='validation polar of the selected optimized shape (working mesh)',
                selected_evaluation=best['evaluation'], design_aoa_deg=best['aoa_deg'], jobs=jobs)
    plan['budget'] = dict(plan['budget'], primal_solves=len(jobs), deadline_s=len(jobs) * 7200)
    args.polar_plan.write_text(json.dumps(plan, indent=1) + '\n')
    print(json.dumps({'best_evaluation': best['evaluation'], 'CL': best['CL'], 'aoa_deg': best['aoa_deg'],
                      'gain_CL': result['gain_CL'], 'feasible_evaluations': len(feasible), 'of': count}))


if __name__ == '__main__':
    main()
