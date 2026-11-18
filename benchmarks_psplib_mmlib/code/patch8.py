"""Patch 8 (idempotent).
path_v3: GA population configurable (cfg ga_pop, default 40 = unchanged), optionally scaled with project size
         (cfg ga_pop_per_act: pop = max(ga_pop, round(ga_pop_per_act * n))).
run_bench: CP-SAT options from cfg 'cpsat_params' (solver parameters) and 'cpsat_ws' ('rules' default |
           'ga:<frac>' = Hartmann GA for <frac> of the budget, its best schedule as hint and horizon)."""
import re
p = open("path_v3.py").read()
if "ga_pop" not in p:
    n = p.count("pop=40")
    p = p.replace("pop=40", "pop=_POP")
    p = p.replace("POP[0] = out_[:40]", "POP[0] = out_[:_POP]")
    old = "    bud = Budget(T=T, B=B)\n"
    assert p.count(old) == 1
    p = p.replace(old, old + "    _POP = max(int(cfg.get(\"ga_pop\", 40)), int(round(float(cfg.get(\"ga_pop_per_act\", 0)) * inst.n)))\n")
    open("path_v3.py", "w").write(p); print("path_v3: ga_pop (", n, "sites)")

s = open("run_bench.py").read()
if "cpsat_params" not in s:
    s = s.replace('    "cpsat_warm": True,\n', '    "cpsat_warm": True,\n    "cpsat_params": {},\n    "cpsat_ws": "rules",\n')
    # solver parameters (both models)
    for tag in ("    s.parameters.random_seed = int(seed)\n    cb = _cp_callback(t0)\n",):
        assert s.count(tag) == 2
        s = s.replace(tag, "    s.parameters.random_seed = int(seed)\n"
                           "    for _k, _v in CFG.get(\"cpsat_params\", {}).items():\n        setattr(s.parameters, _k, _v)\n"
                           "    cb = _cp_callback(t0)\n")
    # single-mode warm start from the Hartmann GA
    old = '''            if CFG["cpsat_warm"]:
                hms, _, hst, used = human_sm(inst)
                hint, ub = hst, hms
            tl = max(0.0, dl - time.time()) if T else max(0.0, B - used) / rate'''
    new = '''            if CFG["cpsat_warm"]:
                hms, _, hst, used = human_sm(inst)
                hint, ub = hst, hms
                if str(CFG.get("cpsat_ws", "rules")).startswith("ga:"):
                    fr = float(CFG["cpsat_ws"][3:])
                    hc = dict(CFG["hartmann_sm"]["5000"])
                    if T:
                        gst, gms, gc, _ = saga(inst, 10 ** 9, seed=seed, stop_at=lb, deadline=t0 + fr * T, **hc)
                    else:
                        gst, gms, gc, _ = saga(inst, max(1, int(fr * B) - used), seed=seed, stop_at=lb, **hc)
                    used += gc
                    if int(gms) < hms:
                        hint, ub = gst, int(gms)
            tl = max(0.0, dl - time.time()) if T else max(0.0, B - used) / rate'''
    assert s.count(old) == 1; s = s.replace(old, new)
    old = '''            tr = ([[used, int(ub), 0.0, None]] if hint is not None else []) + \\
                 [[used + round(t * rate), v, t, b] for t, v, b in r["tr"]]'''
    assert s.count(old) == 1
    open("run_bench.py", "w").write(s); print("run_bench: cpsat_params, cpsat_ws")
