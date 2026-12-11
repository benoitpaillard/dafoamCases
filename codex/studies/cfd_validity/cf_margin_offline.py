#!/usr/bin/env python3
"""C01: offline comparison of wall-shear sensor definitions on saved states.

No CFD. Reads the hashed inputs collected by collect_cf_margin_inputs.py and
reuses the audited field readers. Stages:

  inventory      one row per saved state (model, mesh, branch, incidence, status)
  distributions  suction-side Cf distributions used to choose the grid
  evaluate       witness, positive threshold, tangent and windows on a frozen grid

Solver convergence labels are those of the sources; they are not physical
stall labels.
"""
import argparse
import csv
import hashlib
import importlib.util
import json
import math
from pathlib import Path
import re

import numpy as np

HERE = Path(__file__).resolve().parent


def load(name):
    spec = importlib.util.spec_from_file_location(name, HERE / (name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


audit = load('audit_stall_fields')
sensor = load('cf_margin_sensor')

U_INF = 50.0  # all collected states; captures record it, NLR launcher fixes it
RHO_FALLBACK = 1.22523
ZONES = (('nose', -math.inf, 0.10), ('mid', 0.10, 0.70), ('aft', 0.70, 0.97), ('te', 0.97, math.inf))


def atomic_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + '.tmp')
    temp.write_text(json.dumps(value, indent=2, allow_nan=False) + '\n')
    temp.replace(path)


def inventory(inputs):
    rows = []
    for family in sorted(p for p in inputs.iterdir() if p.is_dir()):
        for case in sorted(p for p in family.iterdir() if p.is_dir()):
            times = sorted((float(p.name), p.name) for p in case.iterdir()
                           if p.is_dir() and audit.numeric(p.name) and float(p.name) > 0)
            if not times:
                continue
            row = {'family': family.name, 'case': case.name, 'path': str(case.relative_to(inputs)),
                   'time': times[-1][1], 'U_inf': U_INF, 'branch': 'cold uniform start'}
            primary = case / 'logs/primary_state.json'
            if primary.is_file():
                state = json.loads(primary.read_text())
                qualification = json.loads((family / 'primal_qualification.json').read_text())
                row.update({
                    'geometry': 'codex C2 two-element', 'model': 'DASimpleFoam SA-Fv3',
                    'mesh': 'Mantle +1 (m_d100_p1)', 'scheme': 'linearUpwindV',
                    'aoa_deg': state['aoa_deg'], 'CL': state['CL'],
                    'rho': state['flow_model']['rho0'], 'rho_source': 'recorded flow_model.rho0',
                    'U_inf': state['flow_model']['U0'],
                    'source_label': 'residual stop ' + qualification['native_residual_stops'][-1][0],
                    'witness_dafoam': {'main': state['main_separation'], 'flap': state['flap_separation']},
                    'role': 'exploration'})
            else:
                meta = json.loads((case / 'result.json').read_text())
                level = '+2' if '_p2_' in case.name else '+1'
                row.update({
                    'geometry': meta['geometry'], 'model': 'native simpleFoam, standard SA',
                    'mesh': 'Mantle ' + level + ' (' + meta['mesh'] + ')', 'scheme': meta['scheme'],
                    'aoa_deg': meta['aoa_deg'], 'CL': meta['CL_mean'], 'CL_std': meta['CL_std'],
                    'rho': RHO_FALLBACK, 'rho_source': 'adopted common reference (witness only)',
                    'source_label': meta['label'],
                    # +2 states are kept for transfer evaluation, not for choosing the grid.
                    'role': 'transfer_reserved' if level == '+2' else 'exploration'})
            rows.append(row)
    return rows


def wall_state(inputs, row):
    case = inputs / row['path']
    manifest = []
    data = audit.read(case / row['time'] / 'wallShearStress', manifest)
    dims = [float(x) for x in re.search(rb'dimensions\s*\[([^]]+)\]', data).group(1).split()]
    if dims != [0, 2, -2, 0, 0, 0, 0]:
        raise ValueError('this study expects kinematic wall stress (incompressible states)')
    geometry = audit.wall_mesh(case, row['time'], manifest)
    patches = {}
    for name, faces in geometry.items():
        # Native wallShearStress has the opposite sign of the body traction.
        patches[name] = {'tau_body': -audit.patch_vectors(data, name, len(faces)),
                         'ids': np.array([f[0] for f in faces]),
                         'centers': np.array([f[1] for f in faces]),
                         'normals': np.array([f[2] for f in faces]),
                         'areas': np.array([f[3] for f in faces])}
    return patches, manifest


def configurations(grid):
    """Named sensor definitions; every state receives all of them."""
    q = None  # filled per state
    configs = [('witness', dict(measure_mode='separatedAreaFraction', direction_mode='parallelToFlow')),
               ('tangent_legacy', dict(measure_mode='separatedAreaFraction', direction_mode='geometricTangent'))]
    for threshold in grid['thresholds']:
        for width in grid['widths']:
            tag = f'c{threshold:g}_w{width:g}'
            base = dict(measure_mode='cfMargin', cf_threshold=threshold, cf_width=width)
            configs.append(('threshold_' + tag, dict(base, direction_mode='parallelToFlow')))
            configs.append(('threshold_tangent_' + tag, dict(base, direction_mode='geometricTangent')))
            for name, window in grid['windows'].items():
                configs.append((f'threshold_tangent_{name}_' + tag,
                                dict(base, direction_mode='geometricTangent',
                                     chordwise_mask='smoothWindow', **window)))
    return configs


def evaluate_patch(patch, row, options):
    q_ref = 0.5 * row['U_inf'] ** 2
    kwargs = dict(options)
    if kwargs['measure_mode'] == 'separatedAreaFraction':
        kwargs.update(tau_ref=1.0 / row['rho'], beta=10.0)
    else:
        kwargs['cf_reference_pressure'] = q_ref
    value, denominator, columns, frame = sensor.evaluate(
        patch['tau_body'], patch['centers'], patch['normals'], patch['areas'], row['aoa_deg'], **kwargs)
    weight = columns['weight']
    contribution = weight * columns['response'] / denominator
    z = columns['argument']
    out = {'S': value, 'denominator': denominator,
           'transition_fraction': float(weight[np.abs(z) < 2].sum() / denominator),
           'saturated_fraction': float(weight[z >= 2].sum() / denominator),
           'lower_side_contribution': float(contribution[columns['lower_side']].sum())}
    for name, low, high in ZONES:
        out['zone_' + name] = float(contribution[(columns['s'] >= low) & (columns['s'] < high)].sum())
    return out, columns, frame


def stage_distributions(inputs, output, rows):
    """Area-weighted suction-side tangential Cf percentiles, exploration states only."""
    table = []
    for row in rows:
        if row['role'] != 'exploration':
            continue
        patches, _ = wall_state(inputs, row)
        for name, patch in patches.items():
            _, _, col, _ = sensor.evaluate(
                patch['tau_body'], patch['centers'], patch['normals'], patch['areas'], row['aoa_deg'],
                measure_mode='cfMargin', direction_mode='geometricTangent', cf_threshold=0.0,
                cf_width=1.0, cf_reference_pressure=0.5 * row['U_inf'] ** 2)
            keep = col['side_weight'] > 0.5
            cf, w = col['cf'][keep], patch['areas'][keep]
            order = np.argsort(cf)
            cumulative = np.cumsum(w[order]) / w.sum()
            pct = {f'p{p}': float(cf[order][np.searchsorted(cumulative, p / 100)]) for p in (1, 5, 10, 25, 50)}
            aft = keep & (col['s'] > 0.90) & (col['s'] < 0.97)
            table.append({'case': row['case'], 'family': row['family'], 'aoa_deg': row['aoa_deg'],
                          'source_label': row['source_label'], 'patch': name, **pct,
                          'aft_mean_s0.90_0.97': float(np.average(col['cf'][aft], weights=patch['areas'][aft]))})
    atomic_json(output / 'cf_distributions.json', table)
    return table


def stage_evaluate(inputs, output, rows, grid):
    configs = configurations(grid)
    records, frames, manifest_all = [], {}, []
    faces_dir = output / 'faces'
    faces_dir.mkdir(parents=True, exist_ok=True)
    for row in rows:
        patches, manifest = wall_state(inputs, row)
        manifest_all.extend(manifest)
        for name, patch in patches.items():
            base_columns = {}
            for label, options in configs:
                out, columns, frame = evaluate_patch(patch, row, options)
                records.append({'family': row['family'], 'case': row['case'], 'patch': name,
                                'aoa_deg': row['aoa_deg'], 'role': row['role'],
                                'source_label': row['source_label'], 'config': label, **out})
                if label == 'witness':
                    base_columns['cf_parallel'] = columns['projected'] / (0.5 * row['U_inf'] ** 2)
                    base_columns.update(s=columns['s'], side_weight=columns['side_weight'])
                    s = columns['s']
                    frames[row['family'] + '/' + row['case'] + '/' + name] = dict(
                        frame, s_min=float(s.min()), s_max=float(s.max()))
                elif label == 'tangent_legacy':
                    base_columns['cf_tangent'] = columns['projected'] / (0.5 * row['U_inf'] ** 2)
            path = faces_dir / f'{row["family"]}__{row["case"]}__{name}.csv'
            with path.open('w') as stream:
                writer = csv.writer(stream)
                writer.writerow(['face', 'x', 'y', 'nx_fluid', 'ny_fluid', 'area', 's', 'side_weight',
                                 'cf_parallel', 'cf_tangent'])
                for j in range(len(patch['areas'])):
                    writer.writerow([patch['ids'][j], *patch['centers'][j][:2], *patch['normals'][j][:2],
                                     patch['areas'][j], base_columns['s'][j], base_columns['side_weight'][j],
                                     base_columns['cf_parallel'][j], base_columns['cf_tangent'][j]])
        print('evaluated', row['family'], row['case'], flush=True)
    keys = list(records[0])
    with (output / 'sensors.csv').open('w') as stream:
        writer = csv.DictWriter(stream, fieldnames=keys)
        writer.writeheader()
        writer.writerows(records)
    atomic_json(output / 'frames.json', frames)
    unique = {m['path']: m for m in manifest_all}
    atomic_json(output / 'evaluate_inputs.json', sorted(unique.values(), key=lambda m: m['path']))
    return records


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('stage', choices=('inventory', 'distributions', 'evaluate'))
    parser.add_argument('--inputs', type=Path, default=HERE / 'results/cf_margin_20261208/inputs')
    parser.add_argument('--output', type=Path, default=HERE / 'results/cf_margin_20261208/c01')
    parser.add_argument('--grid', type=Path, default=HERE / 'cf_margin_grid.json')
    args = parser.parse_args()
    rows = inventory(args.inputs)
    atomic_json(args.output / 'inventory.json', rows)
    if args.stage == 'inventory':
        for r in rows:
            print(f"{r['family']:20} {r['case']:36} a={r['aoa_deg']:<5} {r['model']:32} {r['mesh']:32} "
                  f"{r['source_label']:26} {r['role']}")
    elif args.stage == 'distributions':
        for r in stage_distributions(args.inputs, args.output, rows):
            print(f"{r['case']:34} {r['aoa_deg']:<5} {r['source_label'][:13]:13} {r['patch']:4} "
                  + ' '.join(f"{k}={r[k]:+.5f}" for k in ('p1', 'p5', 'p10', 'p25', 'p50', 'aft_mean_s0.90_0.97')))
    else:
        grid = json.loads(args.grid.read_text())
        records = stage_evaluate(args.inputs, args.output, rows, grid)
        atomic_json(args.output / 'run.json', {
            'grid': grid, 'grid_sha256': hashlib.sha256(args.grid.read_bytes()).hexdigest(),
            'script_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            'sensor_sha256': hashlib.sha256((HERE / 'cf_margin_sensor.py').read_bytes()).hexdigest(),
            'records': len(records), 'no_cfd': True})
        print(len(records), 'records')


if __name__ == '__main__':
    main()
