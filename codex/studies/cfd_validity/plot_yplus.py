#!/usr/bin/env python3
"""Plot wall y+ (snappy vs Mantle) from results/yplus/yplus_<case>.csv."""

import csv
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib.colors import LinearSegmentedColormap, LogNorm  # noqa: E402

here = Path(__file__).resolve().parent
src = Path(sys.argv[1]) if len(sys.argv) > 1 else here / "results" / "yplus"
out = Path(sys.argv[2]) if len(sys.argv) > 2 else here / "results"
CAD = here.parents[1] / "handoff_20261009/restart/snappy_control_20261005/candidate/cad"
INK, INK2, GRID = "#191919", "#666666", "#e6e6e6"
SERIES = {  # fixed categorical order: blue, orange, aqua
    "snappy_o0": ("snappy référence (17 096 cell.)", "#257de0"),
    "mantle": ("Mantle (16 842 cell.)", "#f47230"),
    "snappy_p1": ("snappy +1 (49 297 cell.)", "#00b894"),
}
plt.rcParams.update({"font.size": 9, "axes.edgecolor": INK2, "axes.labelcolor": INK, "xtick.color": INK2,
                     "ytick.color": INK2, "axes.titlecolor": INK, "axes.grid": True, "grid.color": GRID,
                     "grid.linewidth": 0.6, "axes.spines.top": False, "axes.spines.right": False})


def load(name):
    p = src / f"yplus_{name}.csv"
    if not p.is_file():
        return None
    rows = list(csv.DictReader(open(p)))
    data = {}
    for patch in ("main", "flap"):
        pts = np.array([[float(r["x"]), float(r["y"]), float(r["yplus"])] for r in rows if r["patch"] == patch])
        # classify against the ordered CAD contour (TE -> upper -> LE -> lower -> TE)
        contour = np.loadtxt(CAD / f"{patch}.dat", skiprows=1)
        ile = int(np.argmin(contour[:, 0]))
        upper_first = contour[:ile, 1].mean() > contour[ile:, 1].mean()
        idx = np.argmin(((pts[:, None, :2] - contour[None, :, :]) ** 2).sum(-1), axis=1)
        upper = (idx < ile) if upper_first else (idx >= ile)
        le, te = contour[ile], 0.5 * (contour[0] + contour[-1])
        chord = te - le
        s = (pts[:, :2] - le) @ chord / (chord @ chord)
        data[patch] = {"xy": pts[:, :2], "yp": pts[:, 2], "s": s, "upper": upper}
    return data


def profiles(aoa_tag, cases, title):
    fig, axes = plt.subplots(2, 2, figsize=(11, 7), sharey=True)
    panels = [("main", True, "Principal, extrados"), ("main", False, "Principal, intrados"),
              ("flap", True, "Volet, extrados"), ("flap", False, "Volet, intrados")]
    drawn = False
    for ax, (patch, up, label) in zip(axes.flat, panels):
        ax.axhspan(30, 300, color="#f2f2f2", zorder=0, lw=0)
        for key, name in cases:
            d = load(name)
            if d is None:
                continue
            q = d[patch]
            m = q["upper"] == up
            order = np.argsort(q["s"][m])
            lab, col = SERIES[key]
            ax.plot(q["s"][m][order], q["yp"][m][order], color=col, lw=1.6, label=lab,
                    marker="o", ms=2.2, mec="white", mew=0.3)
            drawn = True
        ax.set_yscale("log")
        ax.set_title(label, loc="left", fontsize=10)
        ax.set_xlim(-0.02, 1.02)
        ax.set_xlabel("x / c de l'élément")
    axes[0, 0].set_ylabel("y+ (centre de la 1re cellule)")
    axes[1, 0].set_ylabel("y+ (centre de la 1re cellule)")
    axes[0, 0].text(0.99, 0.04, "zone grisée : 30 ≤ y+ ≤ 300", transform=axes[0, 0].transAxes,
                    ha="right", color=INK2, fontsize=8)
    if drawn:
        h, lab = axes[0, 0].get_legend_handles_labels()
        fig.legend(h, lab, loc="upper left", bbox_to_anchor=(0.01, 0.955), ncol=3, frameon=False)
    fig.suptitle(title, x=0.01, ha="left", fontsize=12, color=INK)
    fig.tight_layout(rect=(0, 0, 1, 0.91))
    p = out / f"yplus_profiles_{aoa_tag}.png"
    fig.savefig(p, dpi=150)
    plt.close(fig)
    return p


def maps(aoa_tag, cases, title):
    cmap = LinearSegmentedColormap.from_list("blue_seq", ["#cce3fd", "#6aabf1", "#257de0", "#1757ac", "#0e3d7e"])
    norm = LogNorm(vmin=2, vmax=400)
    avail = [(k, n) for k, n in cases if load(n) is not None]
    fig, axes = plt.subplots(len(avail), 2, figsize=(12, 2.9 * len(avail)), squeeze=False,
                             gridspec_kw={"width_ratios": [2.2, 1]})
    for row, (key, name) in enumerate(avail):
        d = load(name)
        for col, zoom in enumerate((False, True)):
            ax = axes[row, col]
            for patch in ("main", "flap"):
                q = d[patch]
                sc = ax.scatter(q["xy"][:, 0], q["xy"][:, 1], c=q["yp"], cmap=cmap, norm=norm, s=9 if zoom else 5,
                                linewidths=0)
            ax.set_aspect("equal")
            ax.grid(False)
            if zoom:
                ax.set_xlim(0.62, 0.92)
                ax.set_ylim(-0.16, 0.04)
                ax.set_title("fente et bord d'attaque du volet", loc="left", fontsize=9, color=INK2)
            else:
                ax.set_title(SERIES[key][0], loc="left", fontsize=10)
    cb = fig.colorbar(sc, ax=axes, shrink=0.8, pad=0.02)
    cb.set_label("y+ (échelle log)")
    fig.suptitle(title, x=0.01, ha="left", fontsize=12, color=INK)
    p = out / f"yplus_maps_{aoa_tag}.png"
    fig.savefig(p, dpi=150, bbox_inches="tight")
    plt.close(fig)
    return p


def stats(cases):
    lines = []
    for key, name in cases:
        d = load(name)
        if d is None:
            continue
        for patch in ("main", "flap"):
            y = d[patch]["yp"]
            lines.append(f"{name:16s} {patch:5s} n={len(y):4d} min={y.min():6.1f} med={np.median(y):6.1f} "
                         f"moy={y.mean():6.1f} p90={np.percentile(y, 90):6.1f} max={y.max():6.1f} "
                         f"<30: {100 * np.mean(y < 30):4.1f}%  >300: {100 * np.mean(y > 300):4.1f}%")
    return "\n".join(lines)


if __name__ == "__main__":
    out.mkdir(parents=True, exist_ok=True)
    aref = [("snappy_o0", "snappy_o0_aref"), ("mantle", "mantle_aref"), ("snappy_p1", "snappy_p1_aref")]
    a13 = [("snappy_o0", "snappy_o0_a13"), ("mantle", "mantle_a13")]
    print(profiles("aref", aref, "y+ pariétal à 14,82° — snappy et Mantle, domaine d'origine"))
    print(maps("aref", aref, "y+ pariétal à 14,82° (champs DAFoam convergés)"))
    print(profiles("a13", a13, "y+ pariétal à 13° — snappy et Mantle, domaine d'origine"))
    print(stats(aref + a13))
