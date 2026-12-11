#!/usr/bin/env python3
# Adjoint vs central FD for one derivative-totals file whose legs include base, base_repeat,
# main10 (+-3, +-1.5 mm) and aoa (+-0.2 deg). Usage: pilot_compare_single.py derivative.json
import json, math, sys
print('LEGACY DIAGNOSTIC: noise-only labels omit truncation and Taylor checks. '
      'Use reclassify_stall_derivatives.py for qualification evidence.', file=sys.stderr)
t=json.load(open(sys.argv[1])); T=t["totals"]
L={l["label"]:l for l in t["legs"]}
print("labels",list(L))
def R(lbl,f):
    v=L[lbl]["responses"][f]; return float(v[0] if isinstance(v,list) else v)
def g(f,grp,i): return float(T[f][grp][0][i])
fs=[f for f in ["high_lift.aero_post.CL","high_lift.aero_post.mainSeparation","high_lift.aero_post.flapSeparation"] if f in T]
print("totals keys",list(T))
uR={f:abs(R("base_repeat",f)-R("base",f))/math.sqrt(2) for f in fs}
print("base CL %.6f repeat %.6f"%(R("base","high_lift.aero_post.CL"),R("base_repeat","high_lift.aero_post.CL")))
print("u_R",{f.split(".")[-1]:"%.2e"%u for f,u in uR.items()})
cases=[("mainShape",10,"main10_p3mm","main10_m3mm",0.003),("mainShape",10,"main10_p1p5mm","main10_m1p5mm",0.0015),("patchV",0,"aoa_p0p2","aoa_m0p2",0.2)]
for f in fs:
    print("==",f)
    for grp,i,p,m,h in cases:
        if p not in L: continue
        D=(R(p,f)-R(m,f))/(2*h); ga=g(f,grp,i); uD=math.sqrt(2)*uR[f]/(2*h)
        e=abs(ga-D)/abs(D)
        st="verified" if e+2*uD/abs(D)<=0.05 else ("FAIL" if e-2*uD/abs(D)>0.05 else "inconclusive")
        if abs(ga)*2*h < 10*math.sqrt(2)*uR[f]: st+=" (weak signal)"
        print("  %-14s h=%-7g adj=% .5e FD=% .5e rel=%6.1f%%  k*u_D/|D|=%6.1f%%  %s"%(grp+"[%d]"%i,h,ga,D,100*e,100*2*uD/abs(D),st))
