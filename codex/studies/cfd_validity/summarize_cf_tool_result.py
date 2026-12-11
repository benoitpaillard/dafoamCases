#!/usr/bin/env python3
"""Polars of the baseline and of the optimized shape on Mantle +1 and +2: table and figure."""
import argparse
import json
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt  # noqa: E402

HERE = Path(__file__).resolve().parent
PREFIX = 'high_lift.aero_post.'
BLUE, ORANGE, INK, MUTED, GRID = '#257de0', '#f47230', '#191919', '#666666', '#e3e3e3'


def value(leg, name):
    v = leg['responses'].get(PREFIX + name, leg['values'].get(PREFIX + name))
    while isinstance(v, list):
        v = v[0]
    return float(v)


def legs(directory, converged_stops=None):
    rows = []
    for path in sorted(Path(directory).glob('*/derivative.json')):
        record = json.loads((path.parent / 'record.json').read_text())
        stops = len(record.get('residual_stops', []))
        for index, leg in enumerate(json.loads(path.read_text())['legs']):
            if leg.get('analysis_error'):
                continue
            rows.append({'aoa': float(leg['values']['patchV'][1]), 'CL': value(leg, 'CL'),
                         'main': value(leg, 'mainCfMargin'), 'flap': value(leg, 'flapCfMargin'),
                         'main_reversed': value(leg, 'mainSeparation'), 'flap_reversed': value(leg, 'flapSeparation'),
                         'residual_stop': index < stops})
    return sorted(rows, key=lambda r: r['aoa'])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=HERE / 'results/cf_margin_20261208/chain')
    parser.add_argument('--figure', type=Path, default=HERE / 'figures/cf_tool_polars_20261209.png')
    args = parser.parse_args()
    best = json.loads((args.root / 'best_final.json').read_text())['best']
    cases = {
        ('+1', 'baseline'): (legs(args.root / 'remote/polar/results'), 10.5),
        ('+1', 'optimized'): (legs(args.root / 'optpolar_interim/results'), 11.370008342818144),
        ('+2', 'baseline'): (legs(args.root / 'plus2/base/results'), 10.5),
        ('+2', 'optimized'): (legs(args.root / 'plus2/opt/results'), best['aoa_deg']),
    }
    summary = {}
    lines = ['| Maillage | Forme | α | CL | Cf principal | Cf volet | Cisaillement inversé principal | '
             'Cisaillement inversé volet | Arrêt résiduel |', '|---|---|---:|---:|---:|---:|---:|---:|---|']
    for (mesh, shape), (rows, design) in cases.items():
        usable = [r for r in rows if r['residual_stop']]
        peak = max(usable, key=lambda r: r['CL'])
        at_design = min(rows, key=lambda r: abs(r['aoa'] - design))
        summary[f'{mesh} {shape}'] = {'design_aoa': design, 'CL_design': at_design['CL'], 'aoa_design_point': at_design['aoa'],
                                      'CLmax': peak['CL'], 'aoa_CLmax': peak['aoa'], 'margin_deg': peak['aoa'] - at_design['aoa'],
                                      'main_at_design': at_design['main'], 'flap_at_design': at_design['flap'],
                                      'flap_reversed_at_design': at_design['flap_reversed']}
        for r in rows:
            lines.append(f"| {mesh} | {shape} | {r['aoa']:.2f} | {r['CL']:.4f} | {r['main']:.4f} | {r['flap']:.4f} | "
                         f"{r['main_reversed']:.4f} | {r['flap_reversed']:.4f} | {'oui' if r['residual_stop'] else 'non (plafond)'} |")
    (args.root / 'tool_polars_table.md').write_text('\n'.join(lines) + '\n')
    (args.root / 'tool_polars_summary.json').write_text(json.dumps(summary, indent=1) + '\n')

    plt.rcParams.update({'font.size': 9, 'axes.edgecolor': MUTED, 'axes.labelcolor': INK, 'xtick.color': MUTED,
                         'ytick.color': MUTED, 'axes.spines.top': False, 'axes.spines.right': False})
    fig, axes = plt.subplots(1, 2, figsize=(10.5, 4.0), sharey=True)
    for ax, mesh in zip(axes, ('+1', '+2')):
        ax.grid(True, color=GRID, linewidth=0.6)
        ax.set_axisbelow(True)
        for shape, color, name in (('baseline', BLUE, 'référence'), ('optimized', ORANGE, 'forme optimisée')):
            rows, design = cases[(mesh, shape)]
            good = [r for r in rows if r['residual_stop']]
            ax.plot([r['aoa'] for r in good], [r['CL'] for r in good], color=color, linewidth=2, zorder=2)
            ax.scatter([r['aoa'] for r in good], [r['CL'] for r in good], s=30, color=color, edgecolor='white',
                       linewidth=1.0, zorder=3, label=name)
            bad = [r for r in rows if not r['residual_stop']]
            ax.scatter([r['aoa'] for r in bad], [r['CL'] for r in bad], s=30, facecolor='white', edgecolor=color,
                       linewidth=1.5, zorder=3)
            point = min(rows, key=lambda r: abs(r['aoa'] - design))
            ax.scatter([point['aoa']], [point['CL']], s=150, facecolor='none', edgecolor=INK, linewidth=1.2, zorder=4)
            ax.annotate(name, (good[0]['aoa'], good[0]['CL']), xytext=(0, 8), textcoords='offset points',
                        color=INK, fontsize=8.5, ha='left')
        ax.scatter([], [], s=150, facecolor='none', edgecolor=INK, linewidth=1.2, label='point de dessin')
        if mesh == '+2':
            ax.scatter([], [], s=30, facecolor='white', edgecolor=MUTED, linewidth=1.5, label='non convergé')
        ax.set_xlabel('incidence α (°)')
        ax.set_title(f'Mantle {mesh}', loc='left', color=INK, fontsize=10)
    axes[0].set_ylabel('CL')
    # One legend under both panels: it cannot collide with the curves.
    handles, labels = axes[1].get_legend_handles_labels()
    fig.legend(handles, labels, frameon=False, loc='lower center', ncol=4, fontsize=8.5)
    fig.tight_layout(rect=(0, 0.07, 1, 1))
    args.figure.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(args.figure, dpi=150)
    print(json.dumps(summary, indent=1))


if __name__ == '__main__':
    main()
