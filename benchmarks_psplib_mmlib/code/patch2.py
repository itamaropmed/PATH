s = open("mm_core.py").read()
if "init_pop=None, lamarck=True, trace=None" not in s:
    old = "archive=None, stop_at=None, init_pop=None, lamarck=True):"
    assert s.count(old) == 1; s = s.replace(old, "archive=None, stop_at=None, init_pop=None, lamarck=True, trace=None):")
    old = "        f = ctx.fitness(ms, ex)\n        if archive is not None and ex == 0:\n            archive.add(ms, st, md2)\n"
    assert s.count(old) == 1
    s = s.replace(old, old + "        if trace is not None and ex == 0 and (not trace or ms < trace[-1][1]):\n            trace.append((cnt, ms, __import__(\"time\").time()))\n")
    open("mm_core.py", "w").write(s); print("patched mm_core.mm_ga")
r = open("run_bench.py").read()
hook = '''

# ---- fine-grained PATH convergence: record every GA improvement inside PATH, with the schedule
# count read from PATH's own Budget (offset at call time + GA-internal count). Search unchanged.
class _Hold:
    bud = None
    fine = []


def _install_path_trace():
    import path_v3, path_mm
    if getattr(path_v3, "_pb_traced", False):
        return

    class TBudget(path_v3.Budget):
        def __init__(self, *a, **k):
            super().__init__(*a, **k); _Hold.bud = self; _Hold.fine = []
    path_v3.Budget = TBudget; path_mm.Budget = TBudget

    def wrap(orig):
        def w(*a, **k):
            tr = []; off = _Hold.bud.used if _Hold.bud is not None else 0
            res = orig(*a, trace=tr, **k)
            t0 = _Hold.bud.t0 if _Hold.bud is not None else 0
            _Hold.fine += [(off + c, ms, t - t0) for c, ms, t in tr]
            return res
        return w
    path_v3.saga = wrap(path_v3.saga); path_mm.mm_ga = wrap(path_mm.mm_ga)
    path_v3._pb_traced = True


def _merge_trace(hist):
    pts = [(int(round(u)), int(v), round(float(t), 4)) for u, v, t in _Hold.fine]
    pts += [(int(u), int(v), float(t)) for t, v, u in hist]
    out = []
    for u, v, t in sorted(pts):
        if v < 10 ** 9 and (not out or v < out[-1][1]):
            out.append([u, v, t])
    return out
'''
if "_install_path_trace" not in r:
    r = r.replace("\n\ndef job(a):", hook + "\n\ndef job(a):", 1)
    old = '''                r = run(inst, B=B, seed=seed); assert r["units"] <= B
                ms, mlb = r["ms"], r["lb"]
                tr = [[int(u), int(v), float(t)] for t, v, u in r["hist"]]'''
    new = '''                _install_path_trace()
                r = run(inst, B=B, seed=seed); assert r["units"] <= B
                ms, mlb = r["ms"], r["lb"]
                tr = _merge_trace(r["hist"])'''
    assert r.count(old) == 1; r = r.replace(old, new)
    old = '''            r = path_mm.run(I, B, seed=seed); assert r["units"] <= B
            ms, mlb = r["ms"], r["lb"]
            if ms >= 10 ** 9:
                ms = None
            tr = [[int(u), int(v), float(t)] for t, v, u in r["hist"] if v < 10 ** 9]'''
    new = '''            _install_path_trace()
            r = path_mm.run(I, B, seed=seed); assert r["units"] <= B
            ms, mlb = r["ms"], r["lb"]
            if ms >= 10 ** 9:
                ms = None
            tr = _merge_trace(r["hist"])'''
    assert r.count(old) == 1; r = r.replace(old, new)
    open("run_bench.py", "w").write(r); print("patched runner")
