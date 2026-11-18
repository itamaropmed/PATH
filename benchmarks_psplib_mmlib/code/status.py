"""PATH_Benchmarks status: every (set, method, seed) with progress and the current mean % above reference.
usage: python status.py            (all sets)      python status.py j60    (one set)
cell = instances done/total  [mean % above ref at 50k on the finished instances]  (* = running, ✓ = done)"""
import os, sys, json, csv, glob
ROOT = os.path.expanduser("~/PATH_Benchmarks")
SETS = ["j30", "mmlib50", "j60", "mmlib100", "j90", "j120", "mmlibplus"]
NINST = dict(j30=480, j60=480, j90=480, j120=600, mmlib50=540, mmlib100=540, mmlibplus=3240)
METHODS = ["path", "hartmann", "cpsat", "sa", "gnn", "human"]
sel = sys.argv[1:] or SETS

ref = {}
p = f"{ROOT}/ref/j30_opt.csv"
if os.path.exists(p):
    ref["j30"] = {r["name"]: int(r["opt"]) for r in csv.DictReader(open(p)) if r["status"] == "OPTIMAL"}
mp = {"MMLIB50": "mmlib50", "MMLIB100": "mmlib100", "MMLIB+": "mmlibplus"}
for r in csv.DictReader(open(f"{ROOT}/ref/mmlib_bks.csv")):
    ref.setdefault(mp[r["set"]], {})[r["file"].rsplit(".", 1)[0]] = int(r["ub"])
try:
    running = {tuple(x) for x in json.load(open(f"{ROOT}/logs/queue_state.json"))["running"]}
except Exception:
    running = set()

print(f"{'set':10s} {'method':9s} " + " ".join(f"{'seed ' + str(s):>22s}" for s in range(5)))
for s in sel:
    for m in METHODS:
        cells = []
        for sd in range(5):
            f = f"{ROOT}/runs/{s}/{m}_s{sd}.jsonl"
            if not os.path.exists(f):
                cells.append(f"{'-':>22s}"); continue
            n, dv, err = 0, [], 0
            for l in open(f):
                j = json.loads(l)
                if "error" in j:
                    err += 1; continue
                n += 1
                rv = j.get("lb0") if s in ("j60", "j90", "j120") else ref.get(s, {}).get(j["name"])
                ms = j.get("ms_50000")
                if rv and ms is not None:
                    dv.append(100.0 * (ms - rv) / rv)
            mark = "✓" if os.path.exists(f[:-6] + ".done") else ("*" if (s, m, sd) in running else " ")
            mean = f"{sum(dv) / len(dv):6.2f}%" if dv else "   n/a "
            cells.append(f"{n:4d}/{NINST[s]:<4d} {mean}{mark}{'E' + str(err) if err else ''}".rjust(22))
        print(f"{s:10s} {m:9s} " + " ".join(cells))
q = open(f"{ROOT}/logs/queue.log").read().strip().split("\n")[-3:]
print("\nqueue:", *q, sep="\n  ")
