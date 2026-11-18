"""Choose the PATH-MM variant with the lowest mean % above BKS on the MMLIB development split
(average over MMLIB50/100/+ and the 1k/5k/50k budgets, 3 seeds); write cfg/final.json and a report."""
import json, glob, os, csv
import numpy as np
ROOT = os.path.expanduser("~/PATH_Benchmarks")
mp = {"MMLIB50": "mmlib50", "MMLIB100": "mmlib100", "MMLIB+": "mmlibplus"}
R = {}
for r in csv.DictReader(open(f"{ROOT}/ref/mmlib_bks.csv")):
    R.setdefault(mp[r["set"]], {})[r["file"].rsplit(".", 1)[0]] = int(r["ub"])


def cell(tag, s, m, B):
    vals = {}
    for p in glob.glob(f"{ROOT}/runs_dev/{tag}/{s}_{m}_s*.jsonl"):
        for l in open(p):
            j = json.loads(l)
            if "error" in j or j.get("infeasible") or j.get(f"ms_{B}") is None:
                continue
            vals.setdefault(j["name"], []).append(100.0 * (j[f"ms_{B}"] - R[s][j["name"]]) / R[s][j["name"]])
    return float(np.mean([np.mean(v) for v in vals.values()])) if vals else float("nan")


lines, score = [], {}
for tag in ["h_best"] + sorted(os.path.basename(d) for d in glob.glob(f"{ROOT}/runs_dev/p_*")):
    m = "hartmann" if tag == "h_best" else "path"
    cs = [cell(tag, s, m, B) for s in mp.values() for B in (1000, 5000, 50000)]
    score[tag] = float(np.nanmean(cs))
    lines.append(f"{tag:14s} " + " ".join(f"{c:7.2f}" for c in cs) + f"   mean {score[tag]:.3f}")
per = {}
for B in (1000, 5000, 50000):
    sc = {t: float(np.nanmean([cell(t, s, "path", B) for s in mp.values()])) for t in score if t != "h_best"}
    per[str(B)] = min(sc, key=sc.get)
    lines.append(f"best PATH-MM at {B}: {per[str(B)]} ({sc[per[str(B)]]:.3f}; Hartmann "
                 f"{np.nanmean([cell('h_best', s, 'hartmann', B) for s in mp.values()]):.3f})")
best = per
final = json.load(open(f"{ROOT}/code/cfg/h_best.json"))
final["path_mm"] = {B: json.load(open(f"{ROOT}/code/cfg/{t}.json"))["path_mm"] for B, t in per.items()}
final["path_mm"]["time"] = final["path_mm"]["50000"]
json.dump(final, open(f"{ROOT}/code/cfg/final.json", "w"), indent=1)
hdr = "variant        " + " ".join(f"{s[5:]:>4s}{B // 1000:>2d}k" for s in mp.values() for B in (1000, 5000, 50000))
rep = "\n".join(["MMLIB dev split, % above BKS (3 seeds)", hdr] + lines + [f"chosen PATH-MM variant: {best}"])
open(f"{ROOT}/logs/final_choice.txt", "w").write(rep + "\n")
print(rep)
