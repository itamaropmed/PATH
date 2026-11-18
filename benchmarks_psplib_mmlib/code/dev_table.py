"""Development-split comparison table: all methods, single-mode group (J30/J60/J90/J120) and multi-mode group
(MMLIB50/100/+), per budget. Cell = mean % above reference (J30 optimum, J60-120 CPM bound, MMLIB BKS)."""
import os, json, glob, csv
import numpy as np
ROOT = os.path.expanduser("~/PATH_Benchmarks")
SM, MM = ["j30", "j60", "j90", "j120"], ["mmlib50", "mmlib100", "mmlibplus"]
R = {"j30": {r["name"]: int(r["opt"]) for r in csv.DictReader(open(f"{ROOT}/ref/j30_opt.csv")) if r["status"] == "OPTIMAL"}}
mp = {"MMLIB50": "mmlib50", "MMLIB100": "mmlib100", "MMLIB+": "mmlibplus"}
for r in csv.DictReader(open(f"{ROOT}/ref/mmlib_bks.csv")):
    R.setdefault(mp[r["set"]], {})[r["file"].rsplit(".", 1)[0]] = int(r["ub"])


def cell(tag, s, m, B):
    vals, inf = {}, 0
    for p in glob.glob(f"{ROOT}/runs_dev/{tag}/{s}_{m}_s*.jsonl"):
        for l in open(p):
            j = json.loads(l)
            if "error" in j or j.get("infeasible"):
                continue
            ref = j.get("lb0") if s in ("j60", "j90", "j120") else R.get(s, {}).get(j["name"])
            v = j.get(f"ms_{B}")
            if v is None:
                inf += 1; continue
            vals.setdefault(j["name"], []).append(100.0 * (v - ref) / ref)
    return (float(np.mean([np.mean(v) for v in vals.values()])) if vals else float("nan")), inf


def group_mean(tag, m, grp, B):
    return float(np.nanmean([cell(tag, s, m, B)[0] for s in (SM if grp == "sm" else MM)]))


ROWS = [("PATH (chosen)", None, "path"), ("Hartmann GA", "h_best", "hartmann"), ("SA (B&L)", "all", "sa"),
        ("CP-SAT warm", "all", "cpsat"), ("GNN", "all", "gnn"), ("Priority rules", "all", "human")]

if __name__ == "__main__":
    for grp, sets in (("sm", SM), ("mm", MM)):
        print(f"\n== {'single mode' if grp == 'sm' else 'multi mode'} (dev split) — % above reference ==")
        print(f"{'method':18s} " + " ".join(f"{s:>9s}{B // 1000:>3d}k" for s in sets for B in (1000, 5000, 50000)))
        for lab, tag, m in ROWS:
            if m == "path":
                for t in sorted(os.path.basename(d) for d in glob.glob(f"{ROOT}/runs_dev/{'ps' if grp == 'sm' else 'p_'}*")):
                    cs = [cell(t, s, "path", B)[0] for s in sets for B in (1000, 5000, 50000)]
                    print(f"{'PATH ' + t:18s} " + " ".join(f"{c:13.2f}" for c in cs))
                continue
            t = tag if not (tag == "h_best" and grp == "sm") else "all"
            cs = [cell(t, s, m, B) for s in sets for B in (1000, 5000, 50000)]
            print(f"{lab:18s} " + " ".join(f"{c[0]:9.2f}{('/' + str(c[1]) + 'x') if c[1] else '':>4s}" for c in cs))
        print("(n/kx = k runs without a feasible schedule)")
