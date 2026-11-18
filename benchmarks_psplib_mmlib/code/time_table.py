"""Equal-time protocol table (test split): mean % above reference per method at each time budget."""
import os, json, glob, csv, sys
import numpy as np
ROOT = os.path.expanduser("~/PATH_Benchmarks")
SETS = sys.argv[1].split(",") if len(sys.argv) > 1 else ["j30", "j60", "j90", "j120", "mmlib50", "mmlib100", "mmlibplus"]
TB = sys.argv[2].split(",") if len(sys.argv) > 2 else ["t1", "t5"]
R = {"j30": {r["name"]: int(r["opt"]) for r in csv.DictReader(open(f"{ROOT}/ref/j30_opt.csv")) if r["status"] == "OPTIMAL"}}
mp = {"MMLIB50": "mmlib50", "MMLIB100": "mmlib100", "MMLIB+": "mmlibplus"}
for r in csv.DictReader(open(f"{ROOT}/ref/mmlib_bks.csv")):
    R.setdefault(mp[r["set"]], {})[r["file"].rsplit(".", 1)[0]] = int(r["ub"])
for s in SETS:
    names = set()
    data = {}
    for p in glob.glob(f"{ROOT}/runs/{s}/*_time_s*.jsonl"):
        m = os.path.basename(p).split("_time_s")[0]
        for l in open(p):
            j = json.loads(l)
            if "error" in j or j.get("infeasible"):
                continue
            names.add(j["name"])
            ref = j.get("lb0") if s in ("j60", "j90", "j120") else R.get(s, {}).get(j["name"])
            for B in TB:
                v = j.get(f"ms_{B}")
                data.setdefault((m, B), {}).setdefault(j["name"], []).append(None if v is None else 100.0 * (v - ref) / ref)
    dev = set(sorted(names)[::20])
    print(f"\n{s} (test split, equal time on one core)")
    for m in ["path", "hartmann", "sa", "cpsat", "chuffed", "gnn"]:
        cells = []
        for B in TB:
            d = data.get((m, B), {})
            v = [np.mean(x) for n, x in d.items() if n not in dev and all(y is not None for y in x)]
            inf = sum(1 for n, x in d.items() if n not in dev and any(y is None for y in x))
            t = [np.mean(x) for n, x in d.items() if n not in dev and all(y is not None for y in x)]
            cells.append(f"{np.mean(v):7.2f}" + (f" ({inf} infeas)" if inf else "") if v else "    n/a")
        print(f"  {m:9s} " + "  ".join(f"{B}: {c}" for B, c in zip(TB, cells)))
