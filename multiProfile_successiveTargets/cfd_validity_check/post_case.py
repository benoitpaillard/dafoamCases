"""Wall analysis of a reconstructed simpleFoam case: force split, reversed wall shear, Cp, y+."""
import glob
import gzip
import os
import re
import sys

import numpy as np

case = sys.argv[1]
os.chdir(case)
tdir = sorted(
    [d for d in os.listdir(".") if re.fullmatch(r"[0-9.]+", d) and d != "0"], key=float
)[-1]
q = 0.5 * 25.0
AREF = 0.2


def patch_block(fname, patch):
    t = gzip.open(fname, "rt").read()
    i = t.index("boundaryField")
    m = re.search(r"\b%s\s*\{" % patch, t[i:])
    return t[i + m.end():]


def patch_vectors(fname, patch):
    blk = patch_block(fname, patch)
    m2 = re.search(r"value\s+nonuniform List<vector>\s*(\d+)\s*\(", blk)
    n = int(m2.group(1))
    body = blk[m2.end():]
    vals = re.findall(r"\(([-+0-9.eE]+) ([-+0-9.eE]+) ([-+0-9.eE]+)\)", body)
    return np.array(vals[:n], float)


def patch_scalars(fname, patch):
    blk = patch_block(fname, patch)
    m2 = re.search(r"value\s+nonuniform List<scalar>\s*(\d+)\s*\(", blk)
    n = int(m2.group(1))
    body = blk[m2.end():]
    return np.array(body[: body.index(")")].split()[:n], float)


def patch_p(patch):
    b = open("constant/polyMesh/boundary").read()
    m = re.search(r"\b%s\s*\{(.*?)\}" % patch, b, re.S)
    n = int(re.search(r"nFaces\s+(\d+)", m.group(1)).group(1))
    st = int(re.search(r"startFace\s+(\d+)", m.group(1)).group(1))
    o = gzip.open("constant/polyMesh/owner.gz", "rt").read()
    mo = re.search(r"\n(\d+)\s*\n\(", o)
    own = np.array(o[mo.end(): o.rindex(")")].split(), int)
    pt = gzip.open(tdir + "/p.gz", "rt").read()
    mp = re.search(r"internalField\s+nonuniform List<scalar>\s*(\d+)\s*\(", pt)
    pv = np.array(pt[mp.end(): pt.index(")", mp.end())].split(), float)
    return pv[own[st: st + n]]


print("cas %s, temps %s" % (case, tdir))
for p in ("forces0", "forces1"):
    f = glob.glob("postProcessing/%s/0/force.dat" % p)[0]
    row = np.loadtxt(f, comments="#")[-1]
    tot, pre, vis = row[1:4], row[4:7], row[7:10]
    print(
        "%s  CDx total %.4f = pression %.4f + frottement %.4f | CLy total %.4f"
        % (p, tot[0] / (q * AREF), pre[0] / (q * AREF), vis[0] / (q * AREF), tot[1] / (q * AREF))
    )

for patch in ("profile0", "profile1"):
    C = patch_vectors(tdir + "/C.gz", patch)
    W = patch_vectors(tdir + "/wallShearStress.gz", patch)
    P = patch_p(patch)
    Y = patch_scalars(tdir + "/yPlus.gz", patch)
    le = C[np.argmin(C[:, 0])]
    te = C[np.argmax(C[:, 0])]
    ch = te - le
    c = np.linalg.norm(ch[:2])
    e = ch / c
    s = (C - le) @ e / c
    d = (C - le)[:, 1] * e[0] - (C - le)[:, 0] * e[1]
    # OpenFOAM wallShearStress points upstream where the flow is attached.
    wt = W @ e
    print(
        "\n%s  corde %.3f m, %d faces, Cp min %.2f, Cp max %.2f, y+ moyen %.1f (min %.1f max %.1f)"
        % (patch, c, len(C), P.min() / q, P.max() / q, Y.mean(), Y.min(), Y.max())
    )
    print("  x/c      extrados: faces  %inverse  Cp  |  intrados: faces  %inverse  Cp")
    for lo in np.arange(0, 1, 0.1):
        m = (s >= lo) & (s < lo + 0.1)
        if m.sum() < 2:
            continue
        dm = np.median(d[m])
        up = m & (d >= dm)
        dn = m & (d < dm)
        print(
            "  %.1f-%.1f   %5d   %5.0f   %7.2f   |   %5d   %5.0f   %7.2f"
            % (lo, lo + 0.1, up.sum(), 100 * (wt[up] > 0).mean(), P[up].mean() / q,
               dn.sum(), 100 * (wt[dn] > 0).mean(), P[dn].mean() / q)
        )
