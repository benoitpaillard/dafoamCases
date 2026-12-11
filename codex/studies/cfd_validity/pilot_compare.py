#!/usr/bin/env python3
# Adjoint (pilot_totals/derivative.json -> totals.json) vs central FD (pilot_fdA/B -> fdA.json, fdB.json), in the cwd.
# Noise u_R from cold base vs warm base_repeat; k = 2; acceptance per studies/adaptive_topology/derivatives_design.json.
import json, math, sys
print('LEGACY DIAGNOSTIC: noise-only labels omit truncation and Taylor checks. '
      'Use reclassify_stall_derivatives.py for qualification evidence.', file=sys.stderr)
t=json.load(open("totals.json")); T=t["totals"]
L={l["label"]:l for f in ("fdA.json","fdB.json") for l in json.load(open(f))["legs"]}
base=t["legs"][0]["responses"]
def R(lbl,f):
    v=L[lbl]["responses"][f]; return float(v[0] if isinstance(v,list) else v)
def g(f,grp,i): return float(T[f][grp][0][i])
fs=["high_lift.aero_post.CL","stall_margin.value","high_lift.aero_post.mainSeparation","high_lift.aero_post.flapSeparation"]
uR={f:abs(R("base_repeat",f)-float(base[f][0]))/math.sqrt(2) for f in fs}
print("u_R",{f.split(".")[-1]:"%.2e"%u for f,u in uR.items()})
cases=[("mainShape",10,"main10_p3mm","main10_m3mm",0.003),("mainShape",10,"main10_p1p5mm","main10_m1p5mm",0.0015),
       ("patchV",0,"aoa_p0p2","aoa_m0p2",0.2),("flapRotation",0,"flaprot_p0p25","flaprot_m0p25",0.25)]
for f in fs:
    print("==",f)
    for grp,i,p,m,h in cases:
        D=(R(p,f)-R(m,f))/(2*h); ga=g(f,grp,i); uD=math.sqrt(2)*uR[f]/(2*h)
        sig=abs(ga)*2*h >= 10*math.sqrt(2)*uR[f]
        e=abs(ga-D)/abs(D)
        st="verified" if e+2*uD/abs(D)<=0.05 else ("FAIL" if e-2*uD/abs(D)>0.05 else "inconclusive")
        if not sig: st="no signal"
        print("  %-14s h=%-7g adj=% .5e FD=% .5e rel=%6.1f%%  k*u_D/|D|=%6.1f%%  %s"%(grp+"[%d]"%i,h,ga,D,100*e,100*2*uD/abs(D),st))
