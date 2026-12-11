#!/usr/bin/env python3
"""Reclassify archived pilots using the repository numerical derivative policy.

Numerical agreement is reported separately from full experiment eligibility.
No absent return-path/noise/initialization evidence is invented. Raw files and
the frozen T07 contract remain unchanged.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'post'))
from topology.derivatives import classify_component  # noqa: E402

RESPONSES = ('high_lift.aero_post.CL', 'high_lift.aero_post.CD',
             'high_lift.aero_post.mainSeparation', 'high_lift.aero_post.flapSeparation',
             'stall_margin.value')
GROUPS = {
    'pilot_1e-8': ['pilot_totals', 'pilot_fdA', 'pilot_fdB'],
    'c2_c4_a10': ['pilot_c2_tol1e10_a10', 'pilot_c4_steps_a10'],
    'c2_c4_a9': ['pilot_c2_tol1e10_a9', 'pilot_c4_steps_a9'],
}
IDENTITY_KEYS = ('FFD/twoElementFFD.xyz', 'cad/main.dat', 'cad/flap.dat',
                 'system/fvSchemes', 'system/fvSolution', 'constant/turbulenceProperties',
                 'constant/transportProperties', 'post/dafoam_context.py')


def scalar(leg, name):
    value = leg.get('responses', {}).get(name, leg.get('values', {}).get(name))
    if isinstance(value, list) and len(value) == 1:
        value = value[0]
    if not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f'nonfinite or missing scalar {name}')
    return float(value)


def increment(report, leg):
    """Use actually applied physical values, not just requested labels."""
    nonzero = []
    for group, base in report['base_design_variables'].items():
        value = leg['values'][group]  # full physical patchV=[speed, angle], not driver subset
        if len(value) != len(base):
            raise ValueError(f'physical DV width mismatch: {group}')
        for i, (a, b) in enumerate(zip(value, base)):
            if a != b:
                nonzero.append((group, i, float(a - b)))
    return nonzero


def half_ladder(levels):
    for a, b in zip(levels, levels[1:]):
        if not math.isclose(b['h'], 2 * a['h'], rel_tol=1e-10, abs_tol=1e-14):
            raise ValueError('missing halving level; cannot apply h/h2 truncation estimate')
    return levels


def classify_group(name, names, reports, cases, contract):
    available = [n for n in names if n in reports]
    missing = sorted(set(names) - set(available))
    if missing:
        return {'group': name, 'status': 'missing_inputs', 'missing': missing, 'rows': []}
    for key in IDENTITY_KEYS:
        hashes = [cases[n]['identity'].get(key) for n in available]
        if None in hashes or len(set(hashes)) != 1:
            raise ValueError(f'{name}: incompatible or unknown identity {key}')
    for key in ('AOA0', 'U0', 'flow_model', 'flow_solver', 'mpi_ranks',
                'idwarp_use_rotations', 'primalMinResTol', 'stall_probe_enabled'):
        values = [reports[n]['constants'].get(key) for n in available]
        if any(v != values[0] for v in values):
            raise ValueError(f'{name}: incompatible constants {key}')
    if any(reports[n]['base_design_variables'] != reports[available[0]]['base_design_variables']
           for n in available):
        raise ValueError(f'{name}: incompatible base design')
    prior = {r['name']: r.get('noise_prior') for r in contract['responses']}
    rows = []
    for anchor in available:
        report = reports[anchor]
        if not report.get('totals'):
            continue
        if report.get('totals_driver_scaling') is not False:
            raise ValueError('totals must be explicitly unscaled')
        base = report['legs'][-1]
        if base.get('analysis_error') or increment(report, base):
            raise ValueError(f'{anchor}: adjoint is not at an accepted base leg')
        # Source nearest to this adjoint wins for duplicate coordinates; all
        # available base values enter the measured range. No response recentering.
        legs = {}
        for src in [anchor] + [n for n in available if n != anchor]:
            for leg in reports[src]['legs']:
                if leg.get('analysis_error'):
                    continue
                delta = increment(reports[src], leg)
                if len(delta) == 1:
                    group, i, h = delta[0]
                    legs.setdefault((group, i, round(h, 12)), (src, leg))
        directions = sorted({(g, i) for g, i, h in legs})
        for response in RESPONSES:
            if response not in report['totals']:
                continue
            samples = []
            for src in available:
                for leg in reports[src]['legs']:
                    if not leg.get('analysis_error') and not increment(reports[src], leg):
                        try:
                            samples.append({'source': src, 'label': leg['label'],
                                            'value': scalar(leg, response)})
                        except ValueError:
                            pass
            if len(samples) < 2:
                rows.append({'response': response, 'anchor': anchor, 'status': 'noise_unavailable'})
                continue
            measured = max(s['value'] for s in samples) - min(s['value'] for s in samples)
            for group, i in directions:
                matrix = report['totals'][response].get(group)
                if matrix is None:
                    continue
                # patchV has only physical component 1 (AOA) in the driver totals.
                col = 0 if group == 'patchV' and i == 1 else i
                slope = float(matrix[0][col])
                levels, origins = [], []
                for h in sorted({abs(h) for g, j, h in legs if (g, j) == (group, i)}):
                    item = {'h': h, 'plus': None, 'minus': None}
                    for sign, key in ((1, 'plus'), (-1, 'minus')):
                        pair = legs.get((group, i, round(sign * h, 12)))
                        if pair:
                            src, leg = pair
                            try:
                                item[key] = scalar(leg, response)
                                origins.append({'h': sign*h, 'source': src, 'label': leg['label']})
                            except ValueError:
                                pass
                    levels.append(item)
                half_ladder(levels)
                item = {'response': response, 'anchor': anchor, 'direction': f'{group}[{i}]',
                        'base_value': scalar(base, response), 'noise_samples': samples,
                        'measured_base_range': measured, 'prior': prior.get(response),
                        'sources': origins, 'contract_eligibility': 'incomplete',
                        'eligibility_reasons': [
                            'Historical pilot paths are sequential warm legs, not the frozen T07 independent-start experiment.',
                            'Required independent return-path noise set is not available in these reports.',
                            'T07 reference is compressible snappy; these are incompressible Mantle diagnostics.',
                        ]}
                for mode, noise in [('retained_prior', max(measured, prior.get(response) or 0.0)),
                                    ('measured_only_diagnostic', measured)]:
                    if noise <= 0:
                        item[mode] = {'status': 'noise_unresolved', 'reason': 'zero observed range is not zero uncertainty'}
                        continue
                    item[mode] = classify_component(levels, slope, item['base_value'], noise,
                        contract['acceptance']['coverage_factor_k'],
                        contract['acceptance']['relative_error_ceiling'],
                        contract['acceptance']['relative_error_target'], False)
                rows.append(item)
    return {'group': name, 'status': 'diagnostic_reclassified', 'rows': rows,
            'aoa_deg': reports[available[0]]['constants']['AOA0'],
            'source_code_hashes': {n: cases[n]['identity']['runScript.py'] for n in available},
            'source_change_review': 'C4 adds extra output totals only; original pilot adjoint adds rename guard. '
                                    'These differences are retained, not treated as identical source snapshots.'}


def run(evidence, output):
    manifest = json.loads((evidence / 'manifest.json').read_text())
    for f in manifest['files']:
        p = evidence / f['path']
        if hashlib.sha256(p.read_bytes()).hexdigest() != f['sha256']:
            raise ValueError('changed evidence: ' + f['path'])
    reports = {c['case']: json.loads((evidence / c['case'] / 'derivative.json').read_text())
               for c in manifest['cases']}
    cases = {c['case']: c for c in manifest['cases']}
    contract_path = ROOT / 'studies/adaptive_topology/derivatives_design.json'
    contract = json.loads(contract_path.read_text())
    groups = [classify_group(n, ns, reports, cases, contract) for n, ns in GROUPS.items()]
    inventory = [{'case': n, 'legs': len(r['legs']), 'has_totals': bool(r.get('totals')),
                  'failed_legs': [l['label'] for l in r['legs'] if l.get('analysis_error')],
                  'grouped_for_fd': any(n in ns for ns in GROUPS.values())} for n, r in reports.items()]
    summary = {'schema_version': 1, 'scope': 'Numerical reclassification; no full derivative certification.',
               'contract_sha256': hashlib.sha256(contract_path.read_bytes()).hexdigest(),
               'evidence_manifest_sha256': hashlib.sha256((evidence / 'manifest.json').read_bytes()).hexdigest(),
               'groups': groups, 'inventory': inventory,
               'not_covered': ['flapShape', 'flapTranslation x/y', 'combined directions',
                               'other mainShape components', 'complete flapRotation halving ladder',
                               'future nominal/guard coupled scenario']}
    output.mkdir(parents=True, exist_ok=True)
    (output / 'reclassification.json').write_text(json.dumps(summary, indent=2, allow_nan=False) + '\n')
    lines = ['# Reclassification des pilotes — 8 décembre 2026', '',
             'Formules complètes bruit/troncature/Taylor. Les statuts ci-dessous sont **numériques**.',
             'La qualification complète reste **incomplète** : chemins/initiaux/répétitions T07 non reproduits.', '',
             '| Groupe | Adjoint | Réponse | Direction | Prior conservé | Bruit mesuré seul (diagnostic) |',
             '|---|---|---|---|---|---|']
    for group in groups:
        for row in group['rows']:
            if 'direction' not in row:
                continue
            lines.append('| ' + ' | '.join([group['group'], row['anchor'], row['response'].split('.')[-1],
                row['direction'], row['retained_prior']['status'], row['measured_only_diagnostic']['status']]) + ' |')
    lines += ['', '## Limites', '',
              '- Les données brutes ne sont ni recentrées ni réécrites.',
              '- Les deux adjoints C2/C4 sont évalués séparément sur la même échelle combinée.',
              '- La rotation a un seul pas ; les contrôles D1–D3 sont inventoriés sans nouvelle certification.',
              '- Les balayages R/S sans adjoint et les legs échouées restent dans l’inventaire.',
              '- Voir le JSON pour chaque niveau, la troncature, le Taylor, le bruit et les sources.', '']
    (output / 'RECLASSIFICATION.md').write_text('\n'.join(lines))
    print(json.dumps({'groups': len(groups), 'rows': sum(len(g['rows']) for g in groups),
                      'full_contract_verified': 0, 'output': str(output)}))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--evidence', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    a = parser.parse_args()
    run(a.evidence, a.output)
