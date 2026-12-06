#!/usr/bin/env python3
# CL/separation roughness: rms residual about a cubic fit over the main10 and AOA sweeps.
# Usage: pilot_roughness.py derivative.json [more.json ...]  (first occurrence of a label wins)
import json, sys, numpy as np
MAIN=[("main10_m3mm",-3),("main10_m1p5mm",-1.5),("main10_m0p75mm",-.75),("main10_m0p375mm",-.375),("base",0),("main10_p0p375mm",.375),("main10_p0p75mm",.75),("main10_p1p5mm",1.5),("main10_p3mm",3)]
AOA=[("aoa_m0p2",-.2),("aoa_m0p1",-.1),("aoa_m0p05",-.05),("base",0),("aoa_p0p05",.05),("aoa_p0p1",.1),("aoa_p0p2",.2)]
L={}
for f in sys.argv[1:]:
    for l in json.load(open(f))["legs"]:
        if not l.get("analysis_error"): L.setdefault(l["label"],l)
def v(l,k):
    x=l["responses"][k]; return float(x[0] if isinstance(x,list) else x)
for name,pts in (("main10[mm]",MAIN),("aoa[deg]",AOA)):
    pts=[p for p in pts if p[0] in L]
    if len(pts)<5: print(name,"incomplete",len(pts)); continue
    x=np.array([p[1] for p in pts])
    for k in ("CL","mainSeparation","flapSeparation"):
        y=np.array([v(L[p[0]],"high_lift.aero_post."+k) for p in pts]); r=y-np.polyval(np.polyfit(x,y,3),x)
        s=np.diff(y)/np.diff(x)
        print("%-10s %-15s rms(resid cubic)=%.2e  max=%.2e  span=%.2e  secants=%s"%(name,k,np.sqrt((r**2).mean()),abs(r).max(),np.ptp(y)," ".join("%.4g"%q for q in s)))
