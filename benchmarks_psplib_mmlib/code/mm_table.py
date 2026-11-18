"""MMLIB dev-split comparison: runs_dev/<tag>/<set>_<method>_s*.jsonl, % above official BKS."""
import os, json, glob, csv, sys
import numpy as np
ROOT = os.path.expanduser("~/PATH_Benchmarks")
tag = sys.argv[1]
SETS = ["mmlib50", "mmlib100"]
BS = ["1000", "5000", "50000", "t1", "t10"]
mp = {"MMLIB50": "mmlib50", "MMLIB100": "mmlib100", "MMLIB+": "mmlibplus"}
R = {}
for r in csv.DictReader(open(f"{ROOT}/ref/mmlib_bks.csv")):
    R.setdefault(mp[r["set"]], {})[r["file"].rsplit(".", 1)[0]] = int(r["ub"])
print(f"{'method':9s} " + " ".join(f"{s[5:]:>4s}:{B:<6s}" for s in SETS for B in BS))
for m in ("hartmann", "cpsat", "chuffed"):
    cs = []
    for s in SETS:
        d = {}
        for p in glob.glob(f"{ROOT}/runs_dev/{tag}/{s}_{m}_s*.jsonl"):
            for l in open(p):
                j = json.loads(l)
                if "error" in j or j.get("infeasible"):
                    continue
                for B in BS:
                    v = j.get(f"ms_{B}")
                    if v is not None:
                        d.setdefault(B, {}).setdefault(j["name"], []).append(100.0 * (v - R[s][j["name"]]) / R[s][j["name"]])
        for B in BS:
            x = d.get(B, {})
            cs.append(f"{np.mean([np.mean(v) for v in x.values()]):11.2f}" if x else f"{'-':>11s}")
    print(f"{m:9s} " + " ".join(cs))
