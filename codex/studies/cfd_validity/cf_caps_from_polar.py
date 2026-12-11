#!/usr/bin/env python3
"""Cf-margin caps from the baseline calibration polar (no CFD, standard library only).

The main-element cap is the sensor value the baseline has `margin_deg` before
the incidence of its largest converged CL, on the same mesh and model. The
flap cannot be calibrated by an incidence polar (its sensor decreases with
incidence): it receives the same value, i.e. the same low-friction area
fraction is allowed on each element. Both are working values, to be judged
by the polar of the optimized shape.
"""
import argparse
import json
from pathlib import Path

PREFIX = 'high_lift.aero_post.'


def scalar(leg, name):
    value = leg.get('responses', {}).get(name, leg.get('values', {}).get(name))
    while isinstance(value, list) and len(value) == 1:
        value = value[0]
    return float(value)


def interpolate(points, x):
    """Linear interpolation on sorted (x, y); None outside the range."""
    for (x0, y0), (x1, y1) in zip(points, points[1:]):
        if x0 <= x <= x1:
            return y0 + (y1 - y0) * (x - x0) / (x1 - x0) if x1 > x0 else y0
    return None


def caps(rows, margin_deg):
    done = sorted((r for r in rows if r['status'] == 'completed'), key=lambda r: r['aoa_deg'])
    out = {'margin_deg': margin_deg, 'table': sorted(rows, key=lambda r: r['aoa_deg']), 'flags': []}
    if len(done) < 3:
        out['error'] = 'fewer than three converged incidences'
        return out
    peak = max(done, key=lambda r: r['CL'])
    failed_above = [r for r in rows if r['status'] != 'completed' and r['aoa_deg'] > peak['aoa_deg']]
    if peak is done[-1] and not failed_above:
        out['flags'].append('largest CL at the highest incidence run: CLmax not bracketed')
    if peak is done[0]:
        out['error'] = 'largest CL at the lowest incidence run: the polar does not reach the rising branch'
        return out
    target = peak['aoa_deg'] - margin_deg
    value = interpolate([(r['aoa_deg'], r['mainCfMargin']) for r in done], target)
    if value is None:
        out['error'] = f'target incidence {target:g} outside the converged range'
        return out
    if not 0.02 <= value <= 0.5:
        out['error'] = f'calibrated value {value:g} outside the plausible range [0.02, 0.5]'
        return out
    out.update(alpha_clmax_deg=peak['aoa_deg'], CLmax=peak['CL'], alpha_calibration_deg=target,
               caps={'main': value, 'flap': value},
               flap_rule='same low-friction area fraction as the main element (not calibrated by this polar)')
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--results', type=Path, required=True)
    parser.add_argument('--margin', type=float, default=0.5)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    rows = []
    for path in sorted(args.results.glob('*/record.json')):
        record = json.loads(path.read_text())
        row = {'job': record['job'], 'status': record['status'], 'problems': record.get('problems', [])}
        derivative = path.parent / 'derivative.json'
        if derivative.is_file():
            leg = json.loads(derivative.read_text())['legs'][0]
            row.update(aoa_deg=float(leg['values']['patchV'][1]), CL=scalar(leg, PREFIX + 'CL'),
                       mainCfMargin=scalar(leg, PREFIX + 'mainCfMargin'),
                       flapCfMargin=scalar(leg, PREFIX + 'flapCfMargin'),
                       mainSeparation=scalar(leg, PREFIX + 'mainSeparation'))
            rows.append(row)
    result = caps(rows, args.margin)
    args.output.write_text(json.dumps(result, indent=1) + '\n')
    print(json.dumps({k: result.get(k) for k in ('caps', 'alpha_clmax_deg', 'CLmax', 'flags', 'error')}))
    raise SystemExit(1 if 'error' in result else 0)


if __name__ == '__main__':
    main()
