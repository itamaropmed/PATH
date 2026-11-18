import sys, os
d = sys.argv[1]
p = os.path.join(d, 'mm_core.py'); s = open(p).read()
old = '''def cp_solve_mm(I, tl=10.0, workers=1, ub=None, hint=None, seed=0):
    from ortools.sat.python import cp_model
    m, S, X, C = cp_model_mm(I, ub, hint)
    s = cp_model.CpSolver()
    s.parameters.max_time_in_seconds = tl'''
new = '''def cp_solve_mm(I, tl=10.0, workers=1, ub=None, hint=None, seed=0, deadline=None):
    from ortools.sat.python import cp_model
    import time as _time
    m, S, X, C = cp_model_mm(I, ub, hint)
    s = cp_model.CpSolver()
    if deadline is not None:          # equal-time protocol: model building counts against the budget
        tl = max(0.01, deadline - _time.time())
    s.parameters.max_time_in_seconds = tl'''
if 'deadline=None):\n    from ortools' not in s:
    assert old in s; s = s.replace(old, new); open(p, 'w').write(s)
p = os.path.join(d, 'mm_bench2.py'); s = open(p).read()
old = '''            elif m == "human":
                if proto != "sched" or B != budgets[0]:'''
new = '''            elif m == "cpsat":
                assert proto == "time"
                from mm_core import cp_solve_mm
                import numpy as np
                r = cp_solve_mm(I, workers=1, seed=seed, deadline=dl)
                v = r["ms"]
                if v is not None:
                    assert ctx.feasible(r["st"], r["md"])
                    assert v == int(max(r["st"] + I.durm[np.arange(I.n), r["md"]]))
                out[f"cpsat_{tag}_status"] = r["status"]; out[f"cpsat_{tag}_lb"] = r["lb"]
            elif m == "human":
                if proto != "sched" or B != budgets[0]:'''
if 'm == "cpsat"' not in s:
    assert old in s; s = s.replace(old, new)
    open(p, 'w').write(s)
print('patched', d)
