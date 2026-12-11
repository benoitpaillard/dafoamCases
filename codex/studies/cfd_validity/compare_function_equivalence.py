#!/usr/bin/env python3
"""C02 gate: compare frozen-field function values; no CFD.

Checks, all with the pre-registered tolerance max(1e-8, 1e-6*abs(reference)):

  1. old image vs new image, historical options, every function
  2. 1 rank vs 8 ranks
  3. original library vs ADR library
  4. new C++ cfMargin variants vs the offline reference sensor
  5. cfMargin with zero threshold and legacy smoothing vs the witness
  6. frozen evaluation vs the scalar recorded by the primal (information)

A scalar equality does not establish equality of derivatives.
"""
import argparse
import importlib.util
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent


def load(name):
    spec = importlib.util.spec_from_file_location(name, HERE / (name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


offline = load('cf_margin_offline')
sensor = load('cf_margin_sensor')

OFFLINE_OPTIONS = {
    'pilot': dict(direction_mode='geometricTangent'),
    'freestream': dict(direction_mode='parallelToFlow'),
    'window': dict(direction_mode='geometricTangent', chordwise_mask='smoothWindow',
                   window_start=0.10, window_width=0.02),
    'windowend': dict(direction_mode='geometricTangent', chordwise_mask='smoothWindow',
                      window_start=0.10, window_width=0.02, window_end=0.97),
}
STATE_FAMILY = {'a10': 'codex_capture_a10', 'a10p5': 'codex_capture_a10p5'}


def tolerance(reference):
    return max(1e-8, 1e-6 * abs(reference))


def check(rows, kind, label, value, reference):
    error = abs(value - reference)
    rows.append({'check': kind, 'item': label, 'value': value, 'reference': reference,
                 'absolute_error': error, 'tolerance': tolerance(reference),
                 'pass': bool(error <= tolerance(reference))})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--results', type=Path, required=True, help='copied results/ directory of the job')
    parser.add_argument('--inputs', type=Path, default=HERE / 'results/cf_margin_20261208/inputs')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    data = {}
    for role in ('old', 'new'):
        for path in sorted((args.results / role).glob('*.json')):
            state, label, ranks = path.stem.split('__')
            data[(role, state, label, ranks)] = json.loads(path.read_text())
    inventory = {r['family']: r for r in offline.inventory(args.inputs)}
    rows, information = [], []
    for state, family in STATE_FAMILY.items():
        row = inventory[family]
        patches, _ = offline.wall_state(args.inputs, row)
        old = data[('old', state, 'legacy', 'r8')]['values']
        new = data[('new', state, 'legacy', 'r8')]['values']
        for name in old:
            check(rows, 'old_vs_new_legacy_r8', f'{state}:{name}', new[name]['original'], old[name]['original'])
        for (role, st, label, ranks), result in data.items():
            if st != state:
                continue
            for name, value in result['values'].items():
                check(rows, 'original_vs_ADR', f'{role}:{state}:{label}:{ranks}:{name}',
                      value['ADR'], value['original'])
            if ranks == 'r1' and (role, st, label, 'r8') in data:
                other = data[(role, st, label, 'r8')]['values']
                for name, value in result['values'].items():
                    check(rows, 'r1_vs_r8', f'{role}:{state}:{label}:{name}',
                          value['original'], other[name]['original'])
        for label, options in OFFLINE_OPTIONS.items():
            result = data[('new', state, label, 'r8')]
            cf = result['cf_margin_options']
            for patch in ('main', 'flap'):
                reference, _, _, _ = sensor.evaluate(
                    patches[patch]['tau_body'], patches[patch]['centers'], patches[patch]['normals'],
                    patches[patch]['areas'], row['aoa_deg'], measure_mode='cfMargin',
                    cf_threshold=cf['threshold'], cf_width=cf['width'],
                    cf_reference_pressure=cf['reference_pressure_solver'], **options)
                check(rows, 'cpp_vs_offline', f'{state}:{label}:{patch}CfMargin',
                      result['values'][patch + 'CfMargin']['original'], reference)
        limit = data[('new', state, 'limit', 'r8')]['values']
        for patch in ('main', 'flap'):
            check(rows, 'zero_threshold_limit_vs_witness', f'{state}:{patch}',
                  limit[patch + 'CfMargin']['original'], limit[patch + 'Separation']['original'])
        recorded = row['witness_dafoam']
        for patch in ('main', 'flap'):
            value = new[patch + 'Separation']['original']
            information.append({'item': f'{state}:{patch}Separation frozen vs recorded by the primal',
                                'frozen': value, 'recorded': recorded[patch],
                                'absolute_error': abs(value - recorded[patch]),
                                'tolerance': tolerance(recorded[patch])})
    summary = {}
    for r in rows:
        entry = summary.setdefault(r['check'], {'count': 0, 'failed': 0, 'max_absolute_error': 0.0})
        entry['count'] += 1
        entry['failed'] += not r['pass']
        entry['max_absolute_error'] = max(entry['max_absolute_error'], r['absolute_error'])
    report = {'tolerance': 'max(1e-8, 1e-6*abs(reference))', 'summary': summary,
              'gate_pass': all(r['pass'] for r in rows), 'information': information,
              'failures': [r for r in rows if not r['pass']], 'rows': rows,
              'scope': 'scalar values on two frozen states; derivatives are not certified by this comparison'}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps({k: report[k] for k in ('summary', 'gate_pass', 'information')}, indent=2))
    for r in report['failures'][:20]:
        print('FAIL', r)


if __name__ == '__main__':
    main()
