#!/usr/bin/env python3
"""Summarize frozen wall audits; do not infer physical labels from solver status."""
import argparse
from collections import Counter
import csv
import json
from pathlib import Path

import numpy as np


def spatial_metrics(csv_path, tau_ref):
    faces = np.genfromtxt(csv_path, delimiter=',', names=True)
    x = faces['x']
    extent = np.ptp(x)
    if extent <= 0:
        raise ValueError('zero x extent')
    xi = (x - x.min()) / extent
    w = faces['area'] * faces['side_weight']
    w /= w.sum()
    tangent_response = np.exp(-np.logaddexp(0., 10 * faces['tau_tangent'] / tau_ref))
    delta = faces['contribution'] - w * tangent_response
    return {'S_from_csv': float(faces['contribution'].sum()),
            'delta_projection': float(delta.sum()),
            'delta_first_5pct_x_extent': float(delta[xi < .05].sum()),
            'S_first_5pct_x_extent': float(faces['contribution'][xi < .05].sum()),
            'S_last_10pct_x_extent': float(faces['contribution'][xi > .9].sum()),
            'zone_definition': 'patch x-coordinate extent, not curvilinear/chord coordinates'}


def compare_scalar(result, absolute=1e-8, relative=1e-6):
    ref = result['metadata']['logs/primary_state.json']
    definition = result['definition']
    expected = {'separation_measure_mode': definition['measure_mode'],
                'separation_tau_ref_pa': definition['tau_ref_pa'],
                'separation_softplus_beta': definition['beta']}
    if any(ref.get(k) != v for k, v in expected.items()):
        raise ValueError('historical sensor parameters differ')
    if ref.get('field_scenario') != 'high_lift' or ref['aoa_deg'] != result['aoa_deg']:
        raise ValueError('scenario/incidence mismatch')
    states = [s for s in result['states'] if s['status'] == 'extracted']
    if len(states) != 1:
        raise ValueError('comparison requires one unambiguous saved state')
    if 'separation_tau_ref_solver' in ref:
        actual = states[0].get('tau_ref_solver')
        expected_scale = ref['separation_tau_ref_solver']
        if actual is None or not np.isfinite([actual, expected_scale]).all() or not np.isclose(
                actual, expected_scale, rtol=1e-12, atol=0):
            raise ValueError('solver-unit stress reference differs from recorded DAFoam scale')
    rows = {}
    for patch in ('main', 'flap'):
        value = states[0]['patches'][patch]['S_current']
        target = ref[patch + '_separation']
        if not np.isfinite([value, target]).all():
            raise ValueError('nonfinite scalar')
        tolerance = max(absolute, relative * abs(target))
        rows[patch] = {'DAFoam': target, 'offline': value, 'absolute_error': abs(value-target),
                       'tolerance': tolerance, 'pass': abs(value-target) <= tolerance}
    return {'case': result['case'], 'time': states[0]['time'],
            'scope': 'scalar reconstruction on this saved state only; no gradient certification',
            'absolute_tolerance': absolute, 'relative_tolerance': relative, 'patches': rows,
            'pass': all(r['pass'] for r in rows.values())}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--audit', type=Path, required=True)
    parser.add_argument('--equivalence', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    status = json.loads((args.audit / 'status.json').read_text())
    rows = []
    for p in sorted(args.audit.glob('*/*/result.json')):
        d = json.loads(p.read_text())
        meta = d.get('metadata', {}).get('result.json', {})
        for state in d.get('states', []):
            if state['status'] != 'extracted':
                continue
            same_time = float(state['time']) == meta.get('last_time')
            for patch, metrics in state['patches'].items():
                spatial = spatial_metrics(p.parent / f'{state["time"]}_{patch}.csv', state['tau_ref_solver'])
                if abs(spatial['S_from_csv'] - metrics['S_current']) > 1e-12:
                    raise ValueError('CSV does not match scalar')
                rows.append({'case': p.parent.name, 'family': p.parent.parent.name,
                             'patch': patch, 'alpha': d['aoa_deg'], 'time': state['time'],
                             'solver': meta.get('solver'), 'mesh': meta.get('mesh'),
                             'scheme': meta.get('scheme'), 'source_label': meta.get('label'),
                             'source_exit_code': meta.get('exit_code'),
                             'CL_mean': meta.get('CL_mean'), 'CL_std': meta.get('CL_std'),
                             'field_matches_last_time': same_time, **metrics, **spatial})
    eq_path = next(args.equivalence.glob('*/*/result.json'))
    equivalence = compare_scalar(json.loads(eq_path.read_text()))
    summary = {'status_counts': dict(Counter(c['status'] for c in status['cases'])),
               'extracted_states': len(rows)//2, 'equivalence': equivalence, 'rows': rows,
               'calibration_status': 'not_ready: incomplete production coverage and independent labels'}
    (args.output / 'summary.json').write_text(json.dumps(summary, indent=2, allow_nan=False)+'\n')
    with (args.output / 'summary.csv').open('w') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader(); writer.writerows(rows)
    lines = ['| Cas | α | Label source | S principal | S tangentiel principal | S volet |',
             '|---|---:|---|---:|---:|---:|']
    for main in rows[::2]:
        flap = next(r for r in rows if r['case'] == main['case'] and r['time'] == main['time'] and r['patch'] == 'flap')
        lines.append(f"| {main['case']} | {main['alpha']:g} | {main['source_label']} | {main['S_current']:.8f} | {main['S_tangent_diagnostic']:.8f} | {flap['S_current']:.8f} |")
    (args.output / 'table.md').write_text('\n'.join(lines)+'\n')
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    fig, axes = plt.subplots(1, 3, figsize=(13, 4), constrained_layout=True)
    for scheme in ('luv', 'cubic', 'lust'):
        main = sorted([r for r in rows if r['scheme'] == scheme and r['patch'] == 'main'], key=lambda r:r['alpha'])
        flap = sorted([r for r in rows if r['scheme'] == scheme and r['patch'] == 'flap'], key=lambda r:r['alpha'])
        axes[0].errorbar([r['alpha'] for r in main], [r['CL_mean'] for r in main],
                         yerr=[r['CL_std'] for r in main], marker='o', label=scheme)
        for ax, data in zip(axes[1:], (main, flap)):
            ax.semilogy([r['alpha'] for r in data], [r['S_current'] for r in data], 'o-', label=scheme)
    for ax, title in zip(axes, ('CL moyen ± écart-type', 'S principal — instantané', 'S volet — instantané')):
        ax.set(title=title, xlabel='Incidence (°)'); ax.grid(True, alpha=.25); ax.legend()
    fig.suptitle('NLR7301 · Mantle +1 · SA natif incompressible · états finaux, dont non convergés')
    fig.savefig(args.output / 'nlr_sensors.png', dpi=160)
    plt.close(fig)
    print(json.dumps({k:v for k,v in summary.items() if k != 'rows'}, indent=2))


if __name__ == '__main__':
    main()
