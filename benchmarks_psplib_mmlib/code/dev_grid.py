"""Development-split experiments (every 20th instance of each set only).
usage: python dev_grid.py <tag> <cfg.json|-> <methods> <sets> <seeds> [budgets]
       python dev_grid.py score [tag-prefix]
Results in runs_dev/<tag>/<set>_<method>_s<seed>.jsonl. Score = mean % above reference (J30 optimum,
J60/90/120 CPM bound, MMLIB official BKS), averaged over seeds; and #instances at reference."""
import os, sys, json, glob, csv, subprocess
import numpy as np
ROOT = os.path.expanduser("~/PATH_Benchmarks")


def refs():
    R = {}
    R["j30"] = {r["name"]: int(r["opt"]) for r in csv.DictReader(open(f"{ROOT}/ref/j30_opt.csv")) if r["status"] == "OPTIMAL"}
    mp = {"MMLIB50": "mmlib50", "MMLIB100": "mmlib100", "MMLIB+": "mmlibplus"}
    for r in csv.DictReader(open(f"{ROOT}/ref/mmlib_bks.csv")):
        R.setdefault(mp[r["set"]], {})[r["file"].rsplit(".", 1)[0]] = int(r["ub"])
    return R


def score(prefix=""):
    R = refs()
    rows = {}
    for p in sorted(glob.glob(f"{ROOT}/runs_dev/{prefix}*/*.jsonl")):
        tag = p.split("/")[-2]
        s, m, sd = os.path.basename(p)[:-6].rsplit("_", 2)
        for l in open(p):
            j = json.loads(l)
            if "error" in j or j.get("infeasible"):
                continue
            ref = j.get("lb0") if s in ("j60", "j90", "j120") else R.get(s, {}).get(j["name"])
            for k, v in j.items():
                if k.startswith("ms_"):
                    B = k[3:]
                    d = rows.setdefault((tag, s, m, B), {})
                    d.setdefault(j["name"], []).append(None if v is None else 100.0 * (v - ref) / ref)
    print(f"{'tag':28s} {'set':9s} {'method':9s} {'B':>6s} {'n':>4s} {'dev%':>8s} {'at_ref':>6s} {'infeas':>6s}")
    for (tag, s, m, B), d in sorted(rows.items(), key=lambda x: (x[0][1], int(x[0][3]), x[0][2], x[0][0])):
        vals = [np.mean(v) for v in d.values() if all(x is not None for x in v)]
        inf = sum(1 for v in d.values() if any(x is None for x in v))
        at = sum(1 for v in d.values() if all(x is not None and x <= 1e-9 for x in v))
        print(f"{tag:28s} {s:9s} {m:9s} {B:>6s} {len(d):4d} {np.mean(vals) if vals else float('nan'):8.3f} {at:6d} {inf:6d}")


if __name__ == "__main__":
    if sys.argv[1] == "score":
        score(sys.argv[2] if len(sys.argv) > 2 else ""); sys.exit()
    tag, cfg, methods, sets, seeds = sys.argv[1:6]
    budgets = sys.argv[6] if len(sys.argv) > 6 else "1000,5000,50000"
    od = f"{ROOT}/runs_dev/{tag}"; os.makedirs(od, exist_ok=True)
    env = dict(os.environ, PB_SPLIT="dev", NPROC=os.environ.get("NPROC", "15"))
    if cfg != "-":
        env["PB_CFG"] = os.path.abspath(cfg)
    for s in sets.split(","):
        for m in methods.split(","):
            for sd in range(int(seeds)):
                subprocess.run([sys.executable, "run_bench.py", s, m, str(sd), f"{od}/{s}_{m}_s{sd}.jsonl", budgets],
                               cwd=f"{ROOT}/code", env=env, check=False)
    print("done", tag)
