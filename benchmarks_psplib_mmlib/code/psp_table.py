"""PSPLIB dev-split comparison of runs_dev/psp_* tags: mean % above reference per set and budget."""
import os, json, glob, csv
import numpy as np
ROOT = os.path.expanduser("~/PATH_Benchmarks")
SETS = ["j30", "j60", "j90", "j120"]
BS = ["1000", "5000", "50000", "t1", "t10"]
OPT = {r["name"]: int(r["opt"]) for r in csv.DictReader(open(f"{ROOT}/ref/j30_opt.csv")) if r["status"] == "OPTIMAL"}
rows = {}
for p in glob.glob(f"{ROOT}/runs_dev/psp_*/*.jsonl"):
    tag = p.split("/")[-2][4:]
    s, m, sd = os.path.basename(p)[:-6].rsplit("_", 2)
    for l in open(p):
        j = json.loads(l)
        if "error" in j:
            continue
        ref = OPT.get(j["name"]) if s == "j30" else j.get("lb0")
        for B in BS:
            v = j.get(f"ms_{B}")
            if v is not None and ref:
                rows.setdefault((tag, m, s, B), {}).setdefault(j["name"], []).append(100.0 * (v - ref) / ref)
keys = sorted({(t, m) for t, m, _, _ in rows})
print(f"{'config':10s} {'method':9s} " + " ".join(f"{s:>5s}:{B:<5s}" for s in SETS for B in BS))
for t, m in keys:
    cs = []
    for s in SETS:
        for B in BS:
            d = rows.get((t, m, s, B), {})
            cs.append(f"{np.mean([np.mean(v) for v in d.values()]):11.2f}" if d else f"{'-':>11s}")
    print(f"{t:10s} {m:9s} " + " ".join(cs))
