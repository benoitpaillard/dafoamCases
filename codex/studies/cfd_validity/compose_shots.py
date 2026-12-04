#!/usr/bin/env python3
"""Assemble the ParaView renders into comparison sheets (snappy vs Mantle)."""

from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.image as mpimg  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.cm import ScalarMappable  # noqa: E402
from matplotlib.colors import Normalize  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402

here = Path(__file__).resolve().parent
shots, out = here / "results" / "shots", here / "results"
COLS = [("aft", "Vitesse, arrière du principal + volet"), ("aft_mesh", "Maillage, même cadrage"),
        ("main_wall", "Paroi extrados principal, x = 0,60 (2 cm)"),
        ("flap_wall", "Paroi extrados volet, 40 % corde (2 cm)")]
SHEETS = {
    "aref": ("Extrados à 14,82° — snappy et Mantle, domaine d'origine",
             [("yp_snappy_o0_aref", "snappy référence\nCL 3,395, convergé"),
              ("yp_mantle_aref", "Mantle\nCL 2,906, plafond 8000 it."),
              ("yp_snappy_p1_aref", "snappy +1\nCL 3,010, plafond 8000 it.")]),
    "a13": ("Extrados à 13° — snappy et Mantle, domaine d'origine",
            [("yp_snappy_o0_a13", "snappy référence\nCL 3,327, convergé"),
             ("yp_mantle_a13", "Mantle\nCL 3,129, convergé")]),
}

for tag, (title, rows) in SHEETS.items():
    fig, axes = plt.subplots(len(rows), len(COLS), figsize=(18, 2.75 * len(rows) + 1.3), squeeze=False)
    for i, (case, label) in enumerate(rows):
        for j, (view, ctitle) in enumerate(COLS):
            ax = axes[i, j]
            p = shots / f"{case}_{view}.png"
            if p.is_file():
                ax.imshow(mpimg.imread(p))
            ax.set_xticks([]); ax.set_yticks([])
            for sp in ax.spines.values():
                sp.set_color("#cccccc")
            if i == 0:
                ax.set_title(ctitle, fontsize=10, loc="left", color="#191919")
            if j == 0:
                ax.set_ylabel(label, fontsize=10, color="#191919")
    fig.suptitle(title, x=0.01, ha="left", fontsize=13, color="#191919")
    sm = ScalarMappable(norm=Normalize(0, 110), cmap="Blues_r")
    cax = fig.add_axes([0.25, 0.06, 0.3, 0.015])
    cb = fig.colorbar(sm, cax=cax, orientation="horizontal")
    cb.set_label("|U| (m/s) — foncé = lent", fontsize=9)
    fig.legend([Line2D([0], [0], color="#ed4547", lw=2.5)], ["limite d'écoulement inversé (U·U∞ = 0)"],
               loc="lower left", bbox_to_anchor=(0.6, 0.045), frameon=False, fontsize=9)
    fig.tight_layout(rect=(0, 0.1, 1, 0.95))
    path = out / f"extrados_{tag}.png"
    fig.savefig(path, dpi=110)
    plt.close(fig)
    print(path)
