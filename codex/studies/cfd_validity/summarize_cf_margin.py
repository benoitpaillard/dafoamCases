#!/usr/bin/env python3
"""Tables and one figure for the Cf-margin / H report, from C01 and H01 outputs."""
import argparse
import csv
import json
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

HERE = Path(__file__).resolve().parent
CANDIDATE = 'threshold_tangent_c0.001_w0.0003'
BLUE, ORANGE, INK, MUTED, GRID = '#257de0', '#f47230', '#191919', '#666666', '#e3e3e3'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=HERE / 'results/cf_margin_20261208')
    parser.add_argument('--figure', type=Path, default=HERE / 'figures/cf_margin_h_20261208.png')
    args = parser.parse_args()
    inventory = json.loads((args.root / 'c01/inventory.json').read_text())
    sensors = {}
    with (args.root / 'c01/sensors.csv').open() as stream:
        for r in csv.DictReader(stream):
            sensors[(r['family'], r['case'], r['patch'], r['config'])] = r
    shape = {(s['family'], s['case']): s for s in json.loads((args.root / 'h01/summary.json').read_text())['states']}

    def series(geometry, mesh, scheme):
        rows = [r for r in inventory if r['geometry'].startswith(geometry) and mesh in r['mesh']
                and r['scheme'].startswith(scheme)]
        return sorted(rows, key=lambda r: float(r['aoa_deg']))

    lines = ['| Géométrie | Maillage | Schéma | α | CL | Label source | Témoin | S_Cf | Zone 0,70–0,97 | Zone ≥ 0,97 | '
             'Transition | H aval (0,90–0,97) | Stations H résolues |',
             '|---|---|---|---:|---:|---|---:|---:|---:|---:|---:|---:|---:|']
    for geometry, mesh, scheme in (('NLR', '+1', 'luv'), ('NLR', '+1', 'lust'), ('NLR', '+1', 'cubic'),
                                   ('NLR', '+2', 'luv'), ('codex', '+1', 'linear')):
        for r in series(geometry, mesh, scheme):
            key = (r['family'], r['case'], 'main')
            cand, wit = sensors[key + (CANDIDATE,)], sensors[key + ('witness',)]
            h = shape[(r['family'], r['case'])]['patches']['main']
            converged = r['source_label'].startswith(('converged', 'residual'))
            aft = h['aft_H_varying_mean'] if converged and h['aft_H_varying_mean'] else None
            lines.append(
                f"| {r['geometry'][:7]} | {mesh} | {r['scheme'][:13]} | {float(r['aoa_deg']):g} | {r['CL']:.3f} | "
                f"{r['source_label'][:13]} | {float(wit['S']):.4f} | {float(cand['S']):.4f} | "
                f"{float(cand['zone_aft']):.4f} | {float(cand['zone_te']):.4f} | "
                f"{float(cand['transition_fraction']):.3f} | {'%.2f' % aft if aft else '—'} | "
                f"{h['resolved']}/{h['stations']} |")
    (args.root / 'report_table_main.md').write_text('\n'.join(lines) + '\n')

    plt.rcParams.update({'font.size': 9, 'axes.edgecolor': MUTED, 'axes.labelcolor': INK,
                         'xtick.color': MUTED, 'ytick.color': MUTED, 'axes.spines.top': False,
                         'axes.spines.right': False})
    fig, axes = plt.subplots(1, 3, figsize=(12.5, 3.9))
    for ax in axes:
        ax.grid(True, color=GRID, linewidth=0.6)
        ax.set_axisbelow(True)

    ax = axes[0]
    rows = series('NLR', '+1', 'luv')
    alpha = np.array([float(r['aoa_deg']) for r in rows])
    attached = np.array([r['source_label'] == 'converged' for r in rows])
    for config, color, name in (('witness', BLUE, 'capteur actuel'), (CANDIDATE, ORANGE, 'S_Cf (seuil 1e-3)')):
        value = np.array([float(sensors[(r['family'], r['case'], 'main', config)]['S']) for r in rows])
        ax.plot(alpha, value, color=color, linewidth=2, zorder=2)
        ax.scatter(alpha[attached], value[attached], s=42, color=color, edgecolor='white', linewidth=1.2,
                   zorder=3, label=name)
        ax.scatter(alpha[~attached], value[~attached], s=42, facecolor='white', edgecolor=color,
                   linewidth=1.6, zorder=3)
        at = int(np.nonzero(attached)[0][-1])
        ax.annotate(name, (alpha[at], value[at]), xytext=(-6, 9 if config != 'witness' else 7),
                    textcoords='offset points', ha='right', color=INK, fontsize=8.5)
    ax.scatter([], [], s=42, facecolor='white', edgecolor=MUTED, linewidth=1.6, label='état non convergé')
    ax.set_xlabel('incidence α (°)')
    ax.set_ylabel('capteur, élément principal')
    ax.set_title('NLR7301, Mantle +1, linearUpwindV', loc='left', color=INK, fontsize=10)
    ax.legend(frameon=False, loc='upper left', fontsize=8)

    ax = axes[1]
    for geometry, mesh, scheme, marker, name in (('NLR', '+1', 'luv', 'o', 'NLR7301 +1'),
                                                 ('NLR', '+2', 'luv', 's', 'NLR7301 +2'),
                                                 ('codex', '+1', 'linear', 'D', 'codex +1')):
        rows = [r for r in series(geometry, mesh, scheme) if r['source_label'].startswith(('converged', 'residual'))]
        alpha = [float(r['aoa_deg']) for r in rows]
        value = [shape[(r['family'], r['case'])]['patches']['main']['aft_H_varying_mean'] for r in rows]
        ax.plot(alpha, value, color=BLUE, linewidth=2, zorder=2)
        ax.scatter(alpha, value, s=42, marker=marker, color=BLUE, edgecolor='white', linewidth=1.2, zorder=3,
                   label=name)
        ax.annotate(name, (alpha[-1], value[-1]), xytext=(5, 4 if mesh == '+1' else -11),
                    textcoords='offset points', color=INK, fontsize=8.5)
    ax.set_xlim(right=15)
    ax.set_xlabel('incidence α (°)')
    ax.set_ylabel('H moyen, extrados principal, s = 0,90–0,97')
    ax.set_title('Facteur de forme aval, états convergés', loc='left', color=INK, fontsize=10)
    ax.legend(frameon=False, loc='upper left', fontsize=8)

    ax = axes[2]
    for geometry, mesh, scheme, color, name in (('NLR', '+1', 'luv', BLUE, 'NLR7301 +1'),
                                                ('codex', '+1', 'linear', ORANGE, 'codex +1')):
        cf, hval = [], []
        for r in series(geometry, mesh, scheme):
            if not r['source_label'].startswith(('converged', 'residual')):
                continue
            path = args.root / 'h01/stations' / f"{r['family']}__{r['case']}__main.csv"
            with path.open() as stream:
                for row in csv.DictReader(stream):
                    if row['status'] == 'resolved' and float(row['s']) > 0.3:
                        cf.append(float(row['cf_tangent']))
                        hval.append(float(row['H_varying']))
        ax.scatter(np.array(cf) * 1e3, hval, s=9, color=color, alpha=0.55, linewidth=0, label=name)
    ax.axvline(1.0, color=MUTED, linewidth=1, linestyle=(0, (4, 3)))
    ax.annotate('seuil S_Cf', (1.0, 3.25), xytext=(4, 0), textcoords='offset points', color=MUTED, fontsize=8.5)
    ax.set_xlabel('Cf tangentiel local (×10⁻³)')
    ax.set_ylabel('H local (U_I variable)')
    ax.set_title('Stations résolues, s > 0,3, états convergés', loc='left', color=INK, fontsize=10)
    ax.legend(frameon=False, loc='upper right', fontsize=8, markerscale=2)
    fig.tight_layout()
    args.figure.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(args.figure, dpi=150)
    print(args.figure)


if __name__ == '__main__':
    main()
