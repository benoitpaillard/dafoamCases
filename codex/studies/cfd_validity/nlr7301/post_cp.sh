#!/usr/bin/env bash
# Inside the image: (re)extract wall Cp for finished NLR7301 cases that lack cp.json (the first queue
# sampled without -fields '(p)', so p was not loaded). Same dictionary and parser as quick_nlr.sh.
set +u; source /home/dafoamuser/dafoam/loadDAFoam.sh >/dev/null 2>&1
for d in /root_study/cases_nlr/*/; do
    [[ -f "$d/result.json" && ! -f "$d/cp.json" && -f "$d/system/cpSample" ]] || continue
    ( cd "$d" && postProcess -dict system/cpSample -latestTime -fields '(p)' > logs/cpSample.log 2>&1 && python3 - <<'PY'
import glob, json
out = {}
for name in ("main", "flap"):
    f = sorted(glob.glob(f"postProcessing/cp/*/p_{name}.raw") + glob.glob(f"postProcessing/cp/*/{name}/p.raw")
               + glob.glob(f"postProcessing/cp/*/{name}.raw"))[-1]
    rows = [list(map(float, l.split())) for l in open(f) if l.strip() and not l.startswith("#")]
    out[name] = [{"x": r[0], "y": r[1], "Cp": r[3] / (0.5 * 50.0 ** 2)} for r in rows]
    out[name + "_file"] = f
json.dump(out, open("cp.json", "w"))
PY
    ) && echo "cp ok $d" || echo "cp FAILED $d"
done
