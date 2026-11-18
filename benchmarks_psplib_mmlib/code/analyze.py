"""PATH_Benchmarks analysis: tables + convergence curves from runs/<set>/<method>_s<seed>.jsonl.
Scoring
  J30            % above the optimum (ref/j30_opt.csv, CP-SAT-proven optima only)
  J60/J90/J120   % above the critical-path lower bound (Kolisch-Hartmann standard)
  MMLIB*         % above the official MMLIB v2.1 best-known UB (ref/mmlib_bks.csv)
Cells: mean over seeds of the set average (sd over seeds), % of instances at the reference, % feasible.
Averages use instances where the method found a feasible schedule; feasibility is reported separately.
Splits: 'all' and 'test' (every 20th instance by sorted name removed = dev split of the earlier studies).
Head to head: paired Wilcoxon on per-instance seed means, PATH vs each method (instances feasible for both).
usage: python analyze.py   -> results/summary.md, results/cells.csv, results/conv_<set>.csv, results/conv_<set>.png
"""
import os, json, glob, csv, math
from collections import defaultdict
import numpy as np

ROOT = os.path.expanduser("~/PATH_Benchmarks")
OUT = f"{ROOT}/results"
SETS = ["j30", "j60", "j90", "j120", "mmlib50", "mmlib100", "mmlibplus"]
LABEL = dict(j30="J30", j60="J60", j90="J90", j120="J120", mmlib50="MMLIB50", mmlib100="MMLIB100", mmlibplus="MMLIB+")
METHODS = ["path", "hartmann", "cpsat", "chuffed", "sa", "gnn", "human"]
MLABEL = dict(path="PATH", hartmann="Hartmann GA", cpsat="CP-SAT", sa="SA (B&L)", gnn="GNN", human="Priority rules", chuffed="Chuffed (MiniZinc)")
BUDGETS = [1000, 5000, 50000]
GRID = np.unique(np.round(np.logspace(0, math.log10(50000), 61)).astype(int))


def refs():
    R = {}
    p = f"{ROOT}/ref/j30_opt.csv"
    if os.path.exists(p):
        R["j30"] = {r["name"]: int(r["opt"]) for r in csv.DictReader(open(p)) if r["status"] == "OPTIMAL"}
    mp = {"MMLIB50": "mmlib50", "MMLIB100": "mmlib100", "MMLIB+": "mmlibplus"}
    for r in csv.DictReader(open(f"{ROOT}/ref/mmlib_bks.csv")):
        R.setdefault(mp[r["set"]], {})[r["file"].rsplit(".", 1)[0]] = int(r["ub"])
    return R


def load():
    D = defaultdict(dict)       # (set, method) -> seed -> name -> record
    for p in glob.glob(f"{ROOT}/runs/*/*_s*.jsonl"):
        s = p.split("/")[-2]
        if s not in SETS:
            continue
        m, sd = os.path.basename(p)[:-6].rsplit("_s", 1)
        d = {}
        for l in open(p):
            j = json.loads(l)
            if "error" not in j:
                d[j["name"]] = j
        D[(s, m)][int(sd)] = d
    return D


def ref_of(s, j, R):
    if s == "j30":
        return R.get("j30", {}).get(j["name"])
    if s in ("j60", "j90", "j120"):
        return j.get("lb0")
    return R.get(s, {}).get(j["name"])


def dev(ms, ref):
    return None if ms is None or ref is None else 100.0 * (ms - ref) / ref


def main():
    os.makedirs(OUT, exist_ok=True)
    R, D = refs(), load()
    rows, md = [], ["# PATH_Benchmarks results", "",
                    "Kolisch-Hartmann schedule budgets; every SGS pass = 1 schedule; CP-SAT time charged at the instance SGS rate.",
                    "J30: % above optimum; J60/J90/J120: % above critical-path LB; MMLIB: % above official v2.1 BKS.", ""]
    from scipy.stats import wilcoxon
    for s in SETS:
        avail = [m for m in METHODS if (s, m) in D]
        if not avail:
            continue
        names_all = sorted(set().union(*[set(d) for m in avail for d in D[(s, m)].values()]))
        dev_split = set(names_all[::20])
        for split in ("all", "test"):
            md += [f"## {LABEL[s]} ({split})", "",
                   "| Method | seeds | " + " | ".join(f"{B // 1000}k: % above ref (sd) / % at ref / % feasible" for B in BUDGETS) + " |",
                   "|---|---|" + "---|" * len(BUDGETS)]
            per_inst = {}
            for m in avail:
                seeds = sorted(D[(s, m)])
                cells = []
                for B in BUDGETS:
                    means, at, feas = [], [], []
                    pi = defaultdict(list)
                    for sd in seeds:
                        recs = [j for n, j in D[(s, m)][sd].items() if (split == "all" or n not in dev_split)
                                and not j.get("infeasible") and ref_of(s, j, R) is not None]
                        if not recs:
                            continue
                        dv = [dev(j.get(f"ms_{B}"), ref_of(s, j, R)) for j in recs]
                        ok = [x for x in dv if x is not None]
                        feas.append(100.0 * len(ok) / len(dv))
                        if ok:
                            means.append(float(np.mean(ok))); at.append(100.0 * np.mean([x <= 1e-9 for x in ok]))
                        for j, x in zip(recs, dv):
                            pi[j["name"]].append(x)
                    per_inst[(m, B)] = {n: (None if any(v is None for v in xs) else float(np.mean(xs))) for n, xs in pi.items()}
                    if means:
                        c = f"{np.mean(means):.2f} ({np.std(means):.2f}) / {np.mean(at):.1f} / {np.mean(feas):.1f}"
                        rows.append(dict(set=s, split=split, method=m, budget=B, seeds=len(means), dev=round(float(np.mean(means)), 4),
                                         dev_sd=round(float(np.std(means)), 4), at_ref=round(float(np.mean(at)), 2),
                                         feasible=round(float(np.mean(feas)), 2), n=len(pi)))
                    else:
                        c = "–"
                    cells.append(c)
                md.append(f"| {MLABEL.get(m, m)} | {len(seeds)} | " + " | ".join(cells) + " |")
            md.append("")
            if "path" in avail:
                for m in avail:
                    if m == "path":
                        continue
                    parts = []
                    for B in BUDGETS:
                        a, b = per_inst.get(("path", B), {}), per_inst.get((m, B), {})
                        common = [n for n in a if n in b and a[n] is not None and b[n] is not None]
                        if len(common) < 5:
                            parts.append(f"{B // 1000}k: –"); continue
                        x = np.array([a[n] for n in common]); y = np.array([b[n] for n in common])
                        w, l = int((x < y - 1e-9).sum()), int((x > y + 1e-9).sum())
                        try:
                            p = wilcoxon(x, y).pvalue if w + l > 0 else 1.0
                        except ValueError:
                            p = 1.0
                        fb = sum(1 for n in a if a[n] is not None and (n not in b or b[n] is None))
                        parts.append(f"{B // 1000}k: {w}/{l}/{len(common) - w - l} (p={p:.1e}){'; PATH-only feasible ' + str(fb) if fb else ''}")
                    md.append(f"- PATH vs {MLABEL.get(m, m)} (better/worse/tie): " + "; ".join(parts))
                md.append("")
        conv(s, avail, D, R, dev_split)
    with open(f"{OUT}/cells.csv", "w", newline="") as fh:
        if rows:
            w = csv.DictWriter(fh, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
    open(f"{OUT}/summary.md", "w").write("\n".join(md) + "\n")
    print("\n".join(md))


def conv(s, avail, D, R, dev_split):
    """Mean % above reference vs schedules (50k runs, test split), best-so-far, per method (mean over seeds)."""
    curves = {}
    for m in avail:
        per_seed = []
        for sd, d in D[(s, m)].items():
            M = []
            for n, j in d.items():
                if n in dev_split or j.get("infeasible"):
                    continue
                ref = ref_of(s, j, R)
                tr = j.get("trace_50000")
                if ref is None or tr is None:
                    continue
                u = np.array([t[0] for t in tr], float); v = np.array([t[1] for t in tr], float)
                row = np.full(len(GRID), np.nan)
                if len(u):
                    k = np.searchsorted(u, GRID, side="right") - 1
                    row[k >= 0] = 100.0 * (v[k[k >= 0]] - ref) / ref
                M.append(row)
            if M:
                M = np.array(M)
                feas = np.mean(~np.isnan(M), 0)
                mean = np.where(feas >= 0.999, np.nanmean(np.where(np.isnan(M), np.inf, M), 0), np.nan)
                per_seed.append((mean, feas))
        if per_seed:
            curves[m] = (np.nanmean([a for a, _ in per_seed], 0), np.mean([b for _, b in per_seed], 0), len(per_seed))
    if not curves:
        return
    with open(f"{OUT}/conv_{s}.csv", "w", newline="") as fh:
        w = csv.writer(fh); w.writerow(["schedules"] + [f"{m}_dev" for m in curves] + [f"{m}_feasible" for m in curves])
        for i, g in enumerate(GRID):
            w.writerow([int(g)] + [None if np.isnan(curves[m][0][i]) else round(float(curves[m][0][i]), 4) for m in curves]
                       + [round(float(curves[m][1][i]), 4) for m in curves])
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        col = dict(path="#2563eb", hartmann="#ea580c", cpsat="#16a34a")
        fig, ax = plt.subplots(figsize=(6.4, 4.2), dpi=150)
        for m, (c, f, ns) in curves.items():
            ax.plot(GRID, c, label=f"{MLABEL.get(m, m)} ({ns} seeds)", color=col.get(m), lw=2)
        ax.set_xscale("log"); ax.set_xlabel("schedules (Kolisch–Hartmann units)")
        ax.set_ylabel("% above reference (test split)"); ax.set_title(f"{LABEL[s]}: convergence, 50k-schedule runs")
        ax.grid(alpha=0.3, which="both"); ax.legend(frameon=False)
        fig.tight_layout(); fig.savefig(f"{OUT}/conv_{s}.png"); plt.close(fig)
    except Exception as e:
        print("plot failed", s, e)


if __name__ == "__main__":
    main()
