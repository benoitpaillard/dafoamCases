#!/usr/bin/env python3
"""H01: offline boundary-layer integral quantities from saved fields; no CFD.

For every suction-side wall face of each element, cell-centre values met by
the wall normal are used as the raw profile (no refinement by interpolation:
a finer interpolation would not repair an under-resolved mesh). The edge is
found independently of any Cf threshold, from the inviscid velocity
reconstructed with Bernoulli (Griffin, Fu & Moin 2021):

    U_I(n)^2 = 2 (P0_ref - p(n)) - v_n(n)^2     (kinematic, incompressible)

with P0_ref the largest total pressure along the normal. delta is the first
height where u_t/U_I >= 0.99. Two estimates are reported:

    classic : constant U_e = u_t(delta)
    varying : U_I(n) inside the integrals

Ambiguous edge, non-positive theta, edge-sensitive integrals, a normal that
meets another wall or a wake merged with the layer give `unresolved`, never
a forced value. Incompressible states only. Snapshots, not time averages.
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
from scipy.spatial import cKDTree

HERE = Path(__file__).resolve().parent


def load(name):
    spec = importlib.util.spec_from_file_location(name, HERE / (name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


audit = load('audit_stall_fields')
sensor = load('cf_margin_sensor')
offline = load('cf_margin_offline')

EDGE_LEVELS = (0.98, 0.99, 0.995)
RAY_LENGTH = 0.5          # m, chord is 1 m in every collected state
MIN_CELLS = 8
EDGE_SPREAD_LIMIT = 0.10  # relative spread of H over EDGE_LEVELS


def label_list(data):
    text = audit.ascii_body(data)
    match = re.search(r'(\d+)\s*\(', text)
    values = np.array(text[match.end():text.rindex(')')].split(), dtype=np.int64)
    if len(values) != int(match.group(1)):
        raise ValueError('label list count mismatch')
    return values


def internal_field(data, components):
    text = audit.foam_body(data).decode('ascii')
    match = re.search(r'internalField\s+nonuniform\s+List<\w+>\s*(\d+)\s*\(', text)
    if not match:
        raise ValueError('internal field is not a nonuniform list')
    count = int(match.group(1))
    end = text.index('boundaryField')
    body = text[match.end():end].replace('(', ' ').replace(')', ' ').replace(';', ' ')
    values = np.array(body.split(), dtype=float)
    if len(values) != count * components:
        raise ValueError('internal field count mismatch')
    return values.reshape(count, components) if components > 1 else values


def volume_mesh(case, instant, manifest):
    mesh = case / 'constant/polyMesh'
    points_dir = case / instant / 'polyMesh'
    if not ((points_dir / 'points').is_file() or (points_dir / 'points.gz').is_file()):
        points_dir = mesh
    text = audit.ascii_body(audit.read(points_dir / 'points', manifest))
    match = re.search(r'(\d+)\s*\(', text)
    points = np.array(text[match.end():].replace('(', ' ').replace(')', ' ').split(), dtype=float)
    points = points.reshape(-1, 3)
    if len(points) != int(match.group(1)):
        raise ValueError('point count mismatch')
    text = audit.ascii_body(audit.read(mesh / 'faces', manifest))
    match = re.search(r'(\d+)\s*\(', text)
    faces = re.findall(r'(\d+)\(([^()]*)\)', text[match.end():])
    if len(faces) != int(match.group(1)):
        raise ValueError('face count mismatch')
    centres = np.empty((len(faces), 3))
    sizes = np.array([int(n) for n, _ in faces])
    for n in np.unique(sizes):
        index = np.nonzero(sizes == n)[0]
        ids = np.array([faces[i][1].split() for i in index], dtype=np.int64)
        centres[index] = points[ids].mean(axis=1)
    owner = label_list(audit.read(mesh / 'owner', manifest))
    neighbour = label_list(audit.read(mesh / 'neighbour', manifest))
    cells = int(max(owner.max(), neighbour.max())) + 1
    total = np.zeros((cells, 3))
    count = np.zeros(cells)
    np.add.at(total, owner, centres)
    np.add.at(count, owner, 1)
    np.add.at(total, neighbour, centres[:len(neighbour)])
    np.add.at(count, neighbour, 1)
    return total / count[:, None], owner


def profile(station, normal_in, tangent, tree, centres, velocity, pressure, other_tree, other_normals):
    """Raw cell-centre profile along the wall normal, truncated at another wall."""
    heights = np.concatenate(([0.0], np.geomspace(2e-6, RAY_LENGTH, 700)))
    points = station[None, :2] + heights[:, None] * normal_in[None, :2]
    limit = len(heights)
    crossing = None
    if other_tree is not None:
        distance, nearest = other_tree.query(points)
        # Inside the other body, or within 1 mm of its surface.
        inside = np.einsum('ij,ij->i', points - other_tree.data[nearest], other_normals[nearest]) > 0
        hit = np.nonzero((distance < 1e-3) | (inside & (distance < 0.05)))[0]
        if len(hit):
            limit = int(hit[0])
            crossing = float(heights[limit])
    _, cells = tree.query(points[1:limit])
    _, first = np.unique(cells, return_index=True)
    cells = cells[np.sort(first)]
    offset = centres[cells][:, :2] - station[None, :2]
    n = offset @ normal_in[:2]
    lateral = np.abs(offset @ tangent[:2])
    keep = n > 0
    order = np.argsort(n[keep])
    cells, n, lateral = cells[keep][order], n[keep][order], lateral[keep][order]
    u = velocity[cells] @ tangent
    v = velocity[cells] @ normal_in
    return {'n': n, 'u_t': u, 'v_n': v, 'p': pressure[cells], 'lateral': lateral, 'crossing': crossing}


def integrals(n, u, reference, delta):
    """Trapezoid integrals from the wall (no slip) to delta."""
    inside = n < delta
    grid = np.concatenate(([0.0], n[inside], [delta]))
    ratio = np.concatenate(([0.0], u[inside] / reference[inside], [np.interp(delta, n, u / reference)]))
    dstar = np.trapezoid(1.0 - ratio, grid)
    theta = np.trapezoid(ratio * (1.0 - ratio), grid)
    return float(dstar), float(theta)


def analyse(prof, q_inf):
    n, u, v, p = prof['n'], prof['u_t'], prof['v_n'], prof['p']
    out = {'status': 'unresolved', 'cells_on_normal': int(len(n))}
    if len(n) < MIN_CELLS:
        return dict(out, reason='too few cells on the normal before another wall or the ray end')
    total = p + 0.5 * (u * u + v * v)
    reference = float(total.max())
    inviscid_sq = 2.0 * (reference - p) - v * v
    if (inviscid_sq <= 0).any():
        return dict(out, reason='non-positive reconstructed inviscid velocity')
    inviscid = np.sqrt(inviscid_sq)
    ratio = u / inviscid
    out.update(P0_ref_over_q=reference / q_inf, y_first=float(n[0]))
    candidates = {}
    for level in EDGE_LEVELS:
        above = np.nonzero(ratio >= level)[0]
        if not len(above) or above[0] == 0:
            candidates[level] = None
            continue
        j = int(above[0])
        delta = float(np.interp(level, ratio[j - 1:j + 1], n[j - 1:j + 1]))
        u_edge = float(np.interp(delta, n, u))
        ds_c, th_c = integrals(n, u, np.full_like(n, u_edge), delta)
        ds_v, th_v = integrals(n, u, inviscid, delta)
        candidates[level] = {'delta': delta, 'U_e': u_edge, 'cells_in_delta': j,
                             'dstar_classic': ds_c, 'theta_classic': th_c,
                             'dstar_varying': ds_v, 'theta_varying': th_v}
    out['candidates'] = {str(k): v for k, v in candidates.items()}
    main = candidates[0.99]
    if main is None:
        return dict(out, reason='no edge: u_t/U_I never reaches 0.99 on the usable normal')
    out.update({k: main[k] for k in main})
    if prof['crossing'] is not None and main['delta'] > 0.8 * prof['crossing']:
        return dict(out, reason='edge too close to another wall')
    if main['delta'] > 0.8 * n[-1]:
        return dict(out, reason='edge at the end of the usable normal')
    if main['cells_in_delta'] < MIN_CELLS:
        return dict(out, reason=f'under-resolved: {main["cells_in_delta"]} cells inside delta')
    if main['theta_classic'] <= 0 or main['theta_varying'] <= 0:
        return dict(out, reason='non-positive momentum thickness')
    inside = n < main['delta']
    # A velocity excess followed by a deficit inside delta means a wake or
    # jet merged with the wall layer: the edge velocity is then ambiguous.
    running = np.maximum.accumulate(ratio[inside])
    if (running - ratio[inside]).max() > 0.05:
        return dict(out, reason='non-monotonic layer (merged wake or jet): ambiguous edge')
    beyond = ratio[n > main['delta']]
    out['wake_above_edge'] = bool(len(beyond) and beyond.min() < 0.95)
    out['H_classic_unchecked'] = main['dstar_classic'] / main['theta_classic']
    out['H_varying_unchecked'] = main['dstar_varying'] / main['theta_varying']
    shapes = [c['dstar_varying'] / c['theta_varying'] for c in candidates.values()
              if c is not None and c['theta_varying'] > 0]
    if len(shapes) < len(EDGE_LEVELS):
        return dict(out, reason='edge not found at every tested level')
    spread = (max(shapes) - min(shapes)) / out['H_varying_unchecked']
    out['H_edge_spread'] = spread
    if spread > EDGE_SPREAD_LIMIT:
        return dict(out, reason='integrals not stabilised with respect to the edge level')
    out.update(status='resolved', reason='', H_classic=out['H_classic_unchecked'],
               H_varying=out['H_varying_unchecked'])
    return out


FIELDS = ('status', 'reason', 'cells_on_normal', 'cells_in_delta', 'y_first', 'delta', 'U_e',
          'P0_ref_over_q', 'dstar_classic', 'theta_classic', 'H_classic', 'dstar_varying',
          'theta_varying', 'H_varying', 'H_classic_unchecked', 'H_varying_unchecked',
          'H_edge_spread', 'wake_above_edge')


def process(inputs, output, row):
    case = inputs / row['path']
    manifest = []
    centres, owner = volume_mesh(case, row['time'], manifest)
    velocity = internal_field(audit.read(case / row['time'] / 'U', manifest), 3)
    pressure = internal_field(audit.read(case / row['time'] / 'p', manifest), 1)
    if len(velocity) != len(centres) or len(pressure) != len(centres):
        raise ValueError('field and mesh sizes differ')
    patches, wall_manifest = offline.wall_state(inputs, row)
    manifest.extend(wall_manifest)
    near = np.nonzero((np.abs(centres[:, 0] - 0.6) < 1.6) & (np.abs(centres[:, 1]) < 1.2))[0]
    tree = cKDTree(centres[near][:, :2])
    velocity, pressure, centres = velocity[near], pressure[near], centres[near]
    q_inf = 0.5 * row['U_inf'] ** 2
    span = sensor.directions(row['aoa_deg'])[2]
    name = f'{row["family"]}__{row["case"]}'
    summary = {}
    saved_profiles = {}
    for patch_name, patch in patches.items():
        other = [p for k, p in patches.items() if k != patch_name][0]
        other_tree = cKDTree(other['centers'][:, :2])
        _, _, col, _ = sensor.evaluate(
            patch['tau_body'], patch['centers'], patch['normals'], patch['areas'], row['aoa_deg'],
            measure_mode='cfMargin', direction_mode='geometricTangent', cf_threshold=0.0,
            cf_width=1.0, cf_reference_pressure=q_inf)
        stations = np.nonzero((col['side_weight'] > 0.5) & (col['s'] > 0.03) & (col['s'] < 0.995))[0]
        stations = stations[np.argsort(col['s'][stations])]
        targets = {t: stations[np.argmin(np.abs(col['s'][stations] - t))]
                   for t in (0.3, 0.5, 0.7, 0.8, 0.9, 0.95, 0.98)}
        rows = []
        for j in stations:
            normal_in = -patch['normals'][j]
            tangent = np.cross(normal_in, span)
            prof = profile(patch['centers'][j], normal_in, tangent, tree, centres, velocity, pressure,
                           other_tree, other['normals'][:, :2])
            result = analyse(prof, q_inf)
            rows.append({'face': int(patch['ids'][j]), 's': float(col['s'][j]),
                         'x': float(patch['centers'][j][0]), 'y': float(patch['centers'][j][1]),
                         'cf_tangent': float(col['cf'][j]), 'max_lateral_offset': float(prof['lateral'].max(initial=0.0)),
                         **{k: result.get(k, '') for k in FIELDS}})
            for target, index in targets.items():
                if index == j:
                    key = f'{patch_name}_s{target:g}'
                    saved_profiles[key + '_n'] = prof['n']
                    saved_profiles[key + '_u_t'] = prof['u_t']
                    saved_profiles[key + '_v_n'] = prof['v_n']
                    saved_profiles[key + '_p'] = prof['p']
        path = output / 'stations' / f'{name}__{patch_name}.csv'
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open('w') as stream:
            writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
        resolved = [r for r in rows if r['status'] == 'resolved']
        reasons = {}
        for r in rows:
            if r['status'] != 'resolved':
                key = r['reason'].split(':')[0]
                reasons[key] = reasons.get(key, 0) + 1
        aft = [r for r in resolved if 0.90 <= r['s'] < 0.97]
        summary[patch_name] = {
            'stations': len(rows), 'resolved': len(resolved), 'unresolved_reasons': reasons,
            'aft_s0.90_0.97_resolved': len(aft),
            'aft_H_varying_mean': float(np.mean([r['H_varying'] for r in aft])) if aft else None,
            'aft_H_classic_mean': float(np.mean([r['H_classic'] for r in aft])) if aft else None,
            'H_varying_max': max((r['H_varying'] for r in resolved), default=None),
            's_at_H_varying_max': max(resolved, key=lambda r: r['H_varying'])['s'] if resolved else None}
    (output / 'profiles').mkdir(parents=True, exist_ok=True)
    np.savez_compressed(output / 'profiles' / (name + '.npz'), **saved_profiles)
    return {'family': row['family'], 'case': row['case'], 'aoa_deg': row['aoa_deg'],
            'model': row['model'], 'mesh': row['mesh'], 'scheme': row['scheme'],
            'source_label': row['source_label'], 'role': row['role'], 'CL': row['CL'],
            'time': row['time'], 'snapshot': True, 'patches': summary,
            'inputs': manifest}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--inputs', type=Path, default=HERE / 'results/cf_margin_20261208/inputs')
    parser.add_argument('--output', type=Path, default=HERE / 'results/cf_margin_20261208/h01')
    parser.add_argument('--only', help='substring filter on the case path')
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    results = []
    for row in offline.inventory(args.inputs):
        if args.only and args.only not in row['family'] + '/' + row['case']:
            continue
        try:
            results.append(process(args.inputs, args.output, row))
        except (ValueError, OSError, IndexError) as error:
            results.append({'family': row['family'], 'case': row['case'], 'aoa_deg': row['aoa_deg'],
                            'status': 'unresolved_state', 'reason': str(error)})
        last = results[-1]
        print(last['family'], last['case'], last.get('reason') or {
            k: (v['resolved'], v['stations'], v['aft_H_varying_mean']) for k, v in last['patches'].items()},
            flush=True)
        offline.atomic_json(args.output / 'summary.json', {
            'script_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            'edge_levels': EDGE_LEVELS, 'ray_length_m': RAY_LENGTH, 'min_cells': MIN_CELLS,
            'edge_spread_limit': EDGE_SPREAD_LIMIT, 'no_cfd': True, 'states': results})


if __name__ == '__main__':
    main()
