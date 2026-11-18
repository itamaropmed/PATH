import json
s = open("run_bench.py").read()
old = '''            cfg = dict(path_mm.FROZEN_MM, **CFG["path_mm"])
            r = path_mm.run(I, BB, seed=seed, cfg=cfg, wall=T)'''
new = '''            pm = CFG["path_mm"]
            if any(k in pm for k in ("1000", "5000", "50000", "time")):     # per-budget configuration
                pm = pm.get("time" if T else str(B), pm.get("50000", {}))
            cfg = dict(path_mm.FROZEN_MM, **pm)
            r = path_mm.run(I, BB, seed=seed, cfg=cfg, wall=T)'''
if "per-budget configuration" not in s:
    assert s.count(old) == 1; s = s.replace(old, new); open("run_bench.py", "w").write(s)
h = json.load(open("cfg/h_best.json"))
for tag, pm in {"p_ls200_g9": {"ga_ls": True, "ga_pop": 200, "gen_frac_B": 0.9},
                "p_ls100_g9": {"ga_ls": True, "ga_pop": 100, "gen_frac_B": 0.9}}.items():
    json.dump(dict(h, path_mm=pm), open(f"cfg/{tag}.json", "w"))
p = open("pick_final.py").read()
if "per = {}" not in p:
    old = '''best = min((t for t in score if t != "h_best"), key=lambda t: score[t])
final = json.load(open(f"{ROOT}/code/cfg/{best}.json"))'''
    new = '''per = {}
for B in (1000, 5000, 50000):
    sc = {t: float(np.nanmean([cell(t, s, "path", B) for s in mp.values()])) for t in score if t != "h_best"}
    per[str(B)] = min(sc, key=sc.get)
    lines.append(f"best PATH-MM at {B}: {per[str(B)]} ({sc[per[str(B)]]:.3f}; Hartmann "
                 f"{np.nanmean([cell('h_best', s, 'hartmann', B) for s in mp.values()]):.3f})")
best = per
final = json.load(open(f"{ROOT}/code/cfg/h_best.json"))
final["path_mm"] = {B: json.load(open(f"{ROOT}/code/cfg/{t}.json"))["path_mm"] for B, t in per.items()}
final["path_mm"]["time"] = final["path_mm"]["50000"]'''
    assert p.count(old) == 1; open("pick_final.py", "w").write(p.replace(old, new))
a = open("auto_final.sh").read()
if "p_ls200_g9" not in a:
    a = a.replace("until grep -q PREP_GRID_DONE $L/prep.log 2>/dev/null; do sleep 30; done\n",
                  "until grep -q PREP_GRID_DONE $L/prep.log 2>/dev/null; do sleep 30; done\n"
                  "export NPROC=14\nfor t in p_ls200_g9 p_ls100_g9; do ../.venv/bin/python dev_grid.py $t cfg/$t.json path mmlib50,mmlib100,mmlibplus 3 > $L/dev_$t.log 2>&1; done\nunset NPROC\n")
    open("auto_final2.sh", "w").write(a)
print("ok")
